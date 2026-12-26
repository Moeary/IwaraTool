"""Iwara API client."""
from __future__ import annotations

import hashlib
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

from requests import RequestException

from ...config import app_config
from ...i18n import tr
from ...logging_setup import get_logger
from .. import net_policy, site as sites, web_session
from .auth_tokens import pasted_token, token_is_expired
from .endpoints import BASE_API, DEFAULT_API_HEADERS
from .errors import (
    _extract_api_message,
    _friendly_http_response,
    _friendly_login_failure,
    _friendly_network_error,
    _friendly_request_error,
    _try_response_json,
)
from .listings import ListingApiMixin
from .users import UserApiMixin
from .videos import VideoApiMixin

logger = get_logger(__name__)
ACCESS_MARGIN = 30
REFRESH_BACKOFF = 5


@dataclass
class _AuthState:
    refresh: str = field(default="", repr=False)
    access: str = field(default="", repr=False)
    closed: bool = False
    rejected: bool = False
    told: bool = False  # somebody knows of the refusal
    on_refused: Callable[[_AuthState], None] | None = field(default=None, repr=False)
    retry_at: float = 0
    error: str = ""
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


def _token_rejected(status: int, data: Any) -> bool:
    message = _extract_api_message(data).casefold()
    return status == 401 or message in {
        "errors.invalidtoken", "errors.expiredtoken", "errors.invalidaccesstoken", "errors.invalidrefreshtoken",
        "errors.tokenexpired", "errors.tokeninvalid", "invalid token", "token expired",
    }


class IwaraAPI(VideoApiMixin, UserApiMixin, ListingApiMixin):
    """Low-level stateful client for the Iwara REST API.

    All methods are synchronous and designed to run inside worker threads.
    """

    def __init__(self):
        self.scraper = web_session.new_session()
        net_policy.install(
            self.scraper,
            min_interval=lambda: max(0, app_config.request_min_interval_ms) / 1000.0,
            max_retries=lambda: app_config.request_max_retries,
        )
        self._auth = _AuthState()
        # Called once for a login the site no longer takes, on the thread whose request found out.
        self.on_refused: Callable[[_AuthState], None] | None = None

    # ── Internal helpers ─────────────────────────────────────────────────────

    @property
    def token(self) -> str | None:
        """Access token snapshot for file transfers and other nonblocking readers."""
        auth = self._auth
        return (auth.access or None) if not auth.closed else None

    @property
    def refresh_token(self) -> str:
        return self._auth.refresh

    @property
    def has_session(self) -> bool:
        auth = self._auth
        return bool(auth.refresh and not auth.closed and not auth.rejected)

    def share_auth(self, other: IwaraAPI) -> None:
        """Workers keep independent HTTP sessions and reuse the same access-token refresh."""
        self._auth = other._auth

    def _replace_auth(self, new: _AuthState) -> None:
        # Logout can run on the UI thread. An in-flight refresh may finish,
        # but it cannot publish a credential from this closed session.
        self._auth.closed = True
        new.on_refused = self.on_refused
        self._auth = new

    def holds(self, session: _AuthState) -> bool:
        return self._auth is session

    def restore_refresh_token(self, token: str) -> None:
        if token != self.refresh_token:
            self._replace_auth(_AuthState(refresh=token))

    def validate_auth(self) -> bool:
        """Exchange a cached refresh token, keeping the session on temporary network errors."""
        auth = self._auth
        auth.told = True  # who asks sees to a refusal
        try:
            self._auth_headers(session=auth)
        except RuntimeError:
            pass
        auth.told = auth.rejected
        return self.has_session

    def _auth_headers(self, *, rejected_token: str = "", session: _AuthState | None = None) -> dict[str, str]:
        auth = self._auth if session is None else session
        try:
            return self._session_headers(auth, rejected_token)
        finally:
            if auth.rejected and not auth.closed:
                with auth.lock:
                    first, auth.told = not auth.told, True
                if first and auth.on_refused is not None:
                    auth.on_refused(auth)

    def _session_headers(self, auth: _AuthState, rejected_token: str) -> dict[str, str]:
        with auth.lock:
            if auth.closed or not auth.refresh or auth.rejected:
                return {}
            if auth.access and auth.access != rejected_token and not token_is_expired(auth.access, margin_seconds=ACCESS_MARGIN):
                return {"Authorization": f"Bearer {auth.access}"}
            if auth.access == rejected_token:
                auth.access = ""
            if time.monotonic() >= auth.retry_at:
                access, error, rejected = self._exchange_refresh(auth.refresh)
                if auth.closed:
                    return {}
                auth.access, auth.error, auth.rejected = access, error, rejected
                auth.retry_at = 0 if auth.access else time.monotonic() + REFRESH_BACKOFF
            if auth.access:
                return {"Authorization": f"Bearer {auth.access}"}
            if not auth.rejected:
                raise RuntimeError(auth.error)
            return {}

    def _headers(
        self, extra: dict[str, str] | None = None, *, auth: bool = True, site: str | None = None,
        session: _AuthState | None = None,
    ) -> dict[str, str]:
        headers = dict(DEFAULT_API_HEADERS)
        headers.update(sites.api_headers(site))
        if auth:
            headers.update(self._auth_headers(session=session))
        if extra:
            headers.update(extra)
        return headers

    def _get_json(self, url: str, **kwargs) -> Any:
        """GET request returning parsed JSON, or raises on failure.

        A post asked for under the other site's header answers
        ``errors.differentSite`` with its real site; that is retried once
        there, so a link or record with the wrong site still resolves (the
        returned post carries its ``siteId``).
        """
        extra_headers = kwargs.pop("headers", None)
        session = self._auth
        site = None
        for _attempt in range(2):
            try:
                resp = self._request_with_auth(self.scraper.get, url, headers=extra_headers, site=site,
                                               session=session, **kwargs)
            except RequestException as exc:
                raise RuntimeError(_friendly_request_error(exc)) from exc
            ok, data, parse_error = _try_response_json(
                resp,
                action=tr("API request", "API 请求", "API リクエスト"),
            )
            correct = sites.different_site(data) if ok else ""
            if not correct or correct == site:
                break
            resp.close()
            logger.debug("%s belongs to %s; asking there", url, correct)
            site = correct
        try:
            if resp.status_code >= 400 or sites.different_site(data if ok else None):
                api_message = _extract_api_message(data) if ok else ""
                if api_message:
                    raise RuntimeError(f"HTTP {resp.status_code}: {api_message}")
                raise RuntimeError(parse_error or _friendly_http_response(resp))
            if not ok:
                raise RuntimeError(parse_error)
            return data
        finally:
            resp.close()

    def _request_with_auth(self, send, url: str, *, headers=None, site=None, require_auth: bool = False,
                           session: _AuthState | None = None, **kwargs):
        session = self._auth if session is None else session
        headers = self._headers(headers, site=site, session=session)
        bearer = headers.get("Authorization", "")
        if require_auth and not bearer:
            raise RuntimeError(tr("Sign in to Iwara again.", "请重新登录 Iwara。", "Iwara に再ログインしてください。"))
        resp = send(url, headers=headers, timeout=30, **kwargs)
        if not bearer.startswith("Bearer ") or resp.status_code < 400:
            return resp
        try:
            data = resp.json()
        except ValueError:
            data = None
        if not _token_rejected(resp.status_code, data):
            return resp
        try:
            renewed = self._auth_headers(rejected_token=bearer.removeprefix("Bearer "), session=session)
        except RuntimeError:
            resp.close()
            raise
        if renewed and renewed["Authorization"] != bearer:
            resp.close()
            return send(url, headers={**headers, **renewed}, timeout=30, **kwargs)
        if require_auth and session.rejected:
            resp.close()
            raise RuntimeError(session.error)
        return resp

    # ── X-Version computation ────────────────────────────────────────────────

    @staticmethod
    def compute_x_version(file_url: str, salt: str) -> str:
        """sha1("{uuid}_{expires}_{salt}") as required by Iwara's file API."""
        m = re.search(r"/file/([^?#]+)", file_url)
        filename = m.group(1) if m else ""
        qs = parse_qs(urlparse(file_url).query)
        expires = qs.get("expires", [""])[0]
        raw = f"{filename}_{expires}_{salt}"
        return hashlib.sha1(raw.encode()).hexdigest()

    # ── Auth ─────────────────────────────────────────────────────────────────

    def login(self, credential: str, password: str) -> tuple[bool, str]:
        """Login with username or email + password.

        Returns (success, error_message).
        Exchange the login token for the access token before exposing the session.
        """
        resp = None
        try:
            resp = self.scraper.post(
                f"{BASE_API}/user/login",
                json={"email": credential, "password": password},
                headers=self._headers({"Content-Type": "application/json"}, auth=False),
                timeout=30,
            )
            ok, data, parse_error = _try_response_json(
                resp,
                action=tr("login request", "登录请求", "ログインリクエスト"),
            )
            if not ok:
                return False, parse_error
            if not isinstance(data, dict):
                return False, tr(
                    f"Login API returned unexpected response type: {type(data).__name__}",
                    f"登录接口返回格式异常: {type(data).__name__}",
                    f"ログイン API の応答形式が不正です: {type(data).__name__}",
                )
            refresh = data.get("token")
            if 200 <= resp.status_code < 300 and isinstance(refresh, str) and refresh:
                access, message, _rejected = self._exchange_refresh(refresh)
                if not access:
                    return False, message
                self._replace_auth(_AuthState(refresh=refresh, access=access))
                return True, ""
            msg = _extract_api_message(data)
            if resp.status_code >= 400:
                return False, _friendly_login_failure(msg, resp.status_code)
            return False, _friendly_login_failure(
                msg or tr("token is missing from response", "响应中缺少 token", "応答に token がありません"),
                resp.status_code,
            )
        except Exception as exc:
            return False, _friendly_network_error(exc, action=tr("login", "登录", "ログイン"))
        finally:
            if resp is not None:
                resp.close()

    def login_with_token(self, text: str) -> tuple[bool, str]:
        """Take up the login of a browser: ``text`` is the refresh token the site keeps there.

        Returns (success, error_message).  The session changes only once the token got an access token.
        """
        refresh = pasted_token(text)
        if not refresh:
            return False, tr("This is not an Iwara token.", "这不是 Iwara 的 Token。", "Iwara の Token ではありません。")
        if token_is_expired(refresh):
            return False, tr("This token has expired. Copy a new one from the browser.",
                             "这个 Token 已过期，请在浏览器里重新复制。",
                             "この Token は期限切れです。ブラウザーからコピーし直してください。")
        access, message, rejected = self._exchange_refresh(refresh)
        if rejected:
            message = tr("Iwara did not accept this token. Copy it again from a browser that is signed in.",
                         "Iwara 不接受这个 Token，请在已登录的浏览器里重新复制。",
                         "Iwara がこの Token を受け付けませんでした。ログイン中のブラウザーからコピーし直してください。")
        if not access:
            return False, message
        self._replace_auth(_AuthState(refresh=refresh, access=access))
        return True, ""

    def _exchange_refresh(self, refresh: str) -> tuple[str, str, bool]:
        """Return access token, error and whether the server rejected the refresh token."""
        action = tr("renewing Iwara login", "续期 Iwara 登录", "Iwara ログインの更新")
        resp = None
        try:
            resp = self.scraper.post(
                f"{BASE_API}/user/token",
                headers=self._headers({"Authorization": f"Bearer {refresh}"}, auth=False),
                timeout=30,
            )
            _ok, data, _parse_error = _try_response_json(resp, action=action)
            if not _ok and resp.status_code == 403:  # Cloudflare or a proxy: the login itself was not looked at
                return "", _parse_error, False
            token = data.get("accessToken") if isinstance(data, dict) else None
            if 200 <= resp.status_code < 300 and isinstance(token, str) and token:
                return token, "", False
            # Here it is the token that is judged: a revoked, expired or made-up one gets "forbidden", not a 401.
            if _token_rejected(resp.status_code, data) or _extract_api_message(data) == "errors.forbidden":
                return "", tr("Iwara login expired. Sign in again.", "Iwara 登录已失效，请重新登录。",
                              "Iwara のログイン期限が切れました。再ログインしてください。"), True
            return "", tr(f"Could not renew Iwara login (HTTP {resp.status_code}).",
                          f"无法续期 Iwara 登录（HTTP {resp.status_code}）。",
                          f"Iwara ログインを更新できませんでした（HTTP {resp.status_code}）。"), False
        except Exception as exc:
            return "", _friendly_network_error(exc, action=action), False
        finally:
            if resp is not None:
                resp.close()

    def logout(self) -> None:
        self._replace_auth(_AuthState())

    # ── Proxy ────────────────────────────────────────────────────────────────

    def set_proxy(self, proxy_url: str):
        if proxy_url:
            self.scraper.proxies = {"http": proxy_url, "https": proxy_url}
        else:
            self.scraper.proxies = {}
