"""Hanime1: short-lived signed links, resolved again whenever they are needed."""
from __future__ import annotations

from typing import Any, Callable

from .. import hanime1
from .base import MediaSource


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
        from ..hanime1.client import detail

        return detail(key).metadata()

    def task_info(self, task) -> dict[str, Any]:
        from ..hanime1.client import detail

        result = detail(task.video_id)
        task.url = result.video.source_url
        task.thumbnail_url = result.video.thumbnail_url
        return result.metadata()

    def resolve(self, task, preferred: str) -> tuple[str, str]:
        from hashlib import sha256
        from urllib.parse import urlsplit

        from ..hanime1.client import download

        url, quality = download(task.video_id, preferred)
        # Do not attach a partial file to a different rendition after a URL refresh.
        task.file_id = task.video_id + "-" + sha256(urlsplit(url).path.encode()).hexdigest()[:16]
        return url, quality

    def check_available(self, key: str) -> None:
        from ..hanime1.client import download

        download(key, hanime1.preferred_quality())

    def file_headers(self, key: str) -> dict[str, str]:
        from ..hanime1.client import file_headers

        return file_headers(key)

    def open_file(self, task, headers: dict[str, str], proxies):
        from ..hanime1.client import fetch_media

        return fetch_media(task.video_id, task.download_url, video=True, headers=headers, proxies=proxies)

    def open_cover(self, key: str, url: str, proxies):
        from ..hanime1.client import fetch_media

        return fetch_media(key, url, video=False, proxies=proxies)

    def cover_url(self, task) -> str:
        url = hanime1.media_url(task.thumbnail_url)
        if not url and hanime1.enabled() and not task.file_id:
            # Repair and metadata-only tasks restore stable fields, never a signed address.
            from ..hanime1.client import detail

            try:
                url = detail(task.video_id).video.thumbnail_url
            except hanime1.HanimeError:
                return ""
        return url

    def cover_session(self, key: str):
        from ..hanime1.client import CoverSession

        return CoverSession(key)

    def trusted_media_url(self, url: str) -> str:
        return hanime1.media_url(url)

    def stream(self, key: str, quality: str) -> tuple[str, str, str, tuple[str, ...]]:
        from ..hanime1.client import stream

        return stream(key, quality)

    def stream_fetch(self, key: str) -> Callable | None:
        from functools import partial

        from ..hanime1.client import fetch_media

        return partial(fetch_media, key, video=True)
