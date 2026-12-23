"""DLsite Play's API with the signed-in account.

One account for the whole program (the web server mode, where windows belong to other people, does not offer
the site). Its sign-in is one cookie of ``dlsite.com``, sent to ``play.dlsite.com`` and nowhere else. Everything
here only reads.
"""
from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import requests

from ...config import app_config
from ...i18n import tr
from .. import diagnostics, net_policy
from ..hanime1.network import connection_hint, page_proxies
from . import LABEL, PLAY, DlsiteError, SignInRequired, disabled_message, enabled, ended

COOKIE = "__DLsite_SID"
_SESSION_COOKIES = ("play_session", "XSRF-TOKEN")  # what the site hands back for the visit
_VALUE = re.compile(r"[A-Za-z0-9,_-]{16,256}")
_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": PLAY + "/"}

_local = threading.local()
_lock = threading.Lock()
_account: "Account | None" = None
_refused = False  # the last account was turned away by the site, not signed out here
_visit: dict[str, str] = {}
_caches: list[Callable[[], None]] = []  # what other modules keep for the account


@dataclass(frozen=True)
class Account:
    """A DLsite sign-in: the value of its session cookie, and nothing about its owner."""

    sid: str = field(repr=False)

    def secret_values(self) -> list[str]:
        return [self.sid]

    def for_storage(self) -> str:
        return json.dumps({"sid": self.sid})

    @classmethod
    def from_storage(cls, value: str) -> "Account":
        try:
            data = json.loads(value)
        except (TypeError, ValueError):
            data = None
        sid = data.get("sid") if isinstance(data, dict) else None
        if not isinstance(sid, str) or not _VALUE.fullmatch(sid):
            raise SignInRequired()
        return cls(sid)


# The account ------------------------------------------------------------------

def session_value(text: str) -> str:
    """The sign-in in pasted text: the cookie's bare value, ``__DLsite_SID=…`` or a whole Cookie header.

    Every other cookie in the text is dropped: never kept, never sent."""
    raw = str(text or "").strip()
    raw = raw[7:].strip() if raw[:7].lower() == "cookie:" else raw
    if "=" in raw:
        pairs = (part.strip().partition("=") for part in raw.split(";"))
        raw = next((value for name, _sep, value in pairs if name == COOKIE), "")
    if not _VALUE.fullmatch(raw):
        raise DlsiteError(tr(f"No DLsite sign-in found in the text. Copy the value of {COOKIE}.",
                             f"没有找到 DLsite 的登录信息，请复制 {COOKIE} 的值。",
                             f"DLsite のログイン情報が見つかりません。{COOKIE} の値をコピーしてください。"))
    return raw


def account() -> Account | None:
    return _account


def set_account(value: Account | None, *, refused: bool = False) -> None:
    """Sign in (or out, with ``None``); what was read for the last account goes."""
    global _account, _refused
    with _lock:
        changed, _account, _refused = _account != value, value, refused
    if changed:
        clear_cache()


def refused() -> bool:
    """Whether the account in use was signed out because the site no longer takes its session."""
    return _refused


def signed_in() -> bool:
    return _account is not None


def on_change(clear: Callable[[], None]) -> Callable[[], None]:
    """``clear`` runs when another account (or none) takes over, on whichever thread did it; the result
    takes it off the list again."""
    _caches.append(clear)
    return lambda: _caches.remove(clear) if clear in _caches else None


def clear_cache() -> None:
    with _lock:
        _visit.clear()
    for clear in tuple(_caches):
        clear()


def verify(sid: str) -> Account:
    """The account behind a session value (``SignInRequired`` when the site knows none)."""
    if not enabled():
        raise DlsiteError(disabled_message())
    data = _send("GET", "/api/authorize", sid=sid)
    if not isinstance(data, dict) or not data.get("customer_id"):  # a guest gets an empty list
        raise ended()
    found = Account(sid)
    diagnostics.protect(found)
    return found


# Transport --------------------------------------------------------------------

def session(kind: str = "pages") -> requests.Session:
    """This thread's connection: ``pages`` share the request policy (spacing, retries), ``files`` do not."""
    found = getattr(_local, kind, None)
    if found is None:
        found = requests.Session()
        found.trust_env = False  # never read credentials from .netrc
        found.headers.update(_HEADERS)
        if kind == "pages":
            found.headers.update({"Accept": "application/json", "Origin": PLAY})
            net_policy.install(found, min_interval=lambda: max(0.2, app_config.request_min_interval_ms / 1000),
                               max_retries=lambda: min(2, app_config.request_max_retries))
        setattr(_local, kind, found)
    return found


def failure(exc: Exception | None = None, status: int = 0) -> DlsiteError:
    if status == 404:
        return DlsiteError(tr("DLsite Play does not offer this to your account.", "DLsite Play 未向此账号提供该内容。",
                              "DLsite Play はこのアカウントにこの内容を提供していません。"))
    if status:
        return DlsiteError(f"{LABEL} HTTP {status}")
    detail = f" ({type(exc).__name__})" if exc else ""  # its message could carry a signed address
    return DlsiteError(tr("Cannot reach DLsite Play", "无法连接 DLsite Play", "DLsite Play に接続できません")
                       + detail + ". " + connection_hint())


def unexpected() -> DlsiteError:
    return DlsiteError(tr("Unexpected response from DLsite Play", "DLsite Play 响应异常", "DLsite Play の応答が不正です"))


def check(response) -> None:
    """Raise for an answer that is not the one asked for."""
    status = response.status_code
    if response.headers.get("cf-mitigated") == "challenge":
        raise DlsiteError(tr("DLsite asks for a check in a browser. Open DLsite Play in your browser, then try again.",
                             "DLsite 要求在浏览器中完成验证。请先用浏览器打开 DLsite Play，再重试。",
                             "DLsite がブラウザーでの確認を求めています。ブラウザーで DLsite Play を開いてから再試行してください。"))
    if status in (301, 302, 303, 307, 308):
        raise DlsiteError(tr("DLsite Play is not offered on this connection (its region or a notice page).",
                             "当前网络无法使用 DLsite Play（地区限制或站点公告页）。",
                             "この接続では DLsite Play を利用できません（地域制限または案内ページ）。"))
    if status >= 400:
        raise failure(status=status)


def _send(method: str, path: str, *, sid: str, params: dict | None = None, body: Any = None) -> Any:
    """JSON from ``path``; the cookie goes to this one address, redirects are not followed."""
    http = session()
    with _lock:
        cookies = {**_visit, COOKIE: sid} if _account is not None and _account.sid == sid else {COOKIE: sid}
    try:
        response = http.request(method, PLAY + path, params=params, json=body, cookies=cookies, timeout=(8, 30),
                                allow_redirects=False, proxies=page_proxies(PLAY))
    except net_policy.RequestCancelled:
        raise
    except Exception as exc:
        raise failure(exc) from None
    finally:
        http.cookies.clear()
    if response.status_code == 401:
        with _lock:
            current = _account is not None and _account.sid == sid
        if current:
            set_account(None, refused=True)
        raise ended()
    check(response)
    with _lock:
        if _account is not None and _account.sid == sid:
            _visit.update({name: value for name in _SESSION_COOKIES if (value := response.cookies.get(name))})
    try:
        return response.json()
    except ValueError:
        raise unexpected() from None


def owner() -> Account:
    """The account a read is for. What it is handed is kept and given out while it is still the one in use."""
    if not enabled():
        raise DlsiteError(disabled_message())
    current = _account
    if current is None:
        raise SignInRequired()
    return current


def request(method: str, path: str, *, params: dict | None = None, body: Any = None) -> Any:
    return _send(method, path, sid=owner().sid, params=params, body=body)
