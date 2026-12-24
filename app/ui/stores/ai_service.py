"""The AI service the user set up: its address and model are settings, its key stays in the system's secure storage, or
in memory only (the box unticked; a browser window of the server mode).

The key never goes into the settings file, a backup, the log or a message, and is sent only to the address it was
entered for.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass

import flet as ft

from ...config import app_config
from ...core import openai_api
from ...core.openai_api import KEY, Service, ServiceError
from ...core.translation import run
from ...i18n import tr
from ...logging_setup import get_logger
from ..services.notify import notice
from .hanime import _options, _storage, trusted_transport

logger = get_logger(__name__)

ADDRESS, MODEL, KEYLESS = "ai_address", "translation_model", "ai_keyless"
KEPT = "ai_key_kept"  # (``core/backup.py`` leaves it out: a restored backup brings no key)


@ft.observable
@dataclass
class ServiceState:
    address: str = ""
    model: str = ""
    kept: bool = False  # its key is in the secure storage
    entered: bool = False  # it is at hand in this window, or none is needed
    error: str = ""  # why the key is no longer used


def _storage_key() -> str:
    """Per data folder: a test profile never reads the normal one's."""
    path = os.fsencode(os.path.realpath(app_config.app_data_dir))
    return "iwaratool.ai." + hashlib.sha256(path).hexdigest()[:20]


class AiService:
    def __init__(self, shell):
        self.shell = shell
        keyless = app_config.get_ui_flag(KEYLESS)
        self.state = ServiceState(address=str(app_config.get_ui_value(ADDRESS, "") or ""),
                                  model=str(app_config.get_ui_value(MODEL, "") or ""),
                                  kept=app_config.get_ui_flag(KEPT), entered=keyless)
        self._service = Service(self.state.address) if keyless else None
        self._vault = None
        self._lock = asyncio.Lock()

    @property
    def offered(self) -> bool:
        """It can be set up here: not on the WebAssembly page, nor in a browser that would send the key unencrypted."""
        caps, url = self.shell.caps, getattr(self.shell.page, "url", "") or ""
        return caps.native or caps.server and trusted_transport(url)

    @property
    def can_keep(self) -> bool:
        return self.shell.caps.native and not self.shell.page.web

    @property
    def keyless(self) -> bool:
        """It is used without a key."""
        return self._service is not None and not self._service.key

    @property
    def has_key(self) -> bool:
        """The key is at hand or in the secure storage (or none is needed)."""
        return self.state.entered or self.state.kept and self.can_keep

    @property
    def ready(self) -> bool:
        return bool(self.state.address and self.state.model) and self.has_key

    def _storage(self):
        if self._vault is None:
            self._vault = _storage()
        return self._vault

    async def service(self) -> Service:
        """The address with its key, read back at the first need of it.  Raises ``ServiceError``."""
        async with self._lock:
            if self._service is None and self.has_key:
                try:
                    stored = str(await self._storage().get(_storage_key(), **_options()) or "")
                except Exception:
                    logger.debug("Reading the API key failed", exc_info=True)
                    raise ServiceError(tr("Could not read the API key from the secure storage.",
                                          "无法从系统安全存储读取 API 密钥。",
                                          "安全なストレージから API キーを読み取れませんでした。")) from None
                address, _, key = stored.partition("\n")
                if key and address == self.state.address:
                    self._service, self.state.entered = Service(address, key), True
                else:
                    self._set_kept(False)
            if self._service is None:
                raise ServiceError(tr("Enter the API key first.", "请先填写 API 密钥。", "先に API キーを入力してください。"), KEY)
            return self._service

    def _set_kept(self, kept: bool) -> None:
        self.state.kept = kept
        app_config.set_ui_value(KEPT, kept)

    async def _typed(self, address: str, key: str) -> Service:
        """The service as typed in; without a key the one there is for this address."""
        base, key = openai_api.address_of(address), key.strip()
        if not base:
            raise ServiceError(tr("Enter the address as https://host/v1 or http://host:port/v1.",
                                  "请填写 https://主机/v1 或 http://主机:端口/v1 形式的地址。",
                                  "https://ホスト/v1 または http://ホスト:ポート/v1 の形で入力してください。"))
        if key and not (key.isascii() and key.isprintable() and " " not in key):  # no header can hold it
            raise ServiceError(tr("This is not an API key.", "这不是 API 密钥。", "API キーではありません。"), KEY)
        return await self.service() if not key and base == self.state.address and self.has_key else Service(base, key)

    async def models(self, address: str, key: str) -> list[str]:
        """What there is to choose from.  Raises ``ServiceError``."""
        return await asyncio.to_thread(openai_api.models, await self._typed(address, key))

    async def use(self, address: str, key: str, model: str, *, keep: bool, still: Callable[[], bool] = lambda: True) -> bool:
        """Take the service once its model hands over the translation of a made-up line (``ServiceError`` otherwise).

        ``still``: it is wanted (the dialog is open) when the answer comes.
        """
        service = await self._typed(address, key)
        await asyncio.to_thread(run.check, service, model)
        if not still():
            return False
        async with self._lock:
            state = self.state
            self._service, state.entered, state.error = service, True, ""
            state.address, state.model = service.address, model
            for name, value in ((ADDRESS, service.address), (MODEL, model), (KEYLESS, not service.key)):
                app_config.set_ui_value(name, value)
            if keep and service.key and self.can_keep:
                await self._keep(service)
            elif state.kept:
                await self._discard()
        return True

    async def _keep(self, service: Service) -> None:
        try:
            await self._storage().set(_storage_key(), f"{service.address}\n{service.key}", **_options())
            self._set_kept(True)
        except Exception:
            logger.debug("Keeping the API key failed", exc_info=True)
            self._set_kept(False)
            notice(self.shell.page, "warning", tr(
                "The service works, but the secure storage is unavailable: the key is kept until the app closes.",
                "服务可用，但系统安全存储不可用，关闭应用后需要重新填写密钥。",
                "サービスは使えますが、安全なストレージを利用できないため、キーはアプリを閉じるまでの保持となります。"))

    async def _discard(self) -> None:
        self._set_kept(False)  # not read again, even if the storage refuses
        try:
            await self._storage().remove(_storage_key(), **_options())
        except Exception:
            logger.debug("Removing the API key failed", exc_info=True)
            notice(self.shell.page, "warning", tr(
                "The key is no longer used, but could not be removed from the secure storage.",
                "密钥已停用，但未能从系统安全存储中删除。",
                "キーの使用を停止しましたが、安全なストレージから削除できませんでした。"))

    async def forget(self, error: str = "") -> None:
        """Let go of the key.  ``error``: the service no longer takes it."""
        async with self._lock:
            self._service, self.state.entered, self.state.error = None, False, error
            app_config.set_ui_value(KEYLESS, False)
            if self.state.kept and self.can_keep:
                await self._discard()

    async def remove(self) -> None:
        """Forget the service altogether."""
        await self.forget()
        self.state.address = self.state.model = ""
        app_config.set_ui_value(ADDRESS, "")
        app_config.set_ui_value(MODEL, "")
