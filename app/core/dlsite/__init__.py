"""DLsite Play: the audio works an account has bought, to browse and listen to online.

Read only: the app lists the purchases, reads a work's files and plays the MP3 the site streams.
It downloads nothing, restores no scrambled pictures and changes nothing in the account (no lists,
hidden works or listening history are written).

A work is a DLsite product (``RJ`` / ``VJ`` / ``BJ`` and six or eight digits). Its key is
``dlsite-<product code>``, a file's ``dlsite-<product code>-<hash>`` (the site's own name for the
file), so neither mixes with ASMR.one's numbers for the same products.
"""
from __future__ import annotations

import os
import re
import sys
from urllib.parse import urlsplit

from ...i18n import tr
from ..source_error import SourceError

SOURCE = "dlsite"
PREFIX = SOURCE + "-"
LABEL = "DLsite Play"
PLAY = "https://play.dlsite.com"
MEDIA = "https://play.dl.dlsite.com"
STORE = "https://www.dlsite.com"
LOGIN = STORE + "/home/login/=/skip_register/1"
COVER_HOST = "img.dlsite.jp"
_CODE = r"(?:RJ|VJ|BJ)(?:[0-9]{8}|[0-9]{6})"
_FILE = r"[0-9a-f]{32}"
_WORK_KEY = re.compile(rf"{PREFIX}({_CODE})")
_FILE_KEY = re.compile(rf"{PREFIX}({_CODE})-({_FILE})")
_FLOORS = {"RJ": "maniax", "VJ": "pro", "BJ": "books"}


class DlsiteError(SourceError):
    """A short, displayable DLsite failure (never with a signed address in it)."""


class SignInRequired(DlsiteError):
    """No account is signed in, or its sign-in has ended."""

    def __init__(self, message: str = ""):
        super().__init__(message or tr("Sign in to DLsite Play first.", "请先登录 DLsite Play。",
                                       "先に DLsite Play にログインしてください。"))


def ended() -> SignInRequired:
    return SignInRequired(tr("The DLsite Play sign-in has ended; sign in again.", "DLsite Play 登录已失效，请重新登录。",
                             "DLsite Play のログインが切れました。再度ログインしてください。"))


def available() -> bool:
    """Not in the offline demo, the static WebAssembly page or the web server mode.

    The account is shared by the whole program, so a browser tab on someone else's server (the web
    interface) must not list or play another person's purchases."""
    return (sys.platform != "emscripten" and "--demo" not in sys.argv
            and os.environ.get("IWARATOOL_HOST", "") != "server")


def enabled() -> bool:
    from ...config import app_config

    return available() and bool(app_config.dlsite_enabled)


def disabled_message() -> str:
    return tr("Enable DLsite Play in Settings → Sites → DLsite Play first.",
              "请先在「设置 → 站点 → DLsite Play」中启用。", "設定の「サイト → DLsite Play」で有効にしてください。")


def invalid_link() -> str:
    return tr("Enter a link to a work on DLsite Play (play.dlsite.com/work/RJ…).",
              "请输入 DLsite Play 的作品链接（play.dlsite.com/work/RJ…）。",
              "DLsite Play の作品リンク（play.dlsite.com/work/RJ…）を入力してください。")


def online_only() -> str:
    return tr("DLsite Play works are for listening online. Download them on DLsite.",
              "DLsite Play 的作品只在线收听，需要文件时请到 DLsite 下载。",
              "DLsite Play の作品はオンライン再生のみです。ファイルは DLsite でダウンロードしてください。")


# Keys -----------------------------------------------------------------------

def product_code(value: object) -> str:
    """``rj01234567`` → ``RJ01234567``; ``""`` for anything that is not one whole code."""
    text = str(value or "").strip().upper()
    return text if re.fullmatch(_CODE, text) else ""


def work_key(code: object) -> str:
    text = product_code(code)
    return PREFIX + text if text else ""


def file_key(code: object, file_id: object) -> str:
    work, file = product_code(code), str(file_id or "")
    return f"{PREFIX}{work}-{file}" if work and re.fullmatch(_FILE, file) else ""


def parse_key(key: object) -> tuple[str, str]:
    """``(product code, file id)``; the file id is empty for a work key, both are for any other key."""
    text = str(key or "")
    match = _FILE_KEY.fullmatch(text)
    if match:
        return match[1], match[2]
    match = _WORK_KEY.fullmatch(text)
    return (match[1], "") if match else ("", "")


def native_key(key: object) -> str:
    """The key without its prefix: unique per work and per file."""
    work, file = parse_key(key)
    return f"{work}-{file}" if file else work


def is_work_key(key: object) -> bool:
    return bool(_WORK_KEY.fullmatch(str(key or "")))


def work_of(key: object) -> str:
    """The work key a file key belongs to (a work key returns itself)."""
    return work_key(parse_key(key)[0])


# Links ----------------------------------------------------------------------

def _host(url: str) -> str:
    try:
        parts = urlsplit(url)
        return "" if "@" in parts.netloc else (parts.hostname or "").lower()
    except ValueError:
        return ""


def is_site_url(url: object) -> bool:
    """A page of DLsite Play. The store's own pages stay with the sites that list its products."""
    text = str(url or "").strip()
    return _host(text if "://" in text else "https://" + text) == "play.dlsite.com"


def key_from_url(url: object) -> str:
    """``https://play.dlsite.com/work/RJ01234567`` (or ``…/tree/…``) → its work key."""
    text = str(url or "").strip()
    if not is_site_url(text):
        return ""
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    path = parts.fragment if parts.fragment.startswith("/") else parts.path
    match = re.match(rf"/work/({_CODE})(?:[/?]|$)", path, re.I)
    return work_key(match[1]) if match else ""


def watch_url(key: object) -> str:
    """The work's page on DLsite Play (a file key opens its work)."""
    work, _file = parse_key(key)
    return f"{PLAY}/work/{work}/tree" if work else ""


def store_url(code: object, floor: str = "") -> str:
    """The work's page in DLsite's store."""
    work = product_code(code)
    floor = floor if re.fullmatch(r"[a-z]{2,20}", floor or "") else _FLOORS.get(work[:2], "")
    return f"{STORE}/{floor}/work/=/product_id/{work}.html" if work else ""


def cover_url(value: object) -> str:
    """A picture on the site's own picture host, over HTTPS; ``""`` for anything else."""
    text = str(value or "").strip()
    if text.startswith("//"):
        text = "https:" + text
    if not text.startswith("https://") or any(ch in text for ch in "\r\n\\ "):
        return ""
    return text if _host(text) == COVER_HOST else ""


def media_url(value: object) -> str:
    """A file on the site's own media host, over HTTPS; ``""`` for anything else."""
    text = str(value or "").strip()
    return text if text.startswith(MEDIA + "/content/work/") and not any(ch in text for ch in "\r\n\\ ") else ""
