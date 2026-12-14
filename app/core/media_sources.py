"""Download and playback hooks for media that does not come from Iwara.

Iwara is the default path through the download pipeline. Every other source
owns a prefixed media key (``hanime1-123``, ``asmr-…``) and answers here for
what differs: how a key is resolved, which file host is trusted, which headers
a request carries and where the file lands. A key no source owns is Iwara's,
so a check such as ``source_for(key)`` must come before any Iwara-only step.
"""
from __future__ import annotations

from typing import Any, Callable

from . import hanime1
from .source_error import SourceError

__all__ = ["SourceError", "MediaSource", "SOURCES", "source_for", "source_for_link", "source_for_media_url",
           "disabled_reason", "is_foreign"]


class MediaSource:
    """A source's answers for the shared queue, history, player and file tools."""

    key = ""
    label = ""
    # Signed or short-lived links: never persisted, resolved again after a restart.
    transient_links = True
    # Iwara-style NFO next to each file; filename-template paths; quality upgrades.
    writes_nfo = True
    upgradeable = True
    # Rule filters (likes, tags, …) apply; sources whose files are parts of a work skip them.
    rule_filters = True

    def owns(self, key: object) -> bool:
        raise NotImplementedError

    def enabled(self) -> bool:
        raise NotImplementedError

    def disabled_message(self) -> str:
        raise NotImplementedError

    # Links ----------------------------------------------------------------
    def is_link(self, url: str) -> bool:
        return False

    def key_from_link(self, url: str) -> str:
        return ""

    def invalid_link(self) -> str:
        return ""

    def canonical_url(self, key: str) -> str:
        return ""

    def referer(self, key: str) -> str:
        return ""

    # Download -------------------------------------------------------------
    def download_quality(self) -> str:
        return "Source"

    def stream_quality(self) -> str:
        return "Source"

    def metadata(self, key: str) -> dict[str, Any]:
        """Stable, Iwara-shaped fields for rules, history, repair and NFO (raises ``SourceError``)."""
        raise NotImplementedError

    def task_info(self, task) -> dict[str, Any]:
        """Metadata for a queued task; may refresh ``task.url`` and ``task.thumbnail_url``."""
        return self.metadata(task.video_id)

    def resolve(self, task, preferred: str) -> tuple[str, str]:
        """``(file url, quality)`` for a task; may set ``task.file_id`` (raises ``SourceError``)."""
        raise NotImplementedError

    def check_available(self, key: str) -> None:
        """Raise ``SourceError`` when no file could be downloaded now (diagnosis)."""

    def output_path(self, task, meta: dict[str, Any], quality: str) -> str:
        """A path relative to the download folder, or ``""`` to follow the rule's filename template."""
        return ""

    def file_headers(self, key: str) -> dict[str, str]:
        return {}

    def open_file(self, task, headers: dict[str, str], proxies):
        raise NotImplementedError

    def open_cover(self, key: str, url: str, proxies):
        raise NotImplementedError

    def cover_url(self, task) -> str:
        """A trusted cover address for a finished task, or ``""``."""
        return ""

    def cover_session(self, key: str):
        """An object with ``get(url, timeout=…)`` for the shared image cache."""
        return None

    def trusted_media_url(self, url: str) -> str:
        """``url`` when it points at this source's own media host, else ``""``."""
        return ""

    # Playback -------------------------------------------------------------
    def stream(self, key: str, quality: str) -> tuple[str, str, str, tuple[str, ...]]:
        """``(url, quality, title, offered qualities)`` for the player (raises ``SourceError``)."""
        raise NotImplementedError

    def stream_fetch(self, key: str) -> Callable | None:
        """A ``fetch(url, headers=…, proxies=…)`` for the loopback proxy, or None for a plain GET."""
        return None


class HanimeSource(MediaSource):
    key = hanime1.SOURCE
    label = "Hanime1"

    def owns(self, key: object) -> bool:
        return bool(hanime1.native_id(str(key or "")))

    def enabled(self) -> bool:
        return hanime1.enabled()

    def disabled_message(self) -> str:
        return hanime1.disabled_message()

    def is_link(self, url: str) -> bool:
        return hanime1.is_site_url(url)

    def key_from_link(self, url: str) -> str:
        return hanime1.key_from_url(url)

    def invalid_link(self) -> str:
        return hanime1.invalid_link()

    def canonical_url(self, key: str) -> str:
        return hanime1.watch_url(key)

    def referer(self, key: str) -> str:
        return hanime1.watch_url(key)

    def download_quality(self) -> str:
        return hanime1.preferred_quality()

    def stream_quality(self) -> str:
        return hanime1.preferred_quality(streaming=True)

    def metadata(self, key: str) -> dict[str, Any]:
        from .hanime1.client import detail

        return detail(key).metadata()

    def task_info(self, task) -> dict[str, Any]:
        from .hanime1.client import detail

        result = detail(task.video_id)
        task.url = result.video.source_url
        task.thumbnail_url = result.video.thumbnail_url
        return result.metadata()

    def resolve(self, task, preferred: str) -> tuple[str, str]:
        from hashlib import sha256
        from urllib.parse import urlsplit

        from .hanime1.client import download

        url, quality = download(task.video_id, preferred)
        # Do not attach a partial file to a different rendition after a URL refresh.
        task.file_id = task.video_id + "-" + sha256(urlsplit(url).path.encode()).hexdigest()[:16]
        return url, quality

    def check_available(self, key: str) -> None:
        from .hanime1.client import download

        download(key, hanime1.preferred_quality())

    def file_headers(self, key: str) -> dict[str, str]:
        from .hanime1.client import file_headers

        return file_headers(key)

    def open_file(self, task, headers: dict[str, str], proxies):
        from .hanime1.client import fetch_media

        return fetch_media(task.video_id, task.download_url, video=True, headers=headers, proxies=proxies)

    def open_cover(self, key: str, url: str, proxies):
        from .hanime1.client import fetch_media

        return fetch_media(key, url, video=False, proxies=proxies)

    def cover_url(self, task) -> str:
        url = hanime1.media_url(task.thumbnail_url)
        if not url and hanime1.enabled() and not task.file_id:
            # Repair and metadata-only tasks restore stable fields, never a signed address.
            from .hanime1.client import detail

            try:
                url = detail(task.video_id).video.thumbnail_url
            except hanime1.HanimeError:
                return ""
        return url

    def cover_session(self, key: str):
        from .hanime1.client import CoverSession

        return CoverSession(key)

    def trusted_media_url(self, url: str) -> str:
        return hanime1.media_url(url)

    def stream(self, key: str, quality: str) -> tuple[str, str, str, tuple[str, ...]]:
        from .hanime1.client import stream

        return stream(key, quality)

    def stream_fetch(self, key: str) -> Callable | None:
        from functools import partial

        from .hanime1.client import fetch_media

        return partial(fetch_media, key, video=True)


SOURCES: tuple[MediaSource, ...] = (HanimeSource(),)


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
    """The first disabled source's message among ``keys``; ``""`` when every one may be fetched."""
    for key in keys:
        source = source_for(key)
        if source and not source.enabled():
            return source.disabled_message()
    return ""


def is_foreign(key: object) -> bool:
    return source_for(key) is not None
