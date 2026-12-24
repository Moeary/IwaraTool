"""Device progress stays local even on a NAS. Web clients have independent session memory."""
from __future__ import annotations

import asyncio
import importlib.util
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app.config import app_config
from app.core.playback import positions


@unittest.skipUnless(importlib.util.find_spec("flet"), "Flet required")
class ProgressTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.ui.stores.playback_progress import PlaybackProgress

        root = self.enterContext(tempfile.TemporaryDirectory())
        self.file = Path(root) / positions.FILE_NAME
        self.enterContext(patch.object(positions, "_path", return_value=str(self.file)))
        self.enterContext(patch.object(positions, "_cache", None))
        self.addCleanup(setattr, app_config, "playback_resume_enabled", app_config.playback_resume_enabled)
        app_config.playback_resume_enabled = True
        self.make = PlaybackProgress

    @unittest.skipUnless(importlib.util.find_spec("flet_video"), "Video controls required")
    def test_mobile_mini_keeps_a_scrubber_and_one_primary_action(self):
        from app.ui.components.player_controls import player_controls

        small = player_controls(True, 176, "blue", [], Mock(), mini=True)
        self.assertTrue(small.display_seek_bar)
        self.assertEqual(len(small.primary_button_bar), 1)
        self.assertFalse(small.top_button_bar or small.bottom_button_bar or small.button_bar_height)
        full = player_controls(True, 288, "blue", [], Mock())
        self.assertGreater(len(full.primary_button_bar), 1)
        self.assertTrue(full.bottom_button_bar)

    def test_expanding_a_mini_player_returns_to_its_own_host(self):
        from app.ui.stores.app_state import AppState
        from app.ui.window import WindowActions

        owner = WindowActions()
        owner.search, owner.open, owner.set_site, owner.details = Mock(), Mock(), Mock(), Mock()
        owner.handoff_positions, owner.handoff_quality = {}, {}
        with patch.object(type(app_config), "hanime1_enabled", True):
            for clip, target in (("item", "tv"), ("hanime1-52", "hanime1")):
                owner.state = AppState(site="ai")
                owner.handoff_positions[clip] = 42000
                owner.start_mini(clip, "Title", "tv")
                owner.expand_mini()
                owner.set_site.assert_called_with(target)
                owner.open.assert_called_with(f"/detail/video/{clip}")
                self.assertTrue(owner.details.model("video", clip).state.playing)
                self.assertEqual(owner.handoff_positions[clip], 42000)
                self.assertFalse(owner.state.mini)

    async def test_files_that_go_by_other_keys_now_go_on_where_they_stopped(self):
        window, browser = self.make(persistent=True), self.make(persistent=False)
        for progress in (window, browser):
            await progress.prepare()
            progress.remember("asmr-7-900000000001", 20_000, 61_000)
        positions.rename({"asmr-7-900000000001": "asmr-7-1"})
        before = window.state.revision
        window.read_again()
        self.assertEqual((window.get("asmr-7-1").position_ms, window.get("asmr-7-900000000001")), (20_000, None))
        self.assertGreater(window.state.revision, before)
        browser.read_again()  # not the server's
        self.assertIsNone(browser.get("asmr-7-1"))

    def test_late_mini_handoff_cannot_reenable_a_hidden_site(self):
        from app.ui.stores.app_state import AppState
        from app.ui.window import WindowActions

        owner = WindowActions()
        owner.state, owner.search = AppState(), Mock()
        owner.set_site, owner.open = Mock(), Mock()
        key = "hanime1-1"
        owner.search.source_allowed.return_value = False
        owner.handoff_positions, owner.handoff_quality = {key: 35000}, {key: "720"}
        owner.start_mini(key, "Title", "tv")
        self.assertFalse(owner.state.mini or owner.handoff_positions or owner.handoff_quality)
        owner.state.mini = {"video_id": key, "title": "Title", "site": "tv"}
        owner.expand_mini()
        self.assertFalse(owner.state.mini)
        owner.set_site.assert_not_called()
        owner.open.assert_not_called()

    async def test_native_restart_toggle_end_and_clear(self):
        state = self.make(persistent=True)
        await state.prepare()
        state.remember("42", 60000, 120000)
        state.remember("hanime1-42", 30000, 120000)
        positions._cache = None
        restored = self.make(persistent=True)
        self.assertEqual(await restored.resume_position("42"), 60000)
        self.assertEqual(restored.get("hanime1-42").fraction, 0.25)
        before = self.file.read_bytes()
        restored.set_enabled(False)
        self.assertIsNone(restored.get("42"))
        self.assertEqual(await restored.resume_position("42"), 0)
        restored.remember("42", 71000, 120000)
        self.assertEqual(self.file.read_bytes(), before)
        off = self.make(persistent=True)
        await off.prepare()
        self.assertEqual(off.count, 0)
        await off.prepare(include_hidden=True)
        self.assertEqual(off.count, 2)
        off.set_enabled(True)
        off.remember("42", 110000, 120000)
        self.assertEqual(off.count, 1)
        self.assertIsNone(off.get("42"))
        with patch.object(positions, "_write", return_value=False):
            self.assertFalse(off.clear())
        self.assertTrue(off.get("hanime1-42"))
        self.assertTrue(off.clear())
        self.assertEqual(off.count, 0)
        positions._cache = None
        self.assertEqual(positions.snapshot(), {})

    async def test_sessions_never_read_or_write_a_shared_file_or_preference(self):
        positions.remember("42", 61000, 120000)
        before = self.file.read_bytes()
        first, second = self.make(persistent=False), self.make(persistent=False)
        with patch.object(positions, "snapshot", side_effect=AssertionError("server read")), \
                patch.object(positions, "_write", side_effect=AssertionError("server write")):
            self.assertEqual(await first.resume_position("42"), 0)
            first.remember("42", 26000, 120000)
            self.assertEqual(await second.resume_position("42"), 0)
            first.set_enabled(False)
            self.assertTrue(second.enabled)
            self.assertTrue(app_config.playback_resume_enabled)
            self.assertTrue(second.clear())
            first.set_enabled(True)
            self.assertEqual(await first.resume_position("42"), 26000)
            self.assertTrue(first.clear())
        self.assertEqual(self.file.read_bytes(), before)

    async def test_late_read_cannot_undo_a_clear(self):
        local = self.make(persistent=True)
        started, release = threading.Event(), threading.Event()

        def old_data():
            started.set()
            release.wait(3)
            return {"late": positions.Progress(34000, 60000)}

        with patch.object(positions, "snapshot", side_effect=old_data):
            task = asyncio.create_task(local.prepare())
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            try:
                self.assertTrue(local.clear())
            finally:
                release.set()
                await task
        self.assertIsNone(local.get("late"))

    async def test_expiry_and_invalid_file_values_are_not_drawn(self):
        positions._cache = {
            "new": {"position_ms": 300, "duration_ms": 40000},
            "end": {"position_ms": 28000, "duration_ms": 40000},
            "missing": {"position_ms": 34000},
            "invalid": {"position_ms": "bad", "duration_ms": 50000},
            "huge": {"position_ms": 34000, "duration_ms": float("inf")},
            "ok": {"position_ms": 15000, "duration_ms": 40000},
        }
        local = self.make(persistent=True)
        await local.prepare()
        self.assertEqual(local.count, 1)
        self.assertEqual(local.get("ok").fraction, 0.375)
        browser = self.make(persistent=False)
        with patch.object(positions, "KEEP", 2):
            for key in ("a", "b", "c"):
                browser.remember(key, 25000, 90000)
        self.assertIsNone(browser.get("a"))
        self.assertEqual(browser.count, 2)
