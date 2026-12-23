"""The DLsite Play sign-in, as a window sees it.

The account is the program's (``core/dlsite/client``), shared by its windows: the web server mode, where
windows belong to other people, does not offer the site. All that is kept is the site's session cookie, in the
system's secure storage while "Stay signed in" is on; never a password (the site's own page takes it) and
nothing about the account's owner. ``epoch`` counts sign-ins and sign-outs: pages compare it, so nothing read
for another account stays on screen.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
from dataclasses import dataclass

import flet as ft

from ...config import app_config
from ...core import dlsite
from ...core.dlsite import client, purchases
from ...core.dlsite.client import Account
from ...i18n import tr
from ...logging_setup import get_logger
from ..services.notify import notice
from .hanime import _options, _storage

logger = get_logger(__name__)


@ft.observable
@dataclass
class PlayState:
    busy: bool = False
    error: str = ""
    remembered: bool = False
    epoch: int = 0
    works: int = -1  # audio works in the purchases read last, -1 before
    total: int = 0  # every purchase the site lists


def _storage_key() -> str:
    """Per data folder: a test profile never restores the normal one's sign-in."""
    path = os.fsencode(os.path.realpath(app_config.app_data_dir))
    return "iwaratool.dlsite." + hashlib.sha256(path).hexdigest()[:20]


class DlsiteSession:
    def __init__(self, shell):
        self.shell = shell
        self.state = PlayState()
        self._account: Account | None = None
        self._vault = None
        self._vault_lock = asyncio.Lock()
        self._restoring = asyncio.Lock()
        self._tried = False
        # The site can end the session under any read (a track's address, a search): heard on that thread.
        self._unwatch = client.on_change(self._hear)

    @property
    def allowed(self) -> bool:
        return dlsite.enabled()

    @property
    def signed_in(self) -> bool:
        """This window took up the program's account, and it still holds."""
        return self._account is not None and client.account() == self._account

    @property
    def can_remember(self) -> bool:
        return self.shell.caps.native and not self.shell.page.web

    @property
    def saved_login(self) -> bool:
        return self.can_remember and bool(app_config.dlsite_remembered)

    def _storage(self):
        if self._vault is None:
            self._vault = _storage()
        return self._vault

    def _take(self, instance: Account | None) -> None:
        self._account = instance
        self.state.epoch += 1
        self.state.works, self.state.total = -1, 0
        self.shell.state.dlsite_signed_in = instance is not None

    def sync(self) -> bool:
        """Take up an account another window set, or the loss of one; True when this window's changed."""
        found = client.account()
        if found == self._account:
            return False
        self._take(found)
        return True

    def _hear(self) -> None:
        try:
            self.shell.loop.call_soon_threadsafe(self.follow)
        except RuntimeError:
            pass  # the window is closing

    def follow(self) -> None:
        """The program's account is no longer this window's: the site ended it, or another window changed it."""
        if not self.sync():
            return
        self._changed()
        if self.signed_in or not client.refused():
            return
        self.state.remembered = False
        self.state.error = str(dlsite.ended())
        self.shell.page.run_task(self._forget)
        from ..components.dlsite_account import open_login

        notice(self.shell.page, "warning", self.state.error,
               action=tr("Sign in", "登录", "ログイン"), on_action=lambda: open_login(self.shell), duration_ms=8000)

    def _changed(self) -> None:
        """Home, open works, the queue, search and followed circles belong to the account now in use."""
        shell = self.shell
        shell.works.clear(dlsite.SOURCE, keep_play=self.signed_in)
        if not self.signed_in:
            shell.audio.stop_online(dlsite.SOURCE)
        shell.dlsite_home.account_changed()
        shell.search.account_changed(dlsite.SOURCE)
        shell.bookmarks.account_changed(dlsite.SOURCE)

    def _start(self, instance: Account, *, remember: bool) -> None:
        client.set_account(instance)
        self._take(instance)
        self.state.error = ""
        self.state.remembered = remember and self.can_remember
        self._changed()

    async def restore(self) -> None:
        """The kept sign-in, once per window (when the site is chosen, or the app starts on it)."""
        async with self._restoring:  # a second caller waits for the first one's answer
            if self.sync():
                self._changed()
            if self._tried or self.state.busy or self.signed_in or not self.allowed or not self.saved_login:
                return
            self._tried = True
            await self._restore()

    async def _restore(self) -> None:
        epoch = self.state.epoch
        self.state.error = ""
        self.state.busy = True
        try:
            async with self._vault_lock:
                value = await self._storage().get(_storage_key(), **_options())
            if epoch != self.state.epoch:
                return
            if not value:
                app_config.dlsite_remembered = False
                return
            instance = await asyncio.to_thread(client.verify, Account.from_storage(value).sid)
        except dlsite.SignInRequired:
            if epoch == self.state.epoch:
                self.state.error = str(dlsite.ended())
                await self._forget()
            return
        except Exception as exc:
            # Offline, or the vault is locked: kept, and tried again when the site shows next.
            logger.debug("Restoring the DLsite Play sign-in failed", exc_info=True)
            if epoch == self.state.epoch:
                self._tried = False
                self.state.error = str(exc) if isinstance(exc, dlsite.DlsiteError) else tr(
                    "Could not restore the sign-in.", "未能恢复登录。", "ログインを復元できませんでした。")
            return
        finally:
            if epoch == self.state.epoch:
                self.state.busy = False
        if epoch == self.state.epoch and self.allowed:
            self._start(instance, remember=True)

    async def retry(self) -> None:
        """Try the kept sign-in again (after the site could not be reached)."""
        self._tried = False
        await self.restore()

    async def ready(self) -> bool:
        """Whether the account can be used, once a kept sign-in has come back."""
        await self.restore()
        return self.signed_in

    async def sign_in(self, text: str, remember: bool) -> bool:
        """``text``: the session cookie as the sign-in window hands it back, or as pasted."""
        if self.state.busy or not self.allowed:
            return False
        epoch = self.state.epoch
        self.state.error = ""
        self.state.busy = True
        try:
            instance = await asyncio.to_thread(client.verify, client.session_value(text))
        except Exception as exc:
            if epoch == self.state.epoch:
                self.state.error = str(exc) if isinstance(exc, dlsite.DlsiteError) else tr(
                    "Sign-in failed. Try again.", "登录失败，请重试。", "ログインできません。もう一度お試しください。")
            return False
        finally:
            if epoch == self.state.epoch:
                self.state.busy = False
        if epoch != self.state.epoch or not self.allowed:
            return False
        self._tried = True
        self._start(instance, remember=remember)
        if remember:
            await self._persist(instance)
        else:
            await self._forget()
        return True

    async def sign_out(self) -> None:
        """Forget the sign-in here. The session itself ends on DLsite (nothing is sent there)."""
        self._end()
        self._tried = True
        await self._forget()

    def _end(self) -> None:
        client.set_account(None)
        self._take(None)
        self.state.error = ""
        self.state.busy = self.state.remembered = False
        self._changed()

    def turned_off(self) -> None:
        """The site was turned off in Settings: a kept sign-in comes back with it."""
        self._end()
        self._tried = False

    async def _persist(self, instance: Account) -> None:
        if not self.can_remember:
            return
        async with self._vault_lock:
            if self._account != instance:
                return  # signed out before it was written
            try:
                await self._storage().set(_storage_key(), instance.for_storage(), **_options())
                app_config.dlsite_remembered = True
            except Exception:
                app_config.dlsite_remembered = False
                if self._account == instance:
                    self.state.remembered = False
                    notice(self.shell.page, "warning", tr(
                        "Signed in for this session. Secure storage is unavailable.",
                        "本次登录成功，系统安全存储不可用，关闭后需重新登录。",
                        "ログインしました。安全なストレージが使えないため、次回は再ログインが必要です。"))

    async def _forget(self) -> None:
        if not self.can_remember:
            return
        async with self._vault_lock:  # a sign-in still being written goes too
            if not self.saved_login:
                return
            app_config.dlsite_remembered = False  # never restored again, even if the vault refuses
            try:
                await self._storage().remove(_storage_key(), **_options())
            except Exception:
                notice(self.shell.page, "warning", tr(
                    "Auto sign-in is off. Could not remove the item from secure storage.",
                    "已关闭自动登录，系统安全存储中的记录未能删除。",
                    "自動ログインを停止しましたが、安全なストレージの項目を削除できませんでした。"))

    async def call(self, function, *args, **kwargs):
        """Run a blocking read for the account in use; a refused session signs the window out."""
        epoch = self.state.epoch
        if not self.signed_in:
            self.follow()
            raise dlsite.SignInRequired()
        try:
            result = await asyncio.to_thread(function, *args, **kwargs)
        except dlsite.SignInRequired:
            self.follow()
            raise
        if epoch != self.state.epoch:
            raise dlsite.SignInRequired()
        return result

    async def read_purchases(self, *, refresh: bool = False) -> purchases.Library:
        found = await self.call(purchases.library, refresh=refresh)
        self.state.works, self.state.total = len(found.works), found.total
        return found

    def close(self) -> None:
        """The window closes: the program's account stays for the other windows."""
        self._unwatch()
        self._account = None
        self._tried = False
