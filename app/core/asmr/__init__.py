"""ASMR.one audio works: stable keys and public links.

ASMR.one is a hosted Kikoeru instance. A work (one DLsite product) is a
folder tree of audio tracks, scripts, subtitles and pictures, so it has two
kinds of key: ``asmr-<work id>`` for the work and ``asmr-<work id>-<file id>``
for one file in it (the file id is the second half of the API's track
``hash``). Only file keys enter the download queue; the work key is what the
detail page, bookmarks and covers use. Every key keeps the ``asmr-`` prefix
so it never mixes with Iwara's bare IDs.
"""
from __future__ import annotations

import re
import sys
from urllib.parse import urlsplit

from ...i18n import tr
from ..source_error import SourceError

SOURCE = "asmr"
PREFIX = SOURCE + "-"
SITE = "https://asmr.one"
MIRRORS = ("https://api.asmr-200.com", "https://api.asmr.one", "https://api.asmr-100.com", "https://api.asmr-300.com")
_ID = r"[1-9][0-9]{0,11}"
_WORK_KEY = re.compile(rf"{PREFIX}({_ID})")
_FILE_KEY = re.compile(rf"{PREFIX}({_ID})-({_ID})")
_RJ = re.compile(r"(?<![A-Za-z0-9])(?:RJ|rj|Rj|rJ)(\d{6}|\d{8})(?![0-9])")
_SITE_HOSTS = ("asmr.one", "asmr-100.com", "asmr-200.com", "asmr-300.com")
# Order of the site's sorts in menus. ``popular`` is the recommender's top 100, not a list sort.
SORTS = ("create_date", "release", "dl_count", "rate_average_2dp", "review_count", "random")
# What the audio player plays: a work's video files (an animated cover with the track) play as sound.
AUDIO_EXTENSIONS = ("mp3", "flac", "wav", "m4a", "opus", "aac", "ogg", "wma", "alac", "aiff", "aif", "ape",
                    "mka", "mp4", "webm")
SUBTITLE_EXTENSIONS = ("lrc", "vtt", "srt", "ass", "ssa")


class AsmrError(SourceError):
    """A short, displayable ASMR.one failure."""


def available() -> bool:
    """No new external requests in the offline demo or the static WebAssembly app."""
    return sys.platform != "emscripten" and "--demo" not in sys.argv


def enabled() -> bool:
    from ...config import app_config

    return available() and bool(app_config.asmr_enabled)


def disabled_message() -> str:
    return tr("Enable ASMR.one in Settings → Browsing first.", "请先在设置的浏览选项中启用 ASMR.one。",
              "設定の閲覧項目で ASMR.one を有効にしてください。")


def invalid_link() -> str:
    return tr("Enter an ASMR.one work link or RJ code.", "请输入有效的 ASMR.one 作品链接或 RJ 号。",
              "ASMR.one の作品リンクまたは RJ 番号を入力してください。")


# Keys -----------------------------------------------------------------------

def work_key(work_id: object) -> str:
    text = str(work_id or "").strip()
    return PREFIX + text if re.fullmatch(_ID, text) else ""


def file_key(work_id: object, file_id: object) -> str:
    work, file = str(work_id or "").strip(), str(file_id or "").strip()
    return f"{PREFIX}{work}-{file}" if re.fullmatch(_ID, work) and re.fullmatch(_ID, file) else ""


def parse_key(key: object) -> tuple[int, int]:
    """``(work id, file id)``; the file id is 0 for a work key and both are 0 for anything else."""
    text = str(key or "")
    match = _FILE_KEY.fullmatch(text)
    if match:
        return int(match[1]), int(match[2])
    match = _WORK_KEY.fullmatch(text)
    return (int(match[1]), 0) if match else (0, 0)


def native_id(key: object) -> str:
    """The work id of a work or file key, ``""`` for any other key."""
    work, _file = parse_key(key)
    return str(work) if work else ""


def native_key(key: object) -> str:
    """The key without its prefix (``123`` or ``123-456``): unique per work and per file."""
    work, file = parse_key(key)
    return (f"{work}-{file}" if file else str(work)) if work else ""


def cover_url(value: object) -> str:
    """A cover address on one of the site's own hosts, else ``""``."""
    url = https_url(value)
    return url if url and is_site_url(url) and "/api/cover/" in url else ""


def is_work_key(key: object) -> bool:
    return bool(_WORK_KEY.fullmatch(str(key or "")))


def is_file_key(key: object) -> bool:
    return bool(_FILE_KEY.fullmatch(str(key or "")))


def work_of(key: object) -> str:
    """The work key a file key belongs to (a work key returns itself)."""
    work, _file = parse_key(key)
    return work_key(work) if work else ""


def file_id_from_hash(value: object) -> str:
    """``"401391/1965843"`` → ``"1965843"`` (the API's track ``hash``)."""
    tail = str(value or "").rsplit("/", 1)[-1]
    return tail if re.fullmatch(_ID, tail) else ""


def rj_code(work_id: object) -> str:
    """DLsite product code: six digits below 1,000,000, eight from then on."""
    try:
        number = int(str(work_id))
    except ValueError:
        return ""
    if number <= 0:
        return ""
    return f"RJ{number:06d}" if number < 1_000_000 else f"RJ{number:08d}"


def work_id_from_code(text: object) -> int:
    """The work id named by an RJ code anywhere in ``text``; 0 when there is none."""
    match = _RJ.search(str(text or ""))
    return int(match[1]) if match else 0


# Links ----------------------------------------------------------------------

def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def is_site_url(url: object) -> bool:
    text = str(url or "").strip()
    if "://" not in text:
        text = "https://" + text
    host = _host(text)
    return any(host == domain or host.endswith("." + domain) for domain in _SITE_HOSTS)


def key_from_url(url: object) -> str:
    """``https://asmr.one/work/RJ01234567`` (any mirror) → its work key."""
    text = str(url or "").strip()
    if not is_site_url(text):
        return ""
    if "://" not in text:
        text = "https://" + text
    path = urlsplit(text).path
    match = re.fullmatch(r"/works?/(?:RJ)?(\d{1,12})/?", path, re.I)
    if not match:
        return ""
    return work_key(int(match[1]))


def watch_url(key: object) -> str:
    """The work's page on asmr.one (a file key opens its work)."""
    work, _file = parse_key(key)
    code = rj_code(work)
    return f"{SITE}/work/{code}" if code else ""


def dlsite_url(work_id: object) -> str:
    code = rj_code(work_id)
    return f"https://www.dlsite.com/maniax/work/=/product_id/{code}.html" if code else ""


def https_url(value: object) -> str:
    """An HTTPS address without control characters; ``""`` for anything else."""
    url = str(value or "").strip()
    if not url.startswith("https://") or any(ch in url for ch in "\r\n\\ "):
        return ""
    host = _host(url)
    return url if host and "@" not in urlsplit(url).netloc else ""


def extension(name: object) -> str:
    text = str(name or "")
    return text.rsplit(".", 1)[-1].lower() if "." in text else ""
