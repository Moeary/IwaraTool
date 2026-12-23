"""Jellyfin and Emby media servers: stable keys, the configured server and its links.

Both servers speak the same API (Jellyfin forked Emby), so one module serves both; ``kind``
(``jellyfin`` or ``emby``) says which one, and where they differ the client asks it. Each kind
has one server address and one account, set in Settings. Every item a page shows carries a key
``<kind>-<item id>`` so it never mixes with Iwara's bare IDs or another source's keys. A tag or
a year has no item of its own on the server; their pages use ``<kind>-tag~<name>`` and
``<kind>-year~<number>`` (the name base64url-encoded, so a key is one route segment).
"""
from __future__ import annotations

import base64
import binascii
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit

from ...i18n import tr
from ..source_error import SourceError

JELLYFIN = "jellyfin"
EMBY = "emby"
KINDS = (JELLYFIN, EMBY)
LABELS = {JELLYFIN: "Jellyfin", EMBY: "Emby"}
_ID = r"[0-9A-Za-z]{1,64}"
_KEY = re.compile(rf"({JELLYFIN}|{EMBY})-({_ID})")
_SPECIAL = re.compile(rf"({JELLYFIN}|{EMBY})-(tag|year)~([A-Za-z0-9_-]{{1,400}})")
TAG = "tag"
YEAR = "year"


class MediaServerError(SourceError):
    """A short, displayable media server failure."""


class SignInRequired(MediaServerError):
    """The server needs an account (none is signed in, or its token was revoked)."""

    def __init__(self, message: str = ""):
        super().__init__(message or tr("Sign in to the media server first.", "请先登录媒体服务器。",
                                       "先にメディアサーバーにログインしてください。"))


# Servers ------------------------------------------------------------------------

def label(kind: str) -> str:
    return LABELS.get(kind, kind)


def server_address(value: object) -> str:
    """A server's base address (``http(s)://host[:port][/path]``) or ``""``.

    A link to one of its pages (``…/web/index.html#/home``) gives the server itself."""
    text = str(value or "").strip()
    if any(ch in text for ch in "\r\n\t\\ ") or not text.startswith(("http://", "https://")):
        return ""
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return ""
    if not parts.hostname or "@" in parts.netloc:
        return ""
    path = parts.path.rstrip("/")
    index = path.find("/web")
    if index >= 0 and (index + 4 == len(path) or path[index + 4] == "/"):
        path = path[:index]
    host = parts.hostname if ":" not in parts.hostname else f"[{parts.hostname}]"
    return f"{parts.scheme}://{host}{f':{port}' if port else ''}{path.rstrip('/')}"


def server(kind: str) -> str:
    """The configured address of ``kind``'s server, ``""`` when none is set."""
    from ...config import app_config

    if kind not in KINDS:
        return ""
    return server_address(getattr(app_config, f"{kind}_server", ""))


def available() -> bool:
    """Not in the offline demo, the static WebAssembly page or the web server mode.

    The account is shared by the whole program, so a browser tab on someone else's
    server (the web interface) must not browse with it."""
    return (sys.platform != "emscripten" and "--demo" not in sys.argv
            and os.environ.get("IWARATOOL_HOST", "") != "server")


def enabled(kind: str) -> bool:
    from ...config import app_config

    return kind in KINDS and available() and bool(getattr(app_config, f"{kind}_enabled", False))


def disabled_message(kind: str) -> str:
    name = label(kind)
    return tr(f"Turn on {name} in Settings → Manage sites first.", f"请先在「设置 → 管理站点」中启用 {name}。",
              f"設定の「サイトの管理」で {name} を有効にしてください。")


# Keys -----------------------------------------------------------------------

def key(kind: str, item_id: object) -> str:
    text = str(item_id or "").strip()
    return f"{kind}-{text}" if kind in KINDS and re.fullmatch(_ID, text) else ""


def _encode(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _decode(text: str) -> str:
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return ""


def tag_key(kind: str, name: str) -> str:
    text = " ".join(str(name or "").split())[:200]
    return f"{kind}-{TAG}~{_encode(text)}" if kind in KINDS and text else ""


def year_key(kind: str, year: object) -> str:
    text = str(year or "").strip()
    return f"{kind}-{YEAR}~{text}" if kind in KINDS and re.fullmatch(r"[12][0-9]{3}", text) else ""


def parse_key(value: object) -> tuple[str, str]:
    """``(kind, item id)`` of an item key; ``("", "")`` for anything else (a tag or year key too)."""
    match = _KEY.fullmatch(str(value or ""))
    return (match[1], match[2]) if match else ("", "")


def parse_special(value: object) -> tuple[str, str, str]:
    """``(kind, "tag" | "year", value)`` of a tag or year key; empty strings for anything else."""
    match = _SPECIAL.fullmatch(str(value or ""))
    if not match:
        return "", "", ""
    kind, what, raw = match[1], match[2], match[3]
    value = _decode(raw) if what == TAG else raw
    if what == YEAR and not re.fullmatch(r"[12][0-9]{3}", raw):
        value = ""
    return (kind, what, value) if value else ("", "", "")


def kind_of(value: object) -> str:
    """The server kind any key of this module belongs to, ``""`` for other keys."""
    text = str(value or "")
    return parse_key(text)[0] or parse_special(text)[0]


def native_id(value: object) -> str:
    return parse_key(value)[1]


def owns(kind: str, value: object) -> bool:
    return kind_of(value) == kind


# Links ----------------------------------------------------------------------

def _origin(url: str) -> tuple[str, str, int]:
    try:
        parts = urlsplit(url)
        return parts.scheme, (parts.hostname or "").lower(), parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return "", "", 0


def on_server(kind: str, url: object, base: str | None = None) -> bool:
    """``url`` is on ``kind``'s configured server (or on ``base``): its scheme, host and port."""
    address = server(kind) if base is None else base
    text = str(url or "")
    if not address or any(ch in text for ch in "\r\n\\ "):
        return False
    try:
        if "@" in urlsplit(text).netloc:
            return False
    except ValueError:
        return False
    origin = _origin(text)
    return bool(origin[1]) and origin == _origin(address)


def is_site_url(kind: str, url: object) -> bool:
    text = str(url or "").strip()
    if "://" not in text:
        return False
    return on_server(kind, text)


def key_from_url(kind: str, url: object) -> str:
    """A link to an item's page in the server's web client → the item's key.

    Jellyfin: ``…/web/#/details?id=<id>``; Emby: ``…/web/index.html#!/item?id=<id>``."""
    text = str(url or "").strip()
    if not is_site_url(kind, text):
        return ""
    fragment = urlsplit(text).fragment
    query = fragment.split("?", 1)[1] if "?" in fragment else urlsplit(text).query
    ident = (parse_qs(query).get("id") or [""])[0]
    return key(kind, ident)


def watch_url(value: object, server_id: str = "") -> str:
    """The item's page in the server's own web client."""
    kind, ident = parse_key(value)
    base = server(kind)
    if not kind or not base:
        return ""
    suffix = f"&serverId={server_id}" if re.fullmatch(_ID, server_id or "") else ""
    if kind == JELLYFIN:
        return f"{base}/web/#/details?id={ident}{suffix}"
    return f"{base}/web/index.html#!/item?id={ident}{suffix}"


def media_url(kind: str, value: object) -> str:
    """An address on ``kind``'s server (as the API gives them), ``""`` for any other."""
    text = str(value or "").strip()
    return text if on_server(kind, text) else ""
