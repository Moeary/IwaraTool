"""Public Hanime1 links and stable media keys, independent of the active Iwara site.

Only a native Iwara ID ever stays bare. A namespaced key is safe in filenames
on Windows and travels unchanged through the existing queue, history, cover
cache and resume-position store. Signed media addresses are never identities.

Some films come in several versions. Their page shows the main one; another has the name the site gives
it in its address added to the film's key: ``/watch?v=42&var=v1`` is ``hanime1-42-v1``. Each version is
a video of its own to the queue, the library and the player.
"""
from __future__ import annotations

import re
import sys
from urllib.parse import parse_qs, urlsplit

from ...i18n import tr
from ..source_error import SourceError

SOURCE = "hanime1"
ROOT = "https://hanime1.me"  # in every link that is kept or sent to a NAS, whichever address is in use
# The same site under each: its films, its accounts, and a session begun on one goes on on the other.  The first is the
# default: it lets Japanese addresses in, which hanime1.me turns away (issue #59).
ADDRESSES = ("hanimeone.me", "hanime1.me")
# hanime1.com is the site's too, but its name leads nowhere (no DNS records, December 2026): its links are read, no more.
# javchu.com, which other clients list beside these, is another catalogue with accounts of its own.
HOSTS = (*ADDRESSES, "hanime1.com")
PREFIX = SOURCE + "-"
MAIN = "main"  # what the site calls the version a film's page opens with
_NATIVE_ID = re.compile(r"[1-9][0-9]{0,17}")
_VERSION = re.compile(r"v[1-9][0-9]{0,2}")
_KEY = re.compile(rf"{PREFIX}({_NATIVE_ID.pattern})(?:-({_VERSION.pattern}))?")
_FILE_KEY = re.compile(rf"(?<![a-zA-Z0-9]){PREFIX}{_NATIVE_ID.pattern}(?:-{_VERSION.pattern})?(?![a-zA-Z0-9])",
                       re.ASCII | re.I)
_MEDIA_DOMAINS = ("hembed.com", *HOSTS)
SORTS = {
    "date": "最新上傳", "release": "最新上市", "daily": "本日排行", "weekly": "本週排行",
    "monthly": "本月排行", "views": "觀看次數", "ratio": "讚好比例", "duration": "時長最長",
    "watching": "他們在看",
}
GENRES = ("裏番", "泡麵番", "Motion Anime", "3DCG", "2.5D", "2D動畫", "AI生成", "MMD", "Cosplay", "新番預告")
QUALITY_CAPS = ("1080", "720", "480")
VERSIONS_SUPPORT = SOURCE + "_versions"  # what a NAS says of itself (server/api.py) when it knows such keys
SUBTITLES = ("zht", "zhs")  # the site's names of its two subtitle languages: traditional, simplified


class HanimeError(SourceError):
    """A short, displayable failure without a signed URL or a response body."""


def available() -> bool:
    """No new external requests in the offline demo or static WebAssembly app."""
    return sys.platform != "emscripten" and "--demo" not in sys.argv


def enabled() -> bool:
    from ...config import app_config

    return available() and bool(app_config.hanime1_enabled)


def address() -> str:
    """The host name in use, one of ``ADDRESSES``."""
    from ...config import app_config

    chosen = str(app_config.hanime1_address or "")
    return chosen if chosen in ADDRESSES else ADDRESSES[0]


def root() -> str:
    """Where pages are asked for."""
    return "https://" + address()


def visit_url(url: str) -> str:
    """A link as it opens at the address in use; any other site's as it is."""
    return root() + url.removeprefix(ROOT) if url.startswith(ROOT + "/") else url


def disabled_message() -> str:
    return tr("Turn on Hanime1 in Settings → Manage sites first.", "请先在「设置 → 管理站点」中启用 Hanime1。",
              "設定の「サイトの管理」で Hanime1 を有効にしてください。")


def preferred_quality(*, streaming: bool = False) -> str:
    """The Iwara account's 540/360 limits do not apply to public Hanime1 files."""
    from ...config import app_config

    quality = str(app_config.hanime1_preview_quality if streaming else app_config.hanime1_download_quality)
    return quality if quality in QUALITY_CAPS else "Source"


def subtitle_language() -> str:
    """The Chinese subtitles to ask for ("" leaves it to the site: traditional). Films that have both come
    as a file of their own for each."""
    from ...config import app_config
    from ...i18n import current_language

    chosen = str(app_config.hanime1_subtitles or "")
    if chosen in SUBTITLES:
        return chosen
    return "zhs" if current_language() == "zh" else ""


def invalid_link() -> str:
    return tr("Enter a Hanime1 video link.", "请输入有效的 Hanime1 视频链接。",
              "Hanime1 の動画リンクを入力してください。")


def native_id(key: str) -> str:
    """The film's number on the site, the same for all its versions."""
    match = _KEY.fullmatch(str(key or ""))
    return match[1] if match else ""


def version(key: str) -> str:
    """The version a key names (``v1``); "" for the main one, and for any other key."""
    match = _KEY.fullmatch(str(key or ""))
    return match[2] or "" if match else ""


def film_key(key: str) -> str:
    """The key of the film itself, which is its main version's."""
    value = native_id(key)
    return PREFIX + value if value else ""


def version_key(key: str, name: str) -> str:
    """The key of a film's version as the site calls it (``main``, ``v1``); "" for a name it does not use."""
    film = film_key(key)
    if name == MAIN:
        return film
    return f"{film}-{name}" if film and _VERSION.fullmatch(str(name or "")) else ""


def watch_url(key: str) -> str:
    value, name = native_id(key), version(key)
    return f"{ROOT}/watch?v={value}" + (f"&var={name}" if name else "") if value else ""


def filename_keys(stem: str) -> set[str]:
    return {key.lower() for key in _FILE_KEY.findall(stem)}


def filename_key(stem: str) -> str:
    """An explicit, portable key survives underscores in a filename template."""
    matches = filename_keys(stem)
    return matches.pop() if len(matches) == 1 else ""


def keyed_stem(stem: str, key: str, *, max_units: int = 230) -> str:
    """Retain a complete ID even if a template or a path limit would remove it."""
    if not native_id(key):
        return stem
    if (filename_key(stem) == key and len(stem.encode("utf-8")) <= 240
            and len(stem.encode("utf-16-le")) <= max_units * 2):
        return stem
    # A title supplied by the site can itself contain a different post's ID.
    stem = _FILE_KEY.sub("", stem).strip(" _.-")
    budget = max(0, max_units - len(key) - 1)
    prefix = stem.encode("utf-16-le")[:budget * 2].decode("utf-16-le", "ignore")
    prefix = prefix.encode("utf-8")[:239 - len(key)].decode("utf-8", "ignore").rstrip(" _.-")
    return f"{prefix}_{key}" if prefix else key


def is_site_url(url: str) -> bool:
    try:
        parsed = urlsplit(str(url or "").strip())
        return parsed.scheme in {"https", "http"} and parsed.netloc.lower().removeprefix("www.") in HOSTS
    except ValueError:
        return False


def key_from_url(url: str) -> str:
    """Accept watch/download links only. Always rebuild a canonical HTTPS URL."""
    if not is_site_url(url):
        return ""
    parsed = urlsplit(url.strip())
    if parsed.path.rstrip("/") not in ("/watch", "/download"):
        return ""
    query = parse_qs(parsed.query, keep_blank_values=True)
    ids = query.get("v", [])
    if len(ids) == 1 and _NATIVE_ID.fullmatch(ids[0]):
        film = PREFIX + ids[0]
        # The site shows the main version for a name it does not know.
        return version_key(film, query.get("var", [MAIN])[-1]) or film
    return ""


def media_url(value: str, *, video: bool = False) -> str:
    """Allow only HTTPS links on the site's own media hosts, never ad links."""
    url = str(value or "").strip()
    if url.startswith("//"):
        url = "https:" + url
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
    except ValueError:
        return ""
    if (parsed.scheme != "https" or host != parsed.netloc.lower()
            or not any(host == domain or host.endswith("." + domain) for domain in _MEDIA_DOMAINS)
            or any(ch in url for ch in "\r\n\\") or (video and not parsed.path.lower().endswith(".mp4"))):
        return ""
    return url


def pick_quality(sources: dict[str, str], wanted: str) -> tuple[str, str]:
    """Actual pixel height, preferring a lower rendition to exceeding the setting."""
    heights = sorted((int(h) for h in sources if h.isdecimal() and sources[h]), reverse=True)
    if not heights:
        raise HanimeError(tr("Hanime1 did not offer a public MP4 file.", "Hanime1 未提供可用的公开 MP4 文件。",
                             "Hanime1 に利用可能な公開 MP4 ファイルがありません。"))
    target = int(wanted) if str(wanted).isdecimal() else heights[0]
    height = str(next((h for h in heights if h <= target), heights[-1]))
    return sources[height], height
