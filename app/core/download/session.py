"""Login state, API calls and download proxies of the manager."""

from __future__ import annotations

import threading
from datetime import datetime

from ...config import app_config
from ...i18n import tr
from ...logging_setup import get_logger
from ...signal_bus import signal_bus
from ..api.auth_tokens import token_is_expired

logger = get_logger(__name__)


class SessionMixin:
    """Login state, API calls and download proxies of the manager."""

    def set_login(self, logged_in: bool, token: str | None = None):
        with self._auth_lock:
            if logged_in and token:
                app_config.auth_token = token
                app_config.auth_token_saved_at = datetime.now().isoformat(timespec="seconds")
            elif not logged_in:
                self.api.logout()
                app_config.auth_token = ""
                app_config.auth_token_saved_at = ""

    def end_refused_login(self, session) -> bool:
        """Forget a login the site no longer takes.  False when another one came since: that one stays."""
        with self._api_lock:  # sign-ins hold it too
            if not self.api.holds(session):
                return False
            try:
                self.set_login(False)
            except OSError:  # signed out all the same; the next start finds the old token refused again
                logger.exception("The refused login could not be taken out of the settings")
            return True

    def _login_refused(self, session) -> None:
        """In a thread of its own: the request that found out may hold what a new sign-in waits for."""
        from .. import account

        threading.Thread(target=account.login_refused, args=(self, session), name="iwara-login-refused", daemon=True).start()

    def set_login_pending(self, pending: bool):
        """Hold automatic retries while a sign-in is on its way."""
        with self._lock:
            self._login_pending = bool(pending)

    def restore_cached_login(self) -> bool:
        with self._auth_lock:
            token = (app_config.auth_token or "").strip()
            if not (app_config.auth_enabled and token):
                return False
            # Restoring at bootstrap is offline; HTTP calls obtain access as needed.
            if not token_is_expired(token):
                self.api.restore_refresh_token(token)
                return True
            self.api.logout()
            app_config.auth_token = ""
            app_config.auth_token_saved_at = ""
        signal_bus.log_message.emit(
            tr(
                "[Login] Cached token expired, signing in again",
                "[登录] 缓存的 Token 已过期，将重新登录",
                "[ログイン] 保存済み Token の期限が切れたため再ログインします",
            )
        )
        return False

    def apply_config(self):
        """Apply proxy settings from app_config to the scraper."""
        with self._auth_lock:
            if app_config.api_proxy_enabled and app_config.api_proxy_url:
                self.api.set_proxy(app_config.api_proxy_url)
            else:
                self.api.set_proxy("")

    def _download_request_proxies(self) -> dict[str, str | None]:
        proxy_url = (app_config.download_proxy_url or "").strip()
        if app_config.download_proxy_enabled and proxy_url:
            return {"http": proxy_url, "https": proxy_url}
        return {"http": None, "https": None}

    def _api_call(self, method_name: str, *args, **kwargs):
        """Serialize access to the shared session."""
        with self._api_lock:
            method = getattr(self.api, method_name)
            return method(*args, **kwargs)

    def _current_token(self) -> str:
        # Lock-free snapshot: must not wait for an in-flight _api_call.
        return self.api.token or ""
