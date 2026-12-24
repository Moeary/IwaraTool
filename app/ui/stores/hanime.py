"""A window owns its Hanime1 sign-in. Private lists and account state die together."""
from __future__ import annotations

import asyncio
import hashlib
import os
import sys
from dataclasses import dataclass
from urllib.parse import urlsplit

import flet as ft

from ...config import app_config
from ...core import hanime1
from ...core.hanime1.account import Account
from ...core.hanime1.social import SignInRequired
from ...i18n import tr
from ..services.notify import notice


@ft.observable
@dataclass
class LoginState:
    busy: bool = False
    error: str = ""
    remembered: bool = False
    cleanup_pending: bool = False
    epoch: int = 0


def _storage():
    from flet_secure_storage import SecureStorage

    return SecureStorage()


def _options() -> dict:
    # Ad-hoc macOS builds have no keychain access group entitlement. Select
    # the user's login keychain, including for reads and removal.
    if sys.platform == "darwin":
        from flet_secure_storage import MacOsOptions

        return {"macos": MacOsOptions(account_name="io.github.moeary.iwaratool",
                                      uses_data_protection_keychain=False)}
    return {}


def _storage_key() -> str:
    # A test profile and a normal installation must never restore one another's session.
    path = os.path.realpath(app_config.app_data_dir)
    return "iwaratool.hanime1." + hashlib.sha256(os.fsencode(path)).hexdigest()[:20]


def trusted_transport(url: str) -> bool:
    """What is typed into a page at ``url`` travels encrypted, or not at all.  (Flet gives the address of the
    browser's WebSocket: ``wss://host`` for a page opened over HTTPS.)"""
    try:
        parsed = urlsplit(url)
        return bool(parsed.hostname and (parsed.scheme in ("https", "wss") or (
            parsed.scheme in ("http", "ws") and parsed.hostname in ("127.0.0.1", "::1", "localhost"))))
    except ValueError:
        return False


class HanimeSession:
    def __init__(self, shell):
        self.shell = shell
        self.state = LoginState()
        self._account: Account | None = None
        self._pending: Account | None = None
        self._saved = b""
        self._vault_lock = asyncio.Lock()
        self._vault = None
        self._tried = False

    @property
    def allowed(self) -> bool:
        caps = self.shell.caps
        return bool(hanime1.enabled() and self.shell.state.rating != "general" and (
            caps.native or caps.server and trusted_transport(getattr(self.shell.page, "url", "") or "")))

    @property
    def signed_in(self) -> bool:
        return self._account is not None and self._account.active

    @property
    def can_remember(self) -> bool:
        return self.shell.caps.native and not self.shell.page.web

    @property
    def saved_login(self) -> bool:
        return self.can_remember and app_config.hanime1_remembered

    def _storage(self):
        if self._vault is None:
            self._vault = _storage()
        return self._vault

    def _disconnect(self) -> None:
        for instance in (self._pending, self._account):
            if instance is not None:
                instance.close()
        self._account = self._pending = None
        self._saved = b""
        self.shell.state.hanime_name = ""
        self.shell.hanime_feeds.clear()
        self.shell.hanime_home.clear_private()
        self.state.busy = self.state.remembered = False
        self.state.error = ""
        self.state.epoch += 1

    def close(self) -> None:
        self._disconnect()
        self._tried = False

    async def _forget(self, epoch: int) -> None:
        if not self.can_remember:
            return
        async with self._vault_lock:
            if self.state.epoch != epoch or not (self.saved_login or self.state.cleanup_pending):
                return
            # Even if the vault is locked, a sign-out must prevent auto-restore.
            app_config.hanime1_remembered = False
            try:
                await self._storage().remove(_storage_key(), **_options())
                self.state.cleanup_pending = False
            except Exception:
                self.state.cleanup_pending = True
                notice(self.shell.page, "warning", tr(
                    "Auto sign-in is off. Could not remove the item from secure storage.",
                    "已关闭自动登录，系统安全存储中的记录未能删除。", "自動ログインを停止しましたが、安全なストレージの項目を削除できませんでした。"),
                    action=tr("Retry", "重试", "再試行"), on_action=lambda: self.shell.page.run_task(self._forget, epoch))

    async def sign_out(self, *, expired: bool = False) -> None:
        self._disconnect()
        self._tried = True
        if expired:
            self.state.error = str(SignInRequired())
        await self._forget(self.state.epoch)

    async def _persist(self, instance: Account) -> None:
        if not self.can_remember or not self.state.remembered:
            return
        async with self._vault_lock:
            if self._account is not instance or not instance.active or not self.state.remembered:
                return
            value = instance.for_storage()
            digest = hashlib.sha256(value.encode()).digest()
            if digest == self._saved:
                return
            try:
                await self._storage().set(_storage_key(), value, **_options())
                app_config.hanime1_remembered = True
                self.state.cleanup_pending = False
                if instance is self._account:
                    self._saved = digest
            except Exception:
                if self._account is instance:
                    self.state.remembered = False
                    self.state.cleanup_pending = self.state.cleanup_pending or self.saved_login
                    app_config.hanime1_remembered = False
                    notice(self.shell.page, "warning", tr(
                        "Signed in for this session. Secure storage is unavailable.",
                        "本次登录成功，系统安全存储不可用，关闭后需重新登录。",
                        "ログインしました。安全なストレージが使えないため、次回は再ログインが必要です。"))

    async def restore(self, *, retry: bool = False) -> None:
        if ((self._tried and not retry) or self.state.busy or self.signed_in or not self.shell.state.hanime
                or not self.allowed or not self.saved_login):
            return
        self._tried = True
        self.state.error = ""
        self.state.busy = True
        epoch = self.state.epoch
        value = None
        try:
            async with self._vault_lock:
                value = await self._storage().get(_storage_key(), **_options())
                if not value and epoch == self.state.epoch:
                    app_config.hanime1_remembered = False
        except Exception:
            if epoch == self.state.epoch:
                self.state.error = tr("Cannot read secure storage. Unlock it and retry.",
                                      "无法读取系统安全存储，请解锁后重试。",
                                      "安全なストレージを読み込めません。ロックを解除し、再試行してください。")
        finally:
            if epoch == self.state.epoch:
                self.state.busy = False
        if value and epoch == self.state.epoch and self.allowed:
            await self.sign_in(value, True, restoring=True)

    async def sign_in(self, value: str, remember: bool, *, restoring: bool = False) -> bool:
        if self.state.busy or self.signed_in or not self.allowed:
            return False
        epoch = self.state.epoch
        self._tried = True
        self.state.error = ""
        self.state.busy = True
        try:
            instance = self._pending = Account(value, rating=lambda: self.shell.state.rating)
            await asyncio.to_thread(instance.verify)
            if epoch != self.state.epoch or not self.allowed:
                return False
            if not remember:
                await self._forget(epoch)
            if epoch != self.state.epoch or not instance.active:
                return False
            self._account, self._pending = instance, None
            if restoring:
                # Verification may rotate the session. Only persist a changed value.
                self._saved = hashlib.sha256(value.encode()).digest()
            self.shell.hanime_feeds.clear()
            self.shell.hanime_home.clear_private()
            self.state.epoch += 1
            epoch = self.state.epoch
            self.state.remembered = remember and self.can_remember
            self.shell.state.hanime_name = instance.name
            await self._persist(instance)
            return self._account is instance
        except Exception as exc:
            if epoch == self.state.epoch:
                self.state.error = str(exc) if isinstance(exc, hanime1.HanimeError) else tr(
                    "Sign-in failed. Try again.", "登录失败，请重试。", "ログインできません。もう一度お試しください。")
                if restoring and isinstance(exc, SignInRequired):
                    await self._forget(epoch)
            return False
        finally:
            if epoch == self.state.epoch:
                if self._pending:
                    self._pending.close()
                    self._pending = None
                self.state.busy = False

    async def call(self, epoch: int, function, *args):
        """Run only for the account that opened the page. Drop results after sign-out."""
        instance = self._account
        if epoch != self.state.epoch or not self.allowed or not instance:
            raise SignInRequired()
        try:
            result = await asyncio.to_thread(function, instance, *args)
        except SignInRequired:
            if self._account is instance:
                await self.sign_out(expired=True)
            raise
        if self._account is not instance:
            raise SignInRequired()
        await self._persist(instance)
        if self._account is not instance:
            raise SignInRequired()
        return result
