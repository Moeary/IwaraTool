"""The Jellyfin / Emby API: sign-in, the signed-in account per kind, JSON requests and a short cache.

One account per kind for the whole program (the web server mode, where browser tabs of other
people share the process, offers neither server: ``mediaserver.available``). Only its token is
kept, never the password; the token goes to that server's address and nowhere else.

Authorization: Jellyfin takes the ``Authorization: MediaBrowser …`` header only (12.0 turned the
older headers and the ``api_key`` parameter off by default); Emby reads
``X-Emby-Authorization`` with ``X-Emby-Token``. A server on this network is reached directly,
any other through the program's proxy setting.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import quote, urlsplit

import requests

from ...config import app_config
from ...i18n import tr
from ...version import __version__
from .. import net_policy
from ..hanime1.network import page_proxies
from . import EMBY, JELLYFIN, KINDS, MediaServerError, SignInRequired, enabled, disabled_message, label, on_server, server

CLIENT_NAME = "IwaraTool"
_local = threading.local()
_lock = threading.Lock()
_accounts: dict[str, "Account"] = {}
_cache: dict[tuple, tuple[float, Any]] = {}
_cache_epoch = 0
CACHE_SECONDS = 120


@dataclass(frozen=True)
class Account:
    """A signed-in account on one server."""

    kind: str
    server: str  # the address that issued the token: it is sent nowhere else
    token: str
    user_id: str
    name: str = ""
    server_id: str = ""
    server_name: str = ""
    version: str = ""
    admin: bool = False

    def for_storage(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_storage(cls, value: str) -> "Account":
        try:
            data = json.loads(value)
        except (TypeError, ValueError):
            data = None
        if not isinstance(data, dict) or not data.get("token") or not data.get("user_id"):
            raise SignInRequired()
        fields = {name: data.get(name) for name in cls.__dataclass_fields__ if name in data}
        account = cls(**{**fields, "admin": bool(fields.get("admin"))})
        if account.kind not in KINDS:
            raise SignInRequired()
        return account


@dataclass(frozen=True)
class ServerInfo:
    name: str
    version: str
    server_id: str
    product: str  # "Jellyfin" or "Emby"


# Accounts ---------------------------------------------------------------------

def account(kind: str) -> Account | None:
    """The signed-in account of ``kind`` while its server is still the configured one."""
    with _lock:
        found = _accounts.get(kind)
    return found if found is not None and found.server == server(kind) else None


def set_account(kind: str, value: Account | None) -> None:
    """Sign ``kind`` in (or out, with ``None``); answers read for the last account go."""
    with _lock:
        changed = _accounts.get(kind) != value
        if value is None:
            _accounts.pop(kind, None)
        else:
            _accounts[kind] = value
    if changed:
        clear_cache(kind)


def signed_in(kind: str) -> bool:
    return account(kind) is not None


def device_id() -> str:
    """One id for this installation, so the server lists it as one device across sign-ins."""
    value = str(app_config.mediaserver_device_id or "")
    if len(value) < 16 or not value.isalnum():
        value = uuid.uuid4().hex
        app_config.mediaserver_device_id = value
    return value


def _device_name() -> str:
    import platform

    name = platform.node().split(".")[0] or platform.system() or "IwaraTool"
    return "".join(ch for ch in name if ch.isalnum() or ch in " -_")[:40] or "IwaraTool"


def _quoted(value: str) -> str:
    return quote(value, safe=" -_.")


def auth_headers(kind: str, token: str = "") -> dict[str, str]:
    value = (f'MediaBrowser Client="{CLIENT_NAME}", Device="{_quoted(_device_name())}", '
             f'DeviceId="{device_id()}", Version="{__version__}"')
    if token:
        value += f', Token="{token}"'
    if kind == JELLYFIN:
        return {"Authorization": value}
    headers = {"X-Emby-Authorization": value}
    if token:
        headers["X-Emby-Token"] = token
    return headers


# Transport --------------------------------------------------------------------

def _session() -> requests.Session:
    session = getattr(_local, "session", None)
    if session is None:
        session = requests.Session()
        session.trust_env = False  # no credentials from .netrc, no proxy from the environment by surprise
        session.headers.update({"User-Agent": f"{CLIENT_NAME}/{__version__}", "Accept": "application/json"})
        net_policy.install(session, min_interval=lambda: 0.0, max_retries=lambda: min(2, app_config.request_max_retries))
        _local.session = session
    return session


def proxies_for(url: str) -> dict[str, str]:
    """A server on this network directly ({} reads no proxy), any other through the program's proxy."""
    from ..asmr import targets

    host = urlsplit(url).hostname or ""
    return {} if not targets.public_host(host) else page_proxies(url)


def _failure(kind: str, exc: Exception | None = None, status: int = 0) -> MediaServerError:
    name = label(kind)
    if status == 403:
        return MediaServerError(tr(f"{name} refused the request (HTTP 403).", f"{name} 拒绝了请求（HTTP 403）。",
                                   f"{name} がリクエストを拒否しました（HTTP 403）。"))
    if status == 404:
        return MediaServerError(tr(f"Not found on {name}.", f"{name} 上找不到该内容。", f"{name} に見つかりません。"))
    if status:
        return MediaServerError(f"{name} HTTP {status}")
    detail = f" ({type(exc).__name__})" if exc else ""
    return MediaServerError(tr(f"Cannot reach {name}", f"无法连接 {name}", f"{name} に接続できません") + detail + ". " +
                            tr("Check the address, your network or the proxy settings.", "请检查地址、网络或代理设置。",
                               "アドレス、ネットワーク、プロキシ設定を確認してください。"))


def _unexpected(kind: str) -> MediaServerError:
    name = label(kind)
    return MediaServerError(tr(f"Unexpected response from {name}", f"{name} 响应异常", f"{name} の応答が不正です"))


def _send(kind: str, base: str, method: str, path: str, *, token: str = "", params: dict | None = None,
          body: Any = None, timeout: tuple[float, float] = (8, 25)) -> requests.Response:
    try:
        return _session().request(method, base + path, params=params, json=body, headers=auth_headers(kind, token),
                                  timeout=timeout, allow_redirects=False, proxies=proxies_for(base))
    except net_policy.RequestCancelled:
        raise
    except Exception as exc:
        raise _failure(kind, exc) from None


def _json(kind: str, response: requests.Response) -> Any:
    if response.status_code == 204 or not response.content:
        return None
    try:
        return response.json()
    except ValueError:
        raise _unexpected(kind) from None


def request(kind: str, method: str, path: str, *, params: dict | None = None, body: Any = None,
            signed: Account | None = None) -> Any:
    """JSON from ``path`` on ``kind``'s server with the signed-in account (raises ``MediaServerError``)."""
    if not enabled(kind):
        raise MediaServerError(disabled_message(kind))
    current = signed or account(kind)
    if current is None or current.server != server(kind):
        raise SignInRequired()
    response = _send(kind, current.server, method, path, token=current.token, params=params, body=body)
    if response.status_code == 401:
        with _lock:
            if _accounts.get(kind) == current:  # revoked (signed out on the server, or another password)
                _accounts.pop(kind, None)
        clear_cache(kind)
        raise SignInRequired(tr(f"The {label(kind)} sign-in has ended; sign in again.",
                                f"{label(kind)} 登录已失效，请重新登录。",
                                f"{label(kind)} のログインが切れました。再度ログインしてください。"))
    if response.status_code in (301, 302, 303, 307, 308):
        raise MediaServerError(tr("The server redirected the request; check its address (http or https?).",
                                  "服务器重定向了请求，请检查地址（http 还是 https？）。",
                                  "サーバーがリダイレクトしました。アドレス（http か https か）を確認してください。"))
    if response.status_code >= 400:
        raise _failure(kind, status=response.status_code)
    return _json(kind, response)


def get(kind: str, path: str, params: dict | None = None) -> Any:
    return request(kind, "GET", path, params=params)


def cached(kind: str, key: tuple, load, seconds: float = CACHE_SECONDS):
    """``load()`` once per ``key`` for a while; never across a sign-in change."""
    now = time.monotonic()
    full = (kind, *key)
    with _lock:
        hit = _cache.get(full)
        if hit and hit[0] > now:
            return hit[1]
        epoch = _cache_epoch
    value = load()
    with _lock:
        if epoch == _cache_epoch:
            if len(_cache) > 256:
                for stale in [k for k, (expires, _v) in _cache.items() if expires <= now]:
                    _cache.pop(stale, None)
            _cache[full] = (now + seconds, value)
    return value


def drop(kind: str, key: tuple) -> None:
    with _lock:
        _cache.pop((kind, *key), None)


def clear_cache(kind: str | None = None) -> None:
    global _cache_epoch
    with _lock:
        if kind is None:
            _cache.clear()
        else:
            for stale in [k for k in _cache if k[0] == kind]:
                _cache.pop(stale, None)
        _cache_epoch += 1


# Server and sign-in ---------------------------------------------------------------

def server_info(kind: str, base: str) -> ServerInfo:
    """The server's public information; refuses a server of the other kind."""
    if not base:
        raise MediaServerError(tr("Enter the server address first.", "请先填写服务器地址。", "先にサーバーのアドレスを入力してください。"))
    response = _send(kind, base, "GET", "/System/Info/Public", timeout=(6, 15))
    if response.status_code >= 400:
        raise _failure(kind, status=response.status_code)
    data = _json(kind, response)
    if not isinstance(data, dict) or not data.get("Id"):
        raise MediaServerError(tr(f"No {label(kind)} server answers at this address.",
                                  f"该地址上没有 {label(kind)} 服务器。",
                                  f"このアドレスに {label(kind)} サーバーはありません。"))
    product = "Jellyfin" if "jellyfin" in str(data.get("ProductName") or "").lower() else "Emby"
    if product != label(kind):
        raise MediaServerError(tr(f"This is a {product} server, not {label(kind)}.",
                                  f"这是 {product} 服务器，不是 {label(kind)}。",
                                  f"これは {label(kind)} ではなく {product} のサーバーです。"))
    return ServerInfo(str(data.get("ServerName") or "")[:100], str(data.get("Version") or "")[:40],
                      str(data.get("Id") or "")[:64], product)


def ping(kind: str, base: str) -> tuple[ServerInfo, float]:
    started = time.monotonic()
    info = server_info(kind, base)
    return info, time.monotonic() - started


def sign_in(kind: str, name: str, password: str) -> Account:
    """Sign in to ``kind``'s configured server with a user name and password (raises ``MediaServerError``)."""
    if not enabled(kind):
        raise MediaServerError(disabled_message(kind))
    base = server(kind)
    name = str(name or "").strip()
    if not name:
        raise MediaServerError(tr("Enter the user name.", "请输入用户名。", "ユーザー名を入力してください。"))
    info = server_info(kind, base)
    response = _send(kind, base, "POST", "/Users/AuthenticateByName", body={"Username": name, "Pw": str(password or "")})
    if response.status_code in (401, 403):
        raise MediaServerError(tr("Wrong user name or password.", "用户名或密码错误。", "ユーザー名またはパスワードが違います。"))
    if response.status_code >= 400:
        raise _failure(kind, status=response.status_code)
    data = _json(kind, response)
    user = data.get("User") if isinstance(data, dict) else None
    token = str(data.get("AccessToken") or "") if isinstance(data, dict) else ""
    if not token or not isinstance(user, dict) or not user.get("Id"):
        raise _unexpected(kind)
    policy = user.get("Policy") if isinstance(user.get("Policy"), dict) else {}
    if server(kind) != base:  # the address was changed while signing in
        sign_out(Account(kind, base, token, str(user["Id"])))
        raise SignInRequired()
    return Account(kind, base, token, str(user["Id"])[:64], str(user.get("Name") or name)[:100],
                   info.server_id, info.name, info.version, bool(policy.get("IsAdministrator")))


def verify(signed: Account) -> Account:
    """The stored token still works (``SignInRequired`` otherwise); the user's current name."""
    if signed.server != server(signed.kind):
        raise SignInRequired()
    data = request(signed.kind, "GET", f"/Users/{signed.user_id}", signed=signed)
    if not isinstance(data, dict) or str(data.get("Id") or "") != signed.user_id:
        raise SignInRequired()
    policy = data.get("Policy") if isinstance(data.get("Policy"), dict) else {}
    try:
        info = server_info(signed.kind, signed.server)
        found = {"server_name": info.name, "version": info.version, "server_id": info.server_id}
    except MediaServerError:
        found = {}
    from dataclasses import replace

    return replace(signed, name=str(data.get("Name") or signed.name)[:100],
                   admin=bool(policy.get("IsAdministrator", signed.admin)), **found)


def sign_out(signed: Account) -> None:
    """End the session on the server (best effort: the token is dropped here either way)."""
    try:
        _send(signed.kind, signed.server, "POST", "/Sessions/Logout", token=signed.token, timeout=(5, 10))
    except MediaServerError:
        pass


# Pictures ------------------------------------------------------------------------

def image_url(kind: str, item_id: str, image_type: str = "Primary", tag: str = "", *, width: int = 480,
              index: int | None = None) -> str:
    """A picture of an item on the configured server (``""`` without a server)."""
    base = server(kind)
    if not base or not item_id:
        return ""
    path = f"/Items/{quote(item_id, safe='')}/Images/{image_type}" + (f"/{int(index)}" if index is not None else "")
    query = f"maxWidth={int(width)}&quality=90" + (f"&tag={quote(tag, safe='')}" if tag else "")
    return f"{base}{path}?{query}"


class CoverSession:
    """The shared image cache's way to fetch a picture from one server (``trusted_media_url`` checked it)."""

    def __init__(self, kind: str):
        self.kind = kind

    def get(self, url: str, **kwargs):
        if not on_server(self.kind, url):
            raise _unexpected(self.kind)
        signed = account(self.kind)
        headers = auth_headers(self.kind, signed.token if signed else "")
        return _session().get(url, headers=headers, stream=True, timeout=kwargs.get("timeout", 30),
                              allow_redirects=False, proxies=proxies_for(url))


def kinds_signed_in() -> tuple[str, ...]:
    return tuple(kind for kind in KINDS if signed_in(kind))


__all__ = ["Account", "ServerInfo", "account", "set_account", "signed_in", "request", "get", "cached", "clear_cache",
           "server_info", "ping", "sign_in", "verify", "sign_out", "image_url", "CoverSession", "EMBY", "JELLYFIN"]
