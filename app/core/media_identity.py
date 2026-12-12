"""Stable library identities shared by SQLite, the NAS importer and the UI.

Iwara's tv/ai sites have a shared post ID space. Their existing IDs stay unchanged.
Hanime1's numeric IDs live under the portable hanime1- prefix everywhere a single
key is needed (queue, files, playback progress and watched flags).
"""
from __future__ import annotations

import json
from typing import Any

from . import site as sites
from .providers import BROWSE_SITES

SOURCE_SITES = tuple(BROWSE_SITES)
_NAMESPACED = tuple(item for item in BROWSE_SITES.values() if item.media_keys is not None)
_IWARA_IDS = {item.site_id: item.key for item in sites.SITES.values()}


def site_label(site: str) -> str:
    return BROWSE_SITES[site].label if site in BROWSE_SITES else sites.site(site).label


def _legacy_site(row: dict[str, Any]) -> str:
    """Match the preview, sender and receiver even for records predating source_site."""
    raw = row.get("raw_json")
    if isinstance(raw, str) and '"siteId"' in raw:
        try:
            post = json.loads(raw)
        except (ValueError, RecursionError):
            post = None
        if isinstance(post, dict):
            key = _IWARA_IDS.get(str(post.get("siteId") or ""))
            if key:
                return key
    return sites.site_of_item(row, sites.SITE_TV)


def record_site(row: dict[str, Any]) -> str:
    """Also works with snapshots from older servers. Never depend on the open site."""
    key = str(row.get("video_id") or "")
    for item in _NAMESPACED:
        if item.media_keys.native_id(key):
            return item.key
    site = str(row.get("source_site") or "").strip().lower()
    if site in SOURCE_SITES:
        return site
    url = str(row.get("source_url") or "")
    for item in _NAMESPACED:
        if item.media_keys.key_from_url(url) or row.get("provider") == item.provider:
            return item.key
    return _legacy_site(row)


def normalize_record(row: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize at write boundaries. Discard conflicting identities before checking for duplicates."""
    key = str(row.get("video_id") or "").strip()
    native = str(row.get("native_id") or "").strip()
    declared = str(row.get("source_site") or "").strip().lower()
    url = str(row.get("source_url") or "").strip()
    if not key or declared and declared not in SOURCE_SITES:
        return None
    # Independent providers may export a bare native ID with a site or a watch
    # URL. Never accept a key that disagrees with either of those identifiers.
    owner = None
    for item in _NAMESPACED:
        keys = item.media_keys
        if (keys.native_id(key) or declared == item.key or row.get("provider") == item.provider
                or keys.is_site_url(url)):
            if owner is not None:
                return None
            owner = item
    if owner is not None:
        keys = owner.media_keys
        canonical = key if keys.native_id(key) else keys.prefix + key
        extracted = keys.native_id(canonical)
        if (not extracted or declared and declared != owner.key or sites.site_of_url(url)
                or (native and native != extracted)
                or (keys.is_site_url(url) and keys.key_from_url(url) != canonical)):
            return None
        return {**row, "video_id": canonical, "source_site": owner.key, "native_id": extracted,
                "source_url": keys.watch_url(canonical)}
    if (native and native != key) or declared and declared not in sites.SITES:
        return None
    site = declared or _legacy_site(row)
    if sites.site_of_url(url) and sites.site_of_url(url) != site:
        url = sites.video_url(key, site)
    return {**row, "video_id": key, "native_id": key, "source_site": site, "source_url": url}
