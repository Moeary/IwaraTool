"""One Hanime1 account per window. Never pass this session to the download manager."""
from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from urllib.parse import quote, unquote, urlsplit

import requests

from ...config import app_config
from ...i18n import tr
from .. import diagnostics
from ..html_dom import _parse_tree
from ..rating import RATING_GENERAL, UI_RATING_KEY, normalize_rating
from ..search.personal import CollectionPage
from . import ROOT, HanimeError, disabled_message, enabled, invalid_link, native_id, watch_url
from .network import connection_hint, page_proxies
from .social import (
    LIST_ID, Actions, SignInRequired, account_name, collection, identity, playlists,
    next_page, require_identity, save_options, watch_form,
)

COOKIE = "hanime1_session"
_MAX = 8 * 1024 * 1024


class _LostReply(Exception):
    """The server could already have applied a write. Only a read-back is safe."""


_VALUE = re.compile(r"[A-Za-z0-9_.%+/~-]{8,8192}={0,2}")
# Laravel's long-lived login cookie, if the site issues one. The session cookie alone lasts about two hours.
_REMEMBER = re.compile(r"remember_web_[0-9a-f]{16,64}")


def _login_cookie(name: str) -> bool:
    return name == COOKIE or bool(_REMEMBER.fullmatch(name))


def session_value(value: str) -> str:
    """A single hanime1_session value, with or without its name."""
    raw = str(value or "").strip().removeprefix(COOKIE + "=")
    if not _VALUE.fullmatch(raw):
        raise HanimeError(tr("Enter just the hanime1_session value.", "请只填写 hanime1_session 的值。",
                             "hanime1_session の値だけを入力してください。"))
    return raw


def credentials(value: str) -> dict[str, str]:
    """A bare session value, or ``name=value`` pairs such as a Cookie header.

    Only this site's login cookies are kept. Any other cookie in pasted text is
    dropped and never stored or sent.
    """
    text = str(value or "").strip()
    header = text[:7].lower() == "cookie:"
    if header:
        text = text[7:].strip()
    elif ";" not in text and not _REMEMBER.match(text):
        return {COOKIE: session_value(text)}
    found: dict[str, str] = {}
    for part in text.split(";"):
        name, sep, raw = part.strip().partition("=")
        if sep and _login_cookie(name) and _VALUE.fullmatch(raw):
            found[name] = raw
    if not found:
        raise HanimeError(tr("No Hanime1 login cookie found.", "未找到 Hanime1 的登录 Cookie。",
                             "Hanime1 のログイン Cookie が見つかりません。"))
    return found


def stored_form(cookies: dict[str, str]) -> str:
    """The format ``credentials`` reads back. A lone session stays a bare value, as before."""
    if set(cookies) == {COOKIE}:
        return cookies[COOKIE]
    ordered = sorted(cookies.items(), key=lambda item: (item[0] != COOKIE, item[0]))
    return "; ".join(f"{name}={raw}" for name, raw in ordered)


def _unconfirmed() -> HanimeError:
    return HanimeError(tr("Hanime1 did not confirm this change. Refresh to check before retrying.",
                          "原站未确认变更，请先刷新核对，再决定是否重试。",
                          "変更を確認できません。再試行する前に更新して確認してください。"))


def _unavailable() -> HanimeError:
    return HanimeError(tr("The site did not offer this action for this video.", "原站未为该视频提供此操作。",
                          "この動画ではこの操作を利用できません。"))


class Account:
    """Serialized requests keep rotating session cookies and single-use form state together."""

    def __init__(self, value: str, *, rating: Callable[[], str] | None = None):
        self._cookies = credentials(value)
        self._rating = rating or (lambda: app_config.get_ui_value(UI_RATING_KEY, "all"))
        self._http = requests.Session()
        self._http.trust_env = False
        self._lock = threading.RLock()
        self._closed = False
        self.user_id = ""
        self.name = ""
        self._playlists: tuple[tuple[str, str], ...] = ()
        diagnostics.protect(self)

    @property
    def active(self) -> bool:
        return bool(self.user_id and not self._closed)

    def close(self) -> None:
        # Do not wait on a slow request from the UI thread. Late replies are discarded.
        self._closed = True
        self._cookies = {}
        self._playlists = ()
        if self._lock.acquire(blocking=False):
            try:
                self._http.close()
            finally:
                self._lock.release()

    def secret_values(self) -> list[str]:
        """What a report must never show (``diagnostics.protect``)."""
        return [value for cookie in dict(self._cookies).values() for value in (cookie, unquote(cookie), quote(cookie, safe=""))]

    def for_storage(self) -> str:
        if not self.active:
            raise SignInRequired()
        return stored_form(self._cookies)

    def _request(self, path: str, *, params=None, data=None, csrf: str = "", referer: str = "") -> str:
        if self._closed:
            raise SignInRequired()
        if not enabled() or normalize_rating(self._rating()) == RATING_GENERAL:
            raise HanimeError(disabled_message())
        if not re.fullmatch(r"/(?:subscriptions|watch|playlist|user/[1-9]\d*/(?:edit|saves|playlists)|save|subscribe|createPlaylist)?", path):
            raise HanimeError(invalid_link())
        headers = {"Referer": referer or ROOT + "/", "Accept": "text/html,application/xhtml+xml",
                   "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.5 Safari/605.1.15"}
        if data is not None:
            if not csrf or not self.active or path not in ("/subscribe", "/save", "/createPlaylist"):
                raise _unavailable()
            headers.update({"Origin": ROOT, "X-CSRF-TOKEN": csrf, "X-Requested-With": "XMLHttpRequest",
                            "Accept": "application/json"})
        proxies = page_proxies(ROOT)
        try:
            # No redirects and no automatic POST retries, even for toggle-style actions.
            with self._http.request("GET" if data is None else "POST", ROOT + path, params=params, data=data,
                                    cookies=dict(self._cookies), headers=headers, proxies=proxies,
                                    allow_redirects=False, timeout=(8, 24), stream=True) as response:
                status = response.status_code
                if self._closed or status == 401 or (
                        300 <= status < 400 and urlsplit(response.headers.get("Location", "")).path.rstrip("/") == "/login"):
                    raise SignInRequired()
                if status == 419:
                    # A stale CSRF field is possible even with a valid login. Never replay a mutation.
                    if data is None:
                        raise SignInRequired()
                    raise _unconfirmed()
                if status == 403 or response.headers.get("cf-mitigated") == "challenge":
                    raise HanimeError(tr("Check access on Hanime1 in a browser.", "请在浏览器中检查 Hanime1 的访问验证。",
                                         "ブラウザーで Hanime1 の認証を確認してください。"))
                if status != 200 and not (data is not None and status in (201, 204)):
                    raise HanimeError(f"Hanime1 HTTP {status}")
                body = bytearray()
                for chunk in response.iter_content(65536):
                    body.extend(chunk)
                    if len(body) > _MAX:
                        raise HanimeError(tr("Response too large", "原站响应过大", "応答が大きすぎます"))
                if self._closed:
                    raise SignInRequired()
                for cookie in response.cookies:
                    if (_login_cookie(cookie.name) and cookie.domain.lstrip(".") == "hanime1.me"
                            and cookie.value and _VALUE.fullmatch(cookie.value)):
                        self._cookies[cookie.name] = cookie.value
                return body.decode("utf-8", "replace")
        except HanimeError:
            raise
        except Exception as exc:
            if data is not None:
                if isinstance(exc, requests.RequestException):
                    raise _LostReply() from None
                raise _unconfirmed() from None
            raise HanimeError(tr("Could not reach Hanime1.", "无法连接 Hanime1。", "Hanime1 に接続できません。")
                              + " " + connection_hint()) from None
        finally:
            self._http.cookies.clear()
            if self._closed:
                self._cookies = {}
                self._http.close()

    def _document(self, path: str, params=None):
        if not self.active:
            raise SignInRequired()
        doc = _parse_tree(self._request(path, params=params))
        require_identity(doc, self.user_id)
        return doc

    def _post(self, path: str, key: str, data: dict, csrf: str) -> dict:
        """Send once. An empty result carries no proof of success; every caller re-reads the form."""
        try:
            body = self._request(path, data=data, csrf=csrf, referer=watch_url(key))
            payload = json.loads(body)
        except (_LostReply, ValueError, RecursionError):
            return {}
        if not isinstance(payload, dict):
            return {}
        if payload.get("error") or payload.get("success") is False:
            raise _unconfirmed()
        return payload

    def _read_back(self, key: str) -> Actions:
        try:
            return self.actions(key)
        except SignInRequired:
            raise
        except HanimeError:
            raise _unconfirmed() from None

    def verify(self) -> None:
        with self._lock:
            user_id = require_identity(_parse_tree(self._request("/")), self.user_id)
            profile = _parse_tree(self._request(f"/user/{user_id}/edit"))
            name = account_name(profile)
            owner = identity(profile)
            if owner and owner != user_id:
                raise SignInRequired()
            if not name:
                require_identity(profile, user_id)
            self.user_id, self.name = user_id, name or f"#{user_id}"

    def _form(self, key: str):
        if not native_id(key):
            raise HanimeError(invalid_link())
        doc = self._document("/watch", {"v": native_id(key)})
        return watch_form(doc, key, self.user_id)

    def actions(self, key: str) -> Actions:
        with self._lock:
            return self._form(key).actions

    def follow(self, key: str, artist: str, wanted: bool) -> Actions:
        with self._lock:
            form = self._form(key)
            current = form.actions
            if not artist or artist != current.artist:
                raise _unavailable()
            if current.following == wanted:
                return current
            self._post("/subscribe", key, {
                "_token": form.subscribe_csrf, "subscribe-user-id": self.user_id,
                "subscribe-artist-id": artist, "subscribe-status": "1" if current.following else "",
            }, form.subscribe_csrf)
            updated = self._read_back(key)
            if updated.artist != artist or updated.following != wanted:
                raise _unconfirmed()
            return updated

    def save(self, key: str, target: str, wanted: bool) -> Actions:
        with self._lock:
            form = self._form(key)
            option = form.actions.option(target)
            if option is None:
                raise _unavailable()
            if option.selected == wanted:
                return form.actions
            self._post("/save", key, {"input_id": target, "user_id": "", "video_id": native_id(key),
                                      "is_checked": str(wanted).lower()}, form.csrf)
            updated = self._read_back(key)
            actual = updated.option(target)
            if actual is None or actual.selected != wanted:
                raise _unconfirmed()
            return updated

    def create_playlist(self, key: str, title: str) -> Actions:
        title = title.strip()
        if not title.isprintable() or not 1 <= len(title) <= 80:
            raise HanimeError(tr("Enter a name (1–80 characters).", "请输入 1–80 字的清单名称。",
                                 "リスト名は 1～80 文字で入力してください。"))
        with self._lock:
            form = self._form(key)
            if not form.actions.options:
                raise _unavailable()
            result = self._post("/createPlaylist", key, {
                "_token": form.csrf, "create-playlist-video-id": native_id(key), "playlist-title": title,
                "playlist-description": "",
            }, form.csrf)
            updated = self._read_back(key)
            new = save_options(_parse_tree(str(result.get("checkbox") or "")))
            if not new:
                # With no returned ID, never guess which list to modify. A single
                # newly appearing, already checked list can confirm the full action.
                matches = [item for item in updated.options if item.selected and item.key.isdecimal()
                           and item.title == title and not form.actions.option(item.key)]
                if len(matches) == 1:
                    return updated
                raise _unconfirmed()
            if len(new) != 1 or not new[0].key.isdecimal() or form.actions.option(new[0].key):
                raise _unconfirmed()
            saved = updated.option(new[0].key)
            if saved is None:
                raise _unconfirmed()
            return updated if saved.selected else self.save(key, saved.key, True)

    def _list_choices(self) -> tuple[tuple[str, str], ...]:
        found: dict[str, str] = {}
        page = 0
        while page < 10:
            doc = self._document(f"/user/{self.user_id}/playlists", {"page": page + 1} if page else {})
            before = len(found)
            found.update(playlists(doc))
            if len(found) == before or next_page(doc, page) is None:
                break
            page += 1
        return tuple(found.items())

    def feed(self, tab: str, selection: str = "", page: int = 0) -> CollectionPage:
        with self._lock:
            if not self.active:
                raise SignInRequired()
            params = {"page": page + 1} if page else {}
            if tab == "updates":
                if selection:
                    params["query"] = selection
                return collection(self._document("/subscriptions", params), page, subscriptions=True)
            if tab == "saves":
                return collection(self._document(f"/user/{self.user_id}/saves", params), page)
            if tab != "playlists" or (selection and not LIST_ID.fullmatch(selection)):
                raise HanimeError(invalid_link())
            # The numeric save checkbox and the (opaque) list URL are distinct IDs.
            # Keep the initial order stable when fetching page two without a selection.
            if not self._playlists or not page:
                self._playlists = self._list_choices()
            choices = self._playlists
            if not choices:
                return CollectionPage()
            target = selection if selection in dict(choices) else choices[0][0]
            result = collection(self._document("/playlist", {**params, "list": target}), page, playlist=True)
            result.playlists = choices
            return result
