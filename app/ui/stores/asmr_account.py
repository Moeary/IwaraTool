"""A window owns its ASMR.one sign-in, apart from Iwara's and Hanime1's.

Only the account's token (with its name) is kept, in the system's secure storage when
"Remember" is on; the password is never stored.  Without a sign-in the site is browsed as
its public guest.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
from dataclasses import dataclass

import flet as ft

from ...config import app_config
from ...core import asmr
from ...core.asmr.account import Account, Mine
from ...core.asmr import client
from ...core.asmr.client import SignInRequired
from ...i18n import tr
from ..services.notify import notice
from .collection import CollectionStore
from .hanime import LoginState, _options, _storage, trusted_transport
from ...logging_setup import get_logger

logger = get_logger(__name__)


def _storage_key(server: str) -> str:
    """Per data folder, and per server: a self-hosted Kikoeru keeps its own sign-in."""
    path = os.fsencode(os.path.realpath(app_config.app_data_dir))
    if server:
        path += b"\0" + server.encode("utf-8")
    return "iwaratool.asmr." + hashlib.sha256(path).hexdigest()[:20]


def _remembered(server: str) -> bool:
    """A sign-in kept for ``server`` (ASMR.one's flag, or the self-hosted server's address)."""
    if server:
        return server in str(app_config.asmr_server_remembered or "").split("\n")
    return bool(app_config.asmr_remembered)


def _set_remembered(value: bool, server: str) -> None:
    if not server:
        app_config.asmr_remembered = bool(value)
        return
    kept = [item for item in str(app_config.asmr_server_remembered or "").split("\n") if item and item != server]
    app_config.asmr_server_remembered = "\n".join([*kept, server] if value else kept)


TABS = ("progress", "playlists", "recommended")


@ft.observable
@dataclass
class MarksState:
    """The signed-in account's mark, rating and playlists for the work on screen."""
    work_id: int = 0
    epoch: int = -1
    mine: Mine | None = None
    loading: bool = False
    busy: bool = False
    error: str = ""


class AsmrFeeds:
    def __init__(self, shell, manager):
        self._stores = {tab: CollectionStore(shell, manager) for tab in TABS}

    def __getitem__(self, tab: str) -> CollectionStore:
        return self._stores[tab]

    def clear(self) -> None:
        for store in self._stores.values():
            store.clear()


class AsmrSession:
    def __init__(self, shell, manager):
        self.shell = shell
        self.state = LoginState()
        self.feeds = AsmrFeeds(shell, manager)
        self.marks = MarksState()
        self._account: Account | None = None
        self._vault = None
        self._vault_lock = asyncio.Lock()
        self._tried = False
        self._writes = asyncio.Lock()  # one change to the account's marks at a time

    @property
    def allowed(self) -> bool:
        """A password is typed into this window: over the web interface, HTTPS or this computer only."""
        caps = self.shell.caps
        return bool(asmr.enabled() and (
            caps.native or caps.server and trusted_transport(getattr(self.shell.page, "url", "") or "")))

    @property
    def signed_in(self) -> bool:
        return self._account is not None and self._account.active

    @property
    def can_remember(self) -> bool:
        return self.shell.caps.native and not self.shell.page.web

    @property
    def saved_login(self) -> bool:
        """A sign-in kept on this device, whether it was taken up yet or not."""
        return self.can_remember and _remembered(asmr.custom_server())

    def _storage(self):
        if self._vault is None:
            self._vault = _storage()
        return self._vault

    def _disconnect(self) -> None:
        if self._account is not None:
            self._account.close()
        self._account = None
        self.shell.state.asmr_name = ""
        self.feeds.clear()
        self._reset_marks()
        self.state.busy = self.state.remembered = False
        self.state.error = ""
        self.state.epoch += 1

    def close(self) -> None:
        """The window closes, or the site or server changes: the sign-in ends here (a kept one
        comes back with ``restore``)."""
        instance = self._account
        if instance is not None and instance.server:
            client.release_server_token(instance.server, id(self))
        self._disconnect()
        self._tried = False

    async def _forget(self) -> None:
        if not self.can_remember:
            return
        server = asmr.custom_server()
        async with self._vault_lock:  # a sign-in still being written goes too
            if not _remembered(server):
                return
            _set_remembered(False, server)  # never restored again, even if the vault refuses
            try:
                await self._storage().remove(_storage_key(server), **_options())
            except Exception:
                notice(self.shell.page, "warning", tr(
                    "Auto sign-in is off. Could not remove the item from secure storage.",
                    "已关闭自动登录，系统安全存储中的记录未能删除。",
                    "自動ログインを停止しましたが、安全なストレージの項目を削除できませんでした。"))

    async def sign_out(self, *, expired: bool = False) -> None:
        server = self._account.server if self._account is not None else ""
        if server:
            # This window's sign-in ends; the server goes on with another window's, if any.
            client.release_server_token(server, id(self))
            self.shell.works.clear("asmr", keep_play=True)  # (before the page hears of the sign-out)
        self._disconnect()
        if server:
            self._server_account_changed()
        self._tried = True
        if expired:
            self.state.error = str(SignInRequired())
        await self._forget()

    async def _persist(self, instance: Account) -> None:
        if not self.can_remember or not self.state.remembered:
            return
        async with self._vault_lock:
            if self._account is not instance:
                return  # signed out before it was written
            try:
                await self._storage().set(_storage_key(instance.server), instance.for_storage(), **_options())
                _set_remembered(True, instance.server)
            except Exception:
                _set_remembered(False, instance.server)
                if self._account is instance:
                    self.state.remembered = False
                    notice(self.shell.page, "warning", tr(
                        "Signed in for this session. Secure storage is unavailable.",
                        "本次登录成功，系统安全存储不可用，关闭后需重新登录。",
                        "ログインしました。安全なストレージが使えないため、次回は再ログインが必要です。"))

    async def restore(self) -> None:
        """The remembered sign-in, once per window (after ASMR.one is chosen, or its settings open)."""
        if self._tried or self.state.busy or self.signed_in or not self.allowed or not self.saved_login:
            return
        self._tried = True
        epoch = self.state.epoch
        server = asmr.custom_server()  # the server whose sign-in is read
        self.state.error = ""
        self.state.busy = True
        try:
            async with self._vault_lock:
                value = await self._storage().get(_storage_key(server), **_options())
            if epoch != self.state.epoch or asmr.custom_server() != server:
                return  # the server changed meanwhile (closing reset this window)
            if not value:
                _set_remembered(False, server)
                return
            instance = Account.from_storage(value, server)
            await asyncio.to_thread(instance.verify)
        except SignInRequired:
            if epoch == self.state.epoch:
                self.state.error = str(SignInRequired())
                await self._forget()
            return
        except Exception:
            # Offline, or the vault is locked: kept, and tried again when the site shows next; a guest meanwhile.
            if epoch == self.state.epoch:
                self._tried = False
                self.state.error = tr("The saved sign-in could not be checked.", "已保存登录，但这次没能连上。",
                                      "保存したログインを確認できませんでした。")
            return
        finally:
            if epoch == self.state.epoch:
                self.state.busy = False
        if epoch == self.state.epoch and self.allowed and asmr.custom_server() == server:
            self._start(instance, remember=True)

    async def retry(self) -> None:
        """Try the kept sign-in again (after the site could not be reached)."""
        self._tried = False
        await self.restore()

    def _start(self, instance: Account, *, remember: bool) -> None:
        self._account = instance
        if instance.server:  # the self-hosted server has no guest: the account reads everything
            client.set_server_token(instance.server, instance.token, id(self))
            self.shell.works.clear("asmr", keep_play=True)
            self._server_account_changed()
        self.feeds.clear()
        self._reset_marks()
        self.state.epoch += 1
        self.state.error = ""
        self.state.remembered = remember and self.can_remember
        self.shell.state.asmr_name = instance.name

    def _server_account_changed(self) -> None:
        """Lists read before (perhaps refused for want of a sign-in, or let in by it) are read
        again; open works were dropped first, and their pages load anew."""
        self.shell.asmr_home.account_changed()
        self.shell.page.run_task(self.shell.search.server_changed)

    async def sign_in(self, name: str, password: str, remember: bool) -> bool:
        if self.state.busy or not self.allowed:
            return False
        epoch = self.state.epoch
        self.state.error = ""
        self.state.busy = True
        try:
            instance = await asyncio.to_thread(Account.sign_in, name, password)
        except Exception as exc:
            if epoch == self.state.epoch:
                self.state.error = str(exc) if isinstance(exc, asmr.AsmrError) else tr(
                    "Sign-in failed. Try again.", "登录失败，请重试。", "ログインできません。もう一度お試しください。")
            return False
        finally:
            if epoch == self.state.epoch:
                self.state.busy = False
        if epoch != self.state.epoch or not self.allowed:
            return False
        if self._account is not None:
            self._account.close()
        if not remember:
            await self._forget()
        self._start(instance, remember=remember)
        await self._persist(instance)
        self._tried = True
        return True

    async def call(self, epoch: int, function, *args):
        """Run for the account that opened the page only; a sign-out drops the result."""
        instance = self._account
        if epoch != self.state.epoch or not self.allowed or instance is None or not instance.active:
            raise SignInRequired()
        try:
            result = await asyncio.to_thread(function, instance, *args)
        except SignInRequired:
            if self._account is instance:
                await self.sign_out(expired=True)
            raise
        if self._account is not instance:
            raise SignInRequired()
        return result

    # ── one work's marks (the work page) ─────────────────────────────────────
    def _reset_marks(self) -> None:
        marks = self.marks
        marks.work_id, marks.epoch, marks.mine = 0, -1, None
        marks.loading = marks.busy = False
        marks.error = ""

    def _current(self, work_id: int, epoch: int) -> bool:
        return self.marks.work_id == work_id and self.marks.epoch == epoch == self.state.epoch

    async def load_marks(self, work_id: int, *, again: bool = False) -> None:
        """The work's marks for the signed-in account; kept while the same work stays open."""
        marks, epoch = self.marks, self.state.epoch
        if not self.signed_in:
            return
        if not again and marks.work_id == work_id and marks.epoch == epoch and (marks.mine or marks.loading):
            return
        marks.work_id, marks.epoch, marks.mine = work_id, epoch, None
        marks.loading, marks.busy, marks.error = True, False, ""
        try:
            found = await self.call(epoch, Account.mine, work_id)
        except Exception as exc:
            if self._current(work_id, epoch):
                marks.loading = False
                marks.error = self._message(exc)
            return
        if self._current(work_id, epoch):
            marks.mine, marks.loading = found, False

    def _message(self, exc: Exception) -> str:
        if isinstance(exc, asmr.AsmrError):
            return str(exc)
        return tr("Could not reach ASMR.one. Try again.", "无法连接 ASMR.one，请重试。",
                  "ASMR.one に接続できません。もう一度お試しください。")

    async def _change(self, work_id: int, function, *args) -> bool:
        """One write at a time; the page shows the result the site took (or the error)."""
        marks, epoch = self.marks, self.state.epoch
        if marks.busy or marks.mine is None or not self._current(work_id, epoch):
            return False
        marks.busy, marks.error = True, ""
        try:
            async with self._writes:  # after a "Listening" mark being written: this choice comes last
                if not self._current(work_id, epoch) or marks.mine is None:
                    if self._current(work_id, epoch):
                        marks.busy = False
                    return False  # another work (or account) since: its marks are not this one's
                found = await self.call(epoch, function, work_id, *args, marks.mine)
        except Exception as exc:
            if self._current(work_id, epoch):
                marks.busy = False
                notice(self.shell.page, "error", tr("ASMR.one did not save the change", "ASMR.one 未保存这项更改",
                                                     "ASMR.one に保存できませんでした"), self._message(exc))
                if not isinstance(exc, SignInRequired):
                    self.shell.page.run_task(self.load_marks, work_id, again=True)  # show what the site has
            return False
        if self._current(work_id, epoch):
            marks.mine, marks.busy = found, False
            self.feeds.clear()  # the account's lists changed
        return True

    async def set_progress(self, work_id: int, progress: str) -> bool:
        return await self._change(work_id, Account.set_progress, progress)

    async def set_rating(self, work_id: int, rating: int) -> bool:
        return await self._change(work_id, Account.set_rating, rating)

    async def set_in_playlist(self, work_id: int, code: str, playlist_id: str, wanted: bool) -> bool:
        return await self._change(work_id, lambda account, wid, *rest: account.set_in_playlist(wid, code, *rest),
                                  playlist_id, wanted)

    async def played(self, work_id: int, epoch: int) -> None:
        """Playing a work marks it "Listening" when it has no mark yet (Settings can turn this off).

        ``epoch``: the sign-in the work was played under; another account's is left alone."""
        if not self.signed_in or not app_config.asmr_auto_mark or epoch != self.state.epoch:
            return
        try:
            async with self._writes:
                if self.marks.busy and self._current(work_id, epoch):
                    return  # the listener is choosing a mark on the work page: theirs wins
                mine = await self.call(epoch, Account.mine, work_id)  # read now: a mark may have just been set
                if mine.progress:
                    return
                found = await self.call(epoch, Account.set_progress, work_id, "listening", mine)
        except Exception as exc:
            logger.info("ASMR.one: could not mark the work as listening (%s)", type(exc).__name__)
            return
        self.feeds.clear()
        if self._current(work_id, epoch):  # (a choice waiting for this write then starts from it)
            self.marks.mine = found
