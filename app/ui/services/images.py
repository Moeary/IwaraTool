"""Covers and avatars through the core's image cache.

The Flet client could load remote URLs itself, but then the app's session,
proxy and cache would be bypassed.  ``ImageService`` runs the core's
``cache_search_image`` on a bounded pool (desktop 6–16 workers from Settings,
each with its own API client) and remembers results.  Only mounted controls
ask, and lists build on demand, so what is on screen loads first.  When the
core cannot fetch an image (and no proxy is configured), the control falls back
to the remote address.
"""
from __future__ import annotations

import asyncio
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import flet as ft

from ...config import app_config
from ...core.media_sources import is_foreign, source_for_media_url
from ...core.search.limits import configured_cover_concurrency
from ...logging_setup import get_logger
from ..platform.capabilities import HOST_BROWSER, current_host

logger = get_logger(__name__)

# Subscription works: list endpoints often return a stub without a cover URL;
# the core then looks the video up (and remembers the URL), as the Classic list does.
SUBSCRIPTION = "subscription"
RESOLVES_WITHOUT_URL = frozenset({SUBSCRIPTION})


class ImageService:
    def __init__(self, manager: Any, *, workers: int | None = None):
        self.manager = manager
        self._executor = ThreadPoolExecutor(max_workers=workers or configured_cover_concurrency(), thread_name_prefix="flet-image")
        self._local = threading.local()
        self._clients: list[Any] = []
        self._clients_lock = threading.Lock()
        self._paths: dict[tuple[str, str, str], str] = {}
        self._pending: dict[tuple[str, str, str], asyncio.Future] = {}
        self._last_paths: dict[tuple[str, str], str] = {}
        self._local_files: set[str] = set()
        self.closed = False

    def known(self, kind: str, key: str, url: str) -> str:
        # Some consumers (e.g. the mini player) have only an item key, not
        # an image URL. Preserve their ability to reuse a known image.
        if not url and kind not in RESOLVES_WITHOUT_URL:
            return self.shown(kind, key)
        return self._paths.get((kind, key, url), "")

    def shown(self, kind: str, key: str) -> str:
        """The item's picture that landed last, whatever address it came from."""
        return self._last_paths.get((kind, key), "")

    def known_local(self, path: str) -> bool:
        """Whether a local picture (a download's thumbnail) was already found."""
        return path in self._local_files

    async def check_local(self, path: str) -> bool:
        """Look for a local picture off the loop: a slow disk, busy with a library read, held
        every render that checked its covers' files on the loop.  Only a found file is
        remembered (a thumbnail may be written after its card first shows)."""
        if path in self._local_files:
            return True
        found = await asyncio.to_thread(os.path.isfile, path)
        if found:
            self._local_files.add(path)
        return found

    def _fetch(self, kind: str, key: str, url: str) -> str:
        client = getattr(self._local, "client", None)
        create = getattr(self.manager, "create_worker_api_client", None)
        if client is None and callable(create) and not is_foreign(key):
            client = create()
            self._local.client = client
            with self._clients_lock:
                self._clients.append(client)
        try:
            if kind == SUBSCRIPTION:
                return self.manager.cache_subscription_thumbnail(key, url, api_client=client) or ""
            return self.manager.cache_search_image(kind, key, url, api_client=client) or ""
        except Exception:
            logger.debug("Image %s/%s could not be cached", kind, key, exc_info=True)
            return ""

    async def get(self, kind: str, key: str, url: str) -> str:
        """Local path of the image (``""`` when it cannot be had)."""

        ident = (kind, key, url)
        if ident in self._paths:
            return self._paths[ident]
        if not url and kind not in RESOLVES_WITHOUT_URL:
            return self.known(kind, key, "")
        pending = self._pending.get(ident)
        if pending is None:
            if self.closed:  # the app quits while covers still load
                return ""
            loop = asyncio.get_running_loop()
            pending = loop.run_in_executor(self._executor, self._fetch, kind, key, url)
            self._pending[ident] = pending
        try:
            path = await asyncio.shield(pending)
        finally:
            self._pending.pop(ident, None)
        if path:
            self._paths[ident] = path
            self._last_paths[(kind, key)] = path
        return path

    def close(self) -> None:
        self.closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)
        close = getattr(self.manager, "close_worker_api_client", None)
        if callable(close):
            for client in self._clients:
                try:
                    close(client)
                except Exception:
                    pass


def _client_address(url: str) -> str:
    from ...browser import demo, relay

    return demo.image_url(url) if demo.active() else relay.image_url(url)


def use_cached_image(service: ImageService, kind: str, key: str, url: str, local: str = "", *,
                     fallback_url: str = "") -> str:
    """Hook: the image's local path once cached (``local`` first when that file exists).

    The WebAssembly page has no cache folder the client could read: the
    picture comes through the NAS's relay (``app/browser/relay.py``), or from
    the demo's artwork (``app/browser/demo.py``).
    """

    if current_host() == HOST_BROWSER:
        return _client_address(url)
    # A list's thumbnail and a detail page's cover are two addresses of one item.
    ident = (service, kind, key, url, local, fallback_url)
    exact = local if local and service.known_local(local) else service.known(kind, key, url)
    (found_for, found), set_found = ft.use_state((None, ""))
    latest = ft.use_ref(None)
    latest.current = ident

    def show(picture: str) -> None:
        if latest.current == ident:  # (a late answer for an earlier address changes nothing)
            set_found((ident, picture))

    async def load() -> None:
        if exact == local and local:
            return
        if local and await service.check_local(local):
            show(local)
            return
        if exact or not key or not url and kind not in RESOLVES_WITHOUT_URL:
            return
        picture = await service.get(kind, key, url)
        if not picture and fallback_url and fallback_url != url and not service.closed:
            picture = await service.get(kind, key, fallback_url)
        if (not picture and not service.shown(kind, key) and not service.closed
                and url.startswith(("http://", "https://")) and not app_config.api_proxy_enabled
                and not is_foreign(key) and not source_for_media_url(url)):
            # The core's session could not fetch it (a phone's network may block
            # that route): let the client try the address itself.  Not with a
            # configured proxy, which the client would bypass, and not in place of
            # a picture of the item that is there already.
            picture = url
        if picture:
            show(picture)

    ft.use_effect(load, [service, kind, key, url, local, fallback_url])
    # The picture asked for; else what the look for it came to; else, while it loads or when it
    # cannot be had, the item's picture from another address (the list's thumbnail).
    return exact or (found if found_for == ident else "") or service.shown(kind, key)


def client_fallback(url: str, fallback_url: str) -> str:
    """What the browser page shows when ``url`` fails there: it loads pictures itself, so the cache's
    own fallback in ``use_cached_image`` never comes to pass.  ``""`` everywhere else."""
    if current_host() != HOST_BROWSER or not fallback_url or fallback_url == url:
        return ""
    return _client_address(fallback_url)
