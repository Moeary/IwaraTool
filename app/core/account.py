"""Iwara sign-in shared by both interfaces: restore at start-up, complete a login, log out.

Blocking (the login is an HTTP request): call from a worker thread.  Each
step saves the state and announces it on ``signal_bus.login_state_changed``.
"""
from __future__ import annotations

from collections.abc import Callable

from ..config import app_config
from ..i18n import tr
from ..signal_bus import signal_bus


def is_logged_in(manager) -> bool:
    return manager.api.has_session


def current_profile(manager) -> dict[str, str]:
    """The signed-in account's name, user name and avatar URL (blocking; ``{}`` when unknown).

    ``GET /user`` first; when that fails and the saved login is a user name
    (not an e-mail), its public profile.
    """
    from .search.normalize import avatar_url

    if not is_logged_in(manager):
        return {}
    api = manager.api
    user, _error = api.get_current_user()
    if not user:
        login_name = str(app_config.username or "").strip()
        if login_name and "@" not in login_name:
            profile, _error = api.get_user_profile(login_name)
            user = profile.get("user") if isinstance(profile, dict) else None
    if not isinstance(user, dict):
        return {}
    return {
        "id": str(user.get("id", "") or ""),
        "name": str(user.get("name", "") or user.get("username", "") or ""),
        "username": str(user.get("username", "") or ""),
        "avatar_url": avatar_url(user),
    }


def saved_credentials() -> tuple[str, str] | None:
    if app_config.auth_enabled and app_config.username and app_config.password:
        return str(app_config.username), str(app_config.password)
    return None


def complete_login(manager, credential: str, password: str) -> None:
    """After ``api.login`` succeeded: keep the credentials and the token, tell everyone."""

    app_config.username = str(credential or "").strip()
    app_config.password = str(password or "")
    app_config.auth_enabled = True
    manager.set_login(True, manager.api.refresh_token)
    signal_bus.login_state_changed.emit(True)
    signal_bus.log_message.emit(
        tr("[Login] Success. Token cached", "[登录] 成功！已获取并缓存 Token", "[ログイン] 成功。Token を保存しました")
    )


def login(manager, credential: str, password: str) -> tuple[bool, str]:
    """Sign in with a user name or e-mail; on success the state is saved and announced."""

    return _sign_in(manager, lambda: (credential, password), "login", credential, password)


def login_with_token(manager, token: str) -> tuple[bool, str]:
    """Take up a browser's login by its token (``IwaraAPI.login_with_token``), good for as long as the token is.

    A saved password goes: it may be another account's, and would sign in to that once the token has expired.
    """

    def whose() -> tuple[str, str]:
        user, _error = manager._api_call("get_current_user")
        return str((user or {}).get("username", "") or ""), ""

    return _sign_in(manager, whose, "login_with_token", token)


def _sign_in(manager, credentials: Callable[[], tuple[str, str]], method: str, *args: str) -> tuple[bool, str]:
    manager.set_login_pending(True)
    try:
        ok, message = manager._api_call(method, *args)
        if ok:
            complete_login(manager, *credentials())
        else:
            signal_bus.log_message.emit(tr(f"[Login failed] {message}", f"[登录失败] {message}", f"[ログイン失敗] {message}"))
        return bool(ok), str(message or "")
    finally:
        manager.set_login_pending(False)


def logout(manager) -> None:
    manager.set_login(False)
    signal_bus.login_state_changed.emit(False)
    signal_bus.log_message.emit(tr("[Logout] Token cleared", "[退出登录] Token 已清除", "[ログアウト] Token を削除しました"))


def restore_login(manager) -> bool:
    """At start-up: the cached token if still valid, else a silent login with saved credentials."""

    if manager.restore_cached_login():
        if manager._api_call("validate_auth"):
            signal_bus.login_state_changed.emit(True)
            return True
        manager.set_login(False)
        signal_bus.login_state_changed.emit(False)
    credentials = saved_credentials()
    if credentials is None:
        return False
    ok, _message = login(manager, *credentials)
    return ok


def login_refused(manager, session) -> None:
    """The site ended the login while the app runs (``IwaraAPI.on_refused``): the saved password signs in again,
    as at start-up; without one the user hears of it, once."""
    if not manager.end_refused_login(session):
        return
    signal_bus.login_state_changed.emit(False)
    credentials = saved_credentials()
    if credentials is not None and login(manager, *credentials)[0]:
        return
    signal_bus.desktop_notification_requested.emit("Iwara", tr(
        "Iwara login expired. Sign in again.", "Iwara 登录已失效，请重新登录。",
        "Iwara のログイン期限が切れました。再ログインしてください。"))
