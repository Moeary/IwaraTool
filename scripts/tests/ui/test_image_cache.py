"""Image caching across changes of source, using only local synthetic images."""
from __future__ import annotations

import asyncio
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

import flet as ft
from flet.controls.context import _context_page
from flet.messaging.session import Session

from app.core.image_cache import SearchImageCache
from app.ui.services import images
from ui.test_media_artwork import Hooks

PREVIEW = "https://example.invalid/preview.png"
FULL = "https://example.invalid/full.png"


def png(width, height, rgb):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\0" + bytes(rgb) * width) * height))
            + chunk(b"IEND", b""))


class Manager:
    def __init__(self, folder):
        self.cache = SearchImageCache(folder)
        self.calls = []

    def cache_search_image(self, kind, key, url, *, api_client=None):
        self.calls.append((kind, key, url))
        target = Path(self.cache.path_for(kind, key, url))
        target.write_bytes(png(16, 16, (50, 100, 200)) if url == PREVIEW else png(128, 128, (200, 100, 50)))
        return str(target)


class ImageCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.manager = Manager(self.folder)
        self.service = images.ImageService(self.manager, workers=2)
        self.addCleanup(self.service.close)
        self.hooks = Hooks()
        self.enterContext(patch.object(images, "ft", self.hooks))

    def draw(self, url, local="", **kwargs):
        def render(service, kind, key, address, path):
            return images.use_cached_image(service, kind, key, address, path, **kwargs)
        return self.hooks.render(render, self.service, "video", "fixture", url, local)

    async def settle(self):
        for effect in list(self.hooks.effects):
            await effect()

    async def test_same_item_distinct_urls_have_distinct_paths_and_dimensions(self):
        a, b = await asyncio.gather(self.service.get("video", "fixture", PREVIEW),
                                    self.service.get("video", "fixture", FULL))
        self.assertNotEqual(a, b)
        self.assertEqual(struct.unpack(">II", Path(a).read_bytes()[16:24]), (16, 16))
        self.assertEqual(struct.unpack(">II", Path(b).read_bytes()[16:24]), (128, 128))
        self.assertEqual(await self.service.get("video", "fixture", PREVIEW), a)
        self.assertEqual(await self.service.get("video", "fixture", FULL), b)
        self.assertEqual(len(self.manager.calls), 2)
        self.assertIn(await self.service.get("video", "fixture", ""), (a, b))

    async def test_hook_replaces_preview_when_source_changes_and_reuses_cached_source(self):
        self.assertEqual(self.draw(PREVIEW), "")
        await self.settle()
        a = self.draw(PREVIEW)
        self.assertTrue(a)
        self.assertEqual(self.draw(FULL), "")  # no stale preview while new source loads
        await self.settle()
        b = self.draw(FULL)
        self.assertTrue(b)
        self.assertNotEqual(a, b)
        self.assertEqual(self.draw(PREVIEW), a)

    async def test_late_old_request_does_not_replace_new_image(self):
        base_get = self.service.get
        entered = asyncio.Event()
        release = asyncio.Event()

        async def slow_preview(kind, key, url):
            if url == PREVIEW:
                entered.set()
                await release.wait()
            return await base_get(kind, key, url)

        with patch.object(self.service, "get", side_effect=slow_preview):
            self.draw(PREVIEW)
            old = asyncio.create_task(self.settle())
            await entered.wait()
            self.draw(FULL)
            await self.settle()
            b = self.draw(FULL)
            release.set()
            await old
            self.assertEqual(self.draw(FULL), b)

    async def test_preferred_cover_falls_back_when_large_source_fails(self):
        base_get = self.service.get

        async def fail_full(kind, key, url):
            return "" if url == FULL else await base_get(kind, key, url)

        with patch.object(self.service, "get", side_effect=fail_full):
            self.assertEqual(self.draw(FULL, fallback_url=PREVIEW), "")
            await self.settle()
            path = self.draw(FULL, fallback_url=PREVIEW)
            self.assertTrue(path)
            self.assertEqual(struct.unpack(">II", Path(path).read_bytes()[16:24]), (16, 16))

    async def test_preferred_cover_does_not_fetch_preview_if_full_succeeds(self):
        self.draw(FULL, fallback_url=PREVIEW)
        await self.settle()
        path = self.draw(FULL, fallback_url=PREVIEW)
        self.assertTrue(path)
        self.assertEqual(struct.unpack(">II", Path(path).read_bytes()[16:24]), (128, 128))
        self.assertEqual(self.manager.calls, [("video", "fixture", FULL)])

    async def test_local_image_still_wins(self):
        local = Path(self.folder) / "local.png"
        local.write_bytes(png(64, 64, (10, 20, 30)))
        self.draw(PREVIEW, str(local))
        await self.settle()
        self.assertEqual(self.draw(PREVIEW, str(local)), str(local))
        self.assertFalse(self.manager.calls)


class WebRenderTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_render_switches_image_src(self):
        from ui.test_failures import Wire, controls

        folder = self.enterContext(tempfile.TemporaryDirectory())
        service = images.ImageService(Manager(folder), workers=2)
        self.addCleanup(service.close)
        wire = Wire()
        session = Session(wire)
        page = session.page
        wire.pack(session.get_page_patch())
        token = _context_page.set(page)
        self.addCleanup(lambda: _context_page.reset(token))
        uris = []

        @ft.component
        def Root():
            url, update = ft.use_state(PREVIEW)
            uris.append(update)
            src = images.use_cached_image(service, "video", "fixture", url)
            return ft.Image(src=src)

        def sources():
            return [item.src for item in controls(page.views[0].controls) if isinstance(item, ft.Image)]

        async def wait_for(expected):
            for _ in range(100):
                await asyncio.sleep(.01)
                if sources() == [expected]:
                    return
            self.fail(f"Expected {expected!r}, got {sources()!r}")

        page.render(Root)
        a = service.manager.cache.path_for("video", "fixture", PREVIEW)
        b = service.manager.cache.path_for("video", "fixture", FULL)
        await wait_for(a)
        uris[-1](FULL)
        await wait_for(b)
        uris[-1](PREVIEW)
        await wait_for(a)
