"""Stable library identities shared by SQLite, the NAS importer and the UI.

Iwara's tv/ai sites have a shared post ID space. Their existing IDs stay unchanged.
Hanime1's numeric IDs live under the portable hanime1- prefix everywhere a single
key is needed (queue, files, playback progress and watched flags).
"""
from __future__ import annotations

import json
from typing import Any

from . import hanime1, site as sites
from .providers import BROWSE_SITES

SOURCE_SITES = tuple(BROWSE_SITES)


def site_label(site: str) -> str:
    return BROWSE_SITES[site].label if site in BROWSE_SITES else sites.site(site).label


def record_site(row: dict[str, Any]) -> str:
    """Also works with snapshots from older servers. Never depend on the open site."""
    if hanime1.native_id(row.get("video_id")):
        return hanime1.SOURCE
    site = str(row.get("source_site") or "").strip().lower()
    if site in SOURCE_SITES:
        return site
    if hanime1.key_from_url(str(row.get("source_url") or "")) or row.get("provider") == hanime1.SOURCE:
        return hanime1.SOURCE
    return sites.site_of_item(row, sites.SITE_TV)


def normalize_record(row: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize at write boundaries. Discard conflicting identities before checking for duplicates."""
    key = str(row.get("video_id") or "").strip()
    native = str(row.get("native_id") or "").strip()
    declared = str(row.get("source_site") or "").strip().lower()
    url = str(row.get("source_url") or "").strip()
    if not key or declared and declared not in SOURCE_SITES:
        return None
    h_id = hanime1.native_id(key)
    h_url = hanime1.key_from_url(url)
    if h_id or h_url or declared == hanime1.SOURCE or row.get("provider") == hanime1.SOURCE:
        # Accept exports that supply a numeric ID along with an unambiguous site.
        canonical = key if h_id else hanime1.PREFIX + key
        h_id = hanime1.native_id(canonical)
        if (not h_id or declared in sites.SITES or sites.site_of_url(url)
                or (native and native != h_id) or (h_url and h_url != canonical)
                or (hanime1.is_site_url(url) and not h_url)):
            return None
        return {**row, "video_id": canonical, "source_site": hanime1.SOURCE, "native_id": h_id,
                "source_url": hanime1.watch_url(canonical)}
    if hanime1.is_site_url(url) or (native and native != key):
        return None
    # Iwara post metadata identifies the site even for a legacy record without a link.
    raw = row.get("raw_json")
    if not declared and isinstance(raw, str) and '"siteId"' in raw:
        try:
            post = json.loads(raw)
        except (ValueError, RecursionError):
            post = None
        if isinstance(post, dict) and post.get("siteId") in ("iwara", "iwara_ai"):
            declared = sites.normalize(post["siteId"])
    site = declared or sites.site_of_item(row, sites.SITE_TV)
    if sites.site_of_url(url) and sites.site_of_url(url) != site:
        url = sites.video_url(key, site)
    return {**row, "video_id": key, "native_id": key, "source_site": site, "source_url": url}
