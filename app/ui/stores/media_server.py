"""A Jellyfin or Emby sign-in, as a window sees it.

The account itself is the program's (``core/mediaserver/client``): one per kind, shared by every
window, since the web server mode (where windows belong to other people) offers neither server.
Only its token is kept, in the system's secure storage when "Stay signed in" is on, never the
password. Each window's session restores it once, signs in and out, and counts an ``epoch`` the
pages compare so that nothing read for another account stays on screen.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
from dataclasses import dataclass

import flet as ft

from ...config import app_config
from ...core import mediaserver
from ...core.mediaserver import client
from ...core.mediaserver.client import Account
from ...i18n import tr
from ...logging_setup import get_logger
from ..services.notify import notice
from .hanime import _options, _storage

logger = get_logger(__name__)


@ft.observable
@dataclass
class ServerState:
    busy: bool = False
    error: str = ""
    remembered: bool = False
    epoch: int = 0
    name: str = ""  # the signed-in user ("" while signed out)
    server_name: str = ""


def _storage_key(kind: str) -> str:
    """Per data folder, kind and server: a test profile never restores the normal one's sign-in."""
    path = os.fsencode(os.path.realpath(app_config.app_data_dir)) + b"\0" + mediaserver.server(kind).encode("utf-8")
    return f"iwaratool.{kind}." + hashlib.sha256(path).hexdigest()[:20]


def _remembered(kind: str) -> bool:
    return bool(getattr(app_config, f"{kind}_remembered", False))


def _set_remembered(kind: str, value: bool) -> None:
    setattr(app_config, f"{kind}_remembered", bool(value))


class MediaServerSession:
    def __init__(self, shell, kind: str):
        self.shell = shell
        self.kind = kind
        self.state = ServerState()
        self._vault = None
        self._vault_lock = asyncio.Lock()
        self._tried = False
        self._account: Account | None = None

    @property
    def label(self) -> str:
        return mediaserver.label(self.kind)

    @property
    def allowed(self) -> bool:
        return mediaserver.enabled(self.kind) and bool(mediaserver.server(self.kind))

    @property
    def signed_in(self) -> bool:
        return self.account is not None

    @property
    def account(self) -> Account | None:
        """The program's account, while it is the one this window took up."""
        found = client.account(self.kind)
        if found is None or found != self._account:
            return None
        return found

    @property
    def can_remember(self) -> bool:
        return self.shell.caps.native and not self.shell.page.web

    @property
    def saved_login(self) -> bool:
        """A sign-in kept on this device, whether it was taken up yet or not."""
        return self.can_remember and _remembered(self.kind)

    def _storage(self):
        if self._vault is None:
            self._vault = _storage()
        return self._vault

    def _name(self, account: Account | None) -> None:
        self.state.name = account.name if account else ""
        self.state.server_name = account.server_name if account else ""
        window = getattr(self.shell, "state", None)
        if window is not None:  # the navigation shows the account of the site in use
            window.server_names = {**window.server_names, self.kind: self.state.name}

    def sync(self) -> bool:
        """Take up an account another window (or a restore) set; True when this window's changed."""
        found = client.account(self.kind)
        if found == self._account:
            return False
        self._account = found
        self.state.epoch += 1
        self._name(found)
        return True

    def _start(self, instance: Account, *, remember: bool) -> None:
        client.set_account(self.kind, instance)
        self._account = instance
        self.state.epoch += 1
        self.state.error = ""
        self._name(instance)
        self.state.remembered = remember and self.can_remember
        self._changed()

    def _changed(self) -> None:
        """Home rows, open pages and search read again for the account now in use."""
        home = getattr(self.shell, "media_homes", {}).get(self.kind)
        if home is not None:
            home.account_changed()
        search = getattr(self.shell, "search", None)
        if search is not None:
            search.account_changed(self.kind)

    async def restore(self) -> None:
        """The kept sign-in, once per window (when the site is chosen or the app starts on it)."""
        if self.sync():
            self._changed()
        if self._tried or self.state.busy or self.signed_in or not self.allowed:
            return
        self._tried = True
        if not self.can_remember or not _remembered(self.kind):
            return
        epoch, server = self.state.epoch, mediaserver.server(self.kind)
        self.state.error = ""
        self.state.busy = True
        try:
            async with self._vault_lock:
                value = await self._storage().get(_storage_key(self.kind), **_options())
            if epoch != self.state.epoch or mediaserver.server(self.kind) != server:
                return
            if not value:
                _set_remembered(self.kind, False)
                return
            instance = Account.from_storage(value)
            if instance.kind != self.kind or instance.server != server:
                raise mediaserver.SignInRequired()
            instance = await asyncio.to_thread(client.verify, instance)
        except mediaserver.SignInRequired:
            if epoch == self.state.epoch:
                self.state.error = tr(f"The {self.label} sign-in has ended; sign in again.",
                                      f"{self.label} 登录已失效，请重新登录。",
                                      f"{self.label} のログインが切れました。再度ログインしてください。")
                await self._forget()
            return
        except Exception:
            # Offline, or the vault is locked: kept, and tried again when the site shows next.
            logger.debug("Restoring the %s sign-in failed", self.kind, exc_info=True)
            if epoch == self.state.epoch:
                self._tried = False
                self.state.error = tr(f"Could not reach {self.label}.", f"无法连接 {self.label}。",
                                      f"{self.label} に接続できません。")
            return
        finally:
            if epoch == self.state.epoch:
                self.state.busy = False
        if epoch == self.state.epoch and self.allowed and mediaserver.server(self.kind) == server:
            self._start(instance, remember=True)

    async def retry(self) -> None:
        """Try the kept sign-in again (after the server could not be reached)."""
        self._tried = False
        self.state.error = ""
        await self.restore()

    async def sign_in(self, name: str, password: str, remember: bool) -> bool:
        if self.state.busy or not self.allowed:
            return False
        epoch = self.state.epoch
        self.state.error = ""
        self.state.busy = True
        try:
            instance = await asyncio.to_thread(client.sign_in, self.kind, name, password)
        except Exception as exc:
            if epoch == self.state.epoch:
                self.state.error = str(exc) if isinstance(exc, mediaserver.MediaServerError) else tr(
                    "Sign-in failed. Try again.", "登录失败，请重试。", "ログインできません。もう一度お試しください。")
            return False
        finally:
            if epoch == self.state.epoch:
                self.state.busy = False
        if epoch != self.state.epoch or not self.allowed:
            await asyncio.to_thread(client.sign_out, instance)
            return False
        previous = client.account(self.kind)
        self._start(instance, remember=remember)
        self._tried = True
        try:
            await (self._persist(instance) if remember else self._forget())
        finally:  # (also when this device's settings cannot be written)
            if previous is not None and previous.token != instance.token:
                await asyncio.to_thread(client.sign_out, previous)
        return True

    async def sign_out(self) -> None:
        """End the session here and on the server; the kept sign-in goes too, and goes first: the server
        may take long to answer, and another sign-in be made and kept meanwhile."""
        instance = client.account(self.kind)
        client.set_account(self.kind, None)
        self._account = None
        self.state.epoch += 1
        self._name(None)
        self.state.error = ""
        self.state.remembered = False
        self._tried = True
        self._changed()
        try:
            await self._forget()
        finally:
            if instance is not None:
                await asyncio.to_thread(client.sign_out, instance)

    def expired(self) -> None:
        """A page was refused: the token no longer works (the core dropped it already)."""
        if self.sync():
            self.state.error = tr(f"The {self.label} sign-in has ended; sign in again.",
                                  f"{self.label} 登录已失效，请重新登录。",
                                  f"{self.label} のログインが切れました。再度ログインしてください。")
            self._changed()

    def server_changed(self) -> None:
        """Another address, or the site turned off: the account of the last one is gone."""
        client.set_account(self.kind, None)
        self._account = None
        self._tried = False
        self.state.epoch += 1
        self.state.busy = False  # a sign-in or restore still running belongs to the last address
        self._name(None)
        self.state.error = ""
        self.state.remembered = False
        self._changed()

    async def _persist(self, instance: Account) -> None:
        if not self.can_remember:
            return
        async with self._vault_lock:
            if self._account != instance:
                return  # signed out before it was written
            try:
                await self._storage().set(_storage_key(self.kind), instance.for_storage(), **_options())
                _set_remembered(self.kind, True)
            except Exception:
                _set_remembered(self.kind, False)
                if self._account == instance:
                    self.state.remembered = False
                    notice(self.shell.page, "warning", tr(
                        "Signed in for this session. Secure storage is unavailable.",
                        "本次登录成功，系统安全存储不可用，关闭后需重新登录。",
                        "ログインしました。安全なストレージが使えないため、次回は再ログインが必要です。"))

    async def _forget(self) -> None:
        if not self.can_remember:
            return
        key = _storage_key(self.kind)
        async with self._vault_lock:  # a sign-in still being written goes too
            if not _remembered(self.kind):
                return
            _set_remembered(self.kind, False)  # never restored again, even if the vault refuses
            try:
                await self._storage().remove(key, **_options())
            except Exception:
                notice(self.shell.page, "warning", tr(
                    "Auto sign-in is off. Could not remove the item from secure storage.",
                    "已关闭自动登录，系统安全存储中的记录未能删除。",
                    "自動ログインを停止しましたが、安全なストレージの項目を削除できませんでした。"))

    async def call(self, function, *args):
        """Run a blocking read for the account in use; a refused token signs the window out."""
        epoch = self.state.epoch
        try:
            result = await asyncio.to_thread(function, *args)
        except mediaserver.SignInRequired:
            self.expired()
            raise
        if epoch != self.state.epoch:
            raise mediaserver.SignInRequired()
        return result

    def close(self) -> None:
        """The window closes: the program's account stays for the other windows."""
        self._account = None
        self._tried = False


class MediaServerSessions(dict):
    """The window's session for each kind."""

    def __init__(self, shell):
        super().__init__({kind: MediaServerSession(shell, kind) for kind in mediaserver.KINDS})

    def close(self) -> None:
        for session in self.values():
            session.close()
