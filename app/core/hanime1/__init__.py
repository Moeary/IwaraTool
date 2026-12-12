"""Public Hanime1 links and stable media keys, independent of the active Iwara site.

Only a native Iwara ID ever stays bare. A namespaced key is safe in filenames
on Windows and travels unchanged through the existing queue, history, cover
cache and resume-position store. Signed media addresses are never identities.
"""
from __future__ import annotations

import re
import sys
from urllib.parse import parse_qs, urlsplit

from ...i18n import tr

SOURCE = "hanime1"
ROOT = "https://hanime1.me"
PREFIX = SOURCE + "-"
_NATIVE_ID = re.compile(r"[1-9][0-9]{0,17}")
_FILE_KEY = re.compile(rf"(?<![a-zA-Z0-9]){PREFIX}{_NATIVE_ID.pattern}(?![a-zA-Z0-9])", re.ASCII | re.I)
_MEDIA_DOMAINS = ("hembed.com", "hanime1.me")
SORTS = {
    "date": "最新上傳", "release": "最新上市", "daily": "本日排行", "weekly": "本週排行",
    "monthly": "本月排行", "views": "觀看次數", "ratio": "讚好比例", "duration": "時長最長",
    "watching": "他們在看",
}
GENRES = ("裏番", "泡麵番", "Motion Anime", "3DCG", "2.5D", "2D動畫", "AI生成", "MMD", "Cosplay", "新番預告")
QUALITY_CAPS = ("1080", "720", "480")
CHARTS = ("date", "release", "daily", "weekly", "monthly", "watching")


class HanimeError(RuntimeError):
    """A short, displayable failure without a signed URL or a response body."""


def available() -> bool:
    """No new external requests in the offline demo or static WebAssembly app."""
    return sys.platform != "emscripten" and "--demo" not in sys.argv


def enabled() -> bool:
    from ...config import app_config

    return available() and bool(app_config.hanime1_enabled)


def disabled_message() -> str:
    return tr("Enable Hanime1 in Settings → Browsing first.", "请先在设置的浏览选项中启用 Hanime1。",
              "設定の閲覧項目で Hanime1 を有効にしてください。")


def home_defaults() -> tuple[str, str]:
    from ...config import app_config

    chart = app_config.get_ui_value("hanime1_home_chart", "date")
    genre = app_config.get_ui_value("hanime1_home_genre", "")
    return (chart if chart in CHARTS else "date", genre if genre in GENRES else "")


def preferred_quality(*, streaming: bool = False) -> str:
    """The Iwara account's 540/360 limits do not apply to public Hanime1 files."""
    from ...config import app_config

    quality = str(app_config.hanime1_preview_quality if streaming else app_config.hanime1_download_quality)
    return quality if quality in QUALITY_CAPS else "Source"


def invalid_link() -> str:
    return tr("Enter a Hanime1 video link.", "请输入有效的 Hanime1 视频链接。",
              "Hanime1 の動画リンクを入力してください。")


def native_id(key: str) -> str:
    value = str(key or "")
    if value.startswith(PREFIX) and _NATIVE_ID.fullmatch(value[len(PREFIX):]):
        return value[len(PREFIX):]
    return ""


def watch_url(key: str) -> str:
    value = native_id(key)
    return f"{ROOT}/watch?v={value}" if value else ""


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
        return parsed.scheme in {"https", "http"} and parsed.netloc.lower() in {"hanime1.me", "www.hanime1.me"}
    except ValueError:
        return False


def key_from_url(url: str) -> str:
    """Accept watch/download links only. Always rebuild a canonical HTTPS URL."""
    if not is_site_url(url):
        return ""
    parsed = urlsplit(url.strip())
    if parsed.path.rstrip("/") not in ("/watch", "/download"):
        return ""
    ids = parse_qs(parsed.query, keep_blank_values=True).get("v", [])
    if len(ids) == 1 and _NATIVE_ID.fullmatch(ids[0]):
        return PREFIX + ids[0]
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
