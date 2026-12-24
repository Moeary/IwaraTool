"""The listener's own Claude API key, which translating needs: checked when it is entered, then kept.

It stays in the system's secure storage, or in memory only (the box unticked; a browser window of the server mode).
It never goes into the settings file, a backup, the log or a message.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass

import flet as ft

from ...config import app_config
from ...core.translation import TranslationError, claude
from ...i18n import tr
from ...logging_setup import get_logger
from ..services.notify import notice
from .hanime import _options, _storage, trusted_transport

logger = get_logger(__name__)

KEPT = "claude_key_kept"  # (``core/backup.py`` leaves it out: a restored backup brings no key)


@ft.observable
@dataclass
class KeyState:
    kept: bool = False  # in the secure storage
    entered: bool = False  # in this window
    busy: bool = False
    error: str = ""  # why the last one was not taken


def _storage_key() -> str:
    """Per data folder: a test profile never reads the normal one's."""
    path = os.fsencode(os.path.realpath(app_config.app_data_dir))
    return "iwaratool.claude." + hashlib.sha256(path).hexdigest()[:20]


def usable(text: str) -> bool:
    """Whether it can be a key at all: one word a request's header can hold."""
    return bool(text) and text.isascii() and text.isprintable() and " " not in text


class ClaudeKey:
    def __init__(self, shell):
        self.shell = shell
        self.state = KeyState(kept=app_config.get_ui_flag(KEPT))
        self._value = ""
        self._vault = None
        self._lock = asyncio.Lock()

    @property
    def offered(self) -> bool:
        """A key can be entered here: not on the WebAssembly page, nor in a browser that would send it unencrypted."""
        caps, url = self.shell.caps, getattr(self.shell.page, "url", "") or ""
        return caps.native or caps.server and trusted_transport(url)

    @property
    def can_keep(self) -> bool:
        return self.shell.caps.native and not self.shell.page.web

    @property
    def ready(self) -> bool:
        """There is one, at hand or in the secure storage."""
        return self.state.entered or self.state.kept and self.can_keep

    def _storage(self):
        if self._vault is None:
            self._vault = _storage()
        return self._vault

    async def value(self) -> str:
        """The key, read back at the first need of it.  Raises ``TranslationError``."""
        async with self._lock:
            if not self._value and self.ready:
                try:
                    self._value = str(await self._storage().get(_storage_key(), **_options()) or "")
                except Exception:
                    logger.debug("Reading the API key failed", exc_info=True)
                    raise TranslationError(tr("Could not read the API key from the secure storage.",
                                              "无法从系统安全存储读取 API 密钥。",
                                              "安全なストレージから API キーを読み取れませんでした。")) from None
                self.state.entered = bool(self._value)
                if not self._value:
                    self._set_kept(False)
            if not self._value:
                raise TranslationError(tr("Enter your API key first.", "请先填写 API 密钥。",
                                          "先に API キーを入力してください。"), claude.KEY)
            return self._value

    def _set_kept(self, kept: bool) -> None:
        self.state.kept = kept
        app_config.set_ui_value(KEPT, kept)

    async def enter(self, text: str, *, keep: bool, still: Callable[[], bool] = lambda: True) -> bool:
        """Take a key once Anthropic accepts it; ``state.error`` says why not.  ``still``: it is wanted (the dialog
        is open) when the answer comes."""
        state = self.state
        text = text.strip()
        if state.busy:
            return False
        if not usable(text):
            state.error = tr("This is not an API key.", "这不是 API 密钥。", "API キーではありません。")
            return False
        state.busy, state.error = True, ""
        try:
            await asyncio.to_thread(claude.check_key, text)
        except TranslationError as error:
            state.error = str(error)
            return False
        finally:
            state.busy = False
        if not still():
            return False
        async with self._lock:
            self._value, state.entered = text, True
            if keep and self.can_keep:
                await self._keep(text)
            elif state.kept:
                await self._remove()
        return True

    async def _keep(self, text: str) -> None:
        try:
            await self._storage().set(_storage_key(), text, **_options())
            self._set_kept(True)
        except Exception:
            logger.debug("Keeping the API key failed", exc_info=True)
            self._set_kept(False)
            notice(self.shell.page, "warning", tr(
                "The key works, but the secure storage is unavailable: it is kept until the app closes.",
                "密钥可用，但系统安全存储不可用，关闭应用后需要重新填写。",
                "キーは使えますが、安全なストレージを利用できないため、アプリを閉じるまでの保持となります。"))

    async def _remove(self) -> None:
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
        """``error``: Anthropic no longer takes it."""
        async with self._lock:
            self._value, self.state.entered, self.state.error = "", False, error
            if self.state.kept and self.can_keep:
                await self._remove()
