"""Download and playback hooks for media that does not come from Iwara.

Iwara is the default path through the download pipeline. Every other source
owns a prefixed media key (``hanime1-123``, ``asmr-…``) and answers here for
what differs: how a key is resolved, which file host is trusted, which headers
a request carries and where the file lands. A key no source owns is Iwara's,
so a check such as ``source_for(key)`` must come before any Iwara-only step.
"""
from __future__ import annotations

from typing import Any

from .source_error import SourceError
from .sources.asmr import AsmrSource
from .sources.base import MediaSource
from .sources.dlsite import DlsiteSource
from .sources.hanime import HanimeSource
from .sources.media_server import MediaServerSource

__all__ = ["SourceError", "MediaSource", "SOURCES", "expand_items", "source_for", "source_for_link", "source_for_media_url",
           "disabled_reason", "is_foreign"]

SOURCES: tuple[MediaSource, ...] = (HanimeSource(), AsmrSource(), DlsiteSource(), MediaServerSource("jellyfin"),
                                    MediaServerSource("emby"))


def source_for(key: object) -> MediaSource | None:
    """The source that owns a media key; None for Iwara (whose IDs carry no prefix)."""
    text = str(key or "")
    return next((source for source in SOURCES if source.owns(text)), None)


def source_for_link(url: str) -> MediaSource | None:
    return next((source for source in SOURCES if source.is_link(url)), None)


def source_for_media_url(url: str) -> MediaSource | None:
    """The source whose media host serves ``url`` (images handed over without a key)."""
    return next((source for source in SOURCES if source.trusted_media_url(url)), None)


def disabled_reason(keys) -> str:
    """The first refusal among the sources of ``keys`` (turned off, or for playing online only); ``""`` when
    every one may be fetched."""
    for key in keys:
        source = source_for(key)
        if source and (refusal := source.refusal()):
            return refusal
    return ""


def is_foreign(key: object) -> bool:
    return source_for(key) is not None


def expand_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Queued items with whole works replaced by their files (blocking; raises ``SourceError``)."""
    found: list[dict[str, Any]] = []
    for item in items:
        source = source_for(item.get("id"))
        expanded = source.expand(item) if source else None
        if expanded is None:
            found.append(item)
        else:
            found.extend(expanded)
    return found
