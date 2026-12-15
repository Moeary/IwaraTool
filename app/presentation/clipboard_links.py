"""Work links shared by the search field and the phone's clipboard prompt.

Flet 1.1.3 cannot receive Android share intents,
so the phone build looks at the clipboard instead: copy a link in the browser,
switch to IwaraTool, and it offers to open it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from ..core import hanime1, providers, site as sites
from ..core.hanime1.parsing import parse_search_link
from ..core.search.models import SearchFilters
from ..i18n import tr
from .downloads.submitted_urls import split_submitted_urls
from .preferences import current_rating

KINDS = {"video": "video", "videos": "video", "image": "image", "images": "image", "profile": "profile",
         "playlist": "playlist"}


@dataclass(frozen=True)
class BrowseLink:
    kind: str  # video / image / profile / playlist / search
    key: str
    url: str
    site: str
    filters: SearchFilters | None = None


def browse_link(text: str) -> BrowseLink | None:
    """Recognize one complete link. Rebuild the target without tracking or account parameters."""
    url = text.strip()
    if not url.lower().startswith(("https://", "http://")) or any(c.isspace() for c in url):
        return None
    for site in providers.MEDIA_SITES:
        keys = site.media_keys
        if keys.is_site_url(url) and site.enabled():
            key = keys.key_from_url(url)
            if key:
                return BrowseLink("video", key, keys.watch_url(key), site.key)
            if site.provider == hanime1.SOURCE and (filters := parse_search_link(url)):
                return BrowseLink("search", "", "", site.key, filters)
            return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    host = parsed.netloc.lower()
    site = next((key for key, item in sites.SITES.items() if host in (item.host, item.label)), "")
    parts = parsed.path.strip("/").split("/")
    if not site or len(parts) < 2 or parts[0].lower() not in KINDS:
        return None
    kind, key = KINDS[parts[0].lower()], unquote(parts[1])
    if not key or key in (".", "..") or not key.isprintable() or any(c in key for c in "/\\?#%"):
        return None
    if kind == "playlist":
        if len(parts) != 2 or not re.fullmatch(r"[A-Za-z0-9_-]+", key):
            return None
    elif kind != "profile" and not sites.is_post_id(key):
        return None
    return BrowseLink(kind, key, sites.web_url(kind, key, site), site)


def search_target(text: str, site: str, source: str, scope: str) -> BrowseLink | None:
    """Once inside a playlist, its canonical URL is the query, not a link to open again."""
    link = browse_link(text)
    if (link and link.kind == "playlist" and link.site == site and link.url == text
            and source == providers.IWARA and scope == "playlists"):
        return None
    return link


def copied_link(text: str, *, rating: str = "") -> BrowseLink | None:
    """The first supported work or profile link in ``text``."""
    for url in split_submitted_urls(text):
        link = browse_link(url)
        if not link or link.kind in {"search", "playlist"}:
            continue
        if providers.BROWSE_SITES[link.site].fixed_rating and (rating or current_rating()) == "general":
            continue
        return link
    return None


def offer_title(link: BrowseLink) -> str:
    owner = providers.media_site(link.key)
    if owner:
        name = owner.label
        return tr(f"Copied {name} link", f"已复制 {name} 链接", f"{name} リンクをコピー済み")
    if link.kind == "profile":
        return tr("Copied author link", "已复制作者链接", "作者リンクをコピー済み")
    return tr("Copied Iwara link", "已复制 Iwara 链接", "Iwara リンクをコピー済み")


def open_label() -> str:
    return tr("Open", "打开", "開く")
