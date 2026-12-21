"""The built-in player's app-wide sleep timer and volume hand-over (no window)."""
from __future__ import annotations

import asyncio
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

HAS_FLET = importlib.util.find_spec("flet") is not None


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class SleepTimerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.ui.components import player

        self.player = player
        self.tasks: list[asyncio.Task] = []
        self.page = SimpleNamespace(run_task=lambda fn, *args: self.tasks.append(asyncio.create_task(fn(*args))))
        self.video = SimpleNamespace(pause=AsyncMock())
        self.ref = type("Ref", (), {"current": self.video})()
        player._register_player(self.page, self.ref)
        self.addCleanup(player._PLAYERS.pop, id(self.page), None)
        self.addCleanup(player._SLEEP.pop, id(self.page), None)
        self.notice = self.enterContext(patch.object(player, "notice"))

    async def test_minutes_pause_every_player_once_and_a_new_choice_replaces_the_old(self):
        with patch.object(self.player.asyncio, "sleep", AsyncMock()):
            self.player.set_sleep_timer(self.page, 30)
            self.player.set_sleep_timer(self.page, 15)  # the 30-minute timer is dropped
            self.assertEqual(self.player.sleep_choice(self.page), 15)
            await asyncio.gather(*self.tasks)
        self.video.pause.assert_awaited_once()
        self.notice.assert_called_once()
        self.assertEqual(self.player.sleep_choice(self.page), 0)

    async def test_end_of_video_is_spent_by_the_next_ending_only(self):
        self.player.set_sleep_timer(self.page, self.player.SLEEP_END_OF_VIDEO)
        self.assertFalse(self.tasks)
        self.assertTrue(self.player._sleep_at_end(self.page))
        self.assertFalse(self.player._sleep_at_end(self.page))
        self.assertEqual(self.player.sleep_choice(self.page), 0)

    async def test_a_timer_stays_in_its_own_browser_tab(self):
        """Server mode: one tab's timer neither shows in another nor pauses its videos."""
        other = SimpleNamespace(run_task=self.page.run_task)
        other_video = SimpleNamespace(pause=AsyncMock())
        self.player._register_player(other, type("Ref", (), {"current": other_video})())
        self.addCleanup(self.player._PLAYERS.pop, id(other), None)
        self.addCleanup(self.player._SLEEP.pop, id(other), None)
        with patch.object(self.player.asyncio, "sleep", AsyncMock()):
            self.player.set_sleep_timer(self.page, 15)
            self.player.set_sleep_timer(other, self.player.SLEEP_END_OF_VIDEO)
            self.assertEqual(self.player.sleep_choice(other), self.player.SLEEP_END_OF_VIDEO)
            await asyncio.gather(*self.tasks)
        self.video.pause.assert_awaited_once()
        other_video.pause.assert_not_awaited()
        self.assertEqual(self.player.sleep_choice(other), self.player.SLEEP_END_OF_VIDEO)

    async def test_a_closed_tab_leaves_nothing_behind_and_its_timer_never_fires(self):
        with patch.object(self.player.asyncio, "sleep", AsyncMock()):
            self.player.set_sleep_timer(self.page, 15)
            self.player.forget_page(self.page)
            await asyncio.gather(*self.tasks)
        self.video.pause.assert_not_awaited()
        self.notice.assert_not_called()
        self.assertNotIn(id(self.page), self.player._SLEEP)
        self.assertNotIn(id(self.page), self.player._PLAYERS)



@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class VolumeTests(unittest.TestCase):
    def setUp(self):
        from app.ui.components import player

        self.player, self.page = player, SimpleNamespace()
        self.config = SimpleNamespace(playback_volume=100)
        self.enterContext(patch.object(player, "app_config", self.config))
        self.enterContext(patch.dict(player._VOLUME, clear=True))

    def test_the_mini_player_starts_at_the_volume_set_on_the_video_page(self):
        """Turned down to 50% on the page, the corner player came back at 100%."""
        self.assertEqual(self.player._start_volume(self.page), 100)
        self.player._volume_changed(self.page, 50.0)
        self.player._volume_changed(self.page, "oops")
        self.assertEqual(self.player._start_volume(self.page), 50)
        self.player._keep_volume(self.page)  # the page's player closes before the mini player opens
        self.assertEqual(self.config.playback_volume, 50)

    def test_a_mute_is_handed_on_but_not_remembered_for_later_sessions(self):
        self.player._volume_changed(self.page, 0)
        self.player._keep_volume(self.page)
        self.assertEqual((self.player._start_volume(self.page), self.config.playback_volume), (0, 100))
        self.player._volume_changed(self.page, 250)
        self.assertEqual(self.player._start_volume(self.page), 100)

    def test_each_page_has_its_own_volume(self):
        """In server mode one browser's mute reached every other listener."""
        other = SimpleNamespace()
        self.assertEqual(self.player._start_volume(other), 100)
        self.player._volume_changed(self.page, 20)
        self.player._keep_volume(self.page)
        self.assertEqual((self.player._start_volume(self.page), self.player._start_volume(other)), (20, 100))
        self.player._volume_changed(other, 100.0)  # its player's first report: nothing was changed there
        self.player._keep_volume(other)
        self.assertEqual(self.config.playback_volume, 20)


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class VolumeEventTests(unittest.TestCase):
    def test_flet_resolves_the_volume_event_payload(self):
        """A postponed annotation left a string Flet cannot resolve: the event crashed the session."""
        from flet.controls.control_event import Event, get_event_field_type

        from app.ui.components.player_controls import PlayerVideo

        kind = get_event_field_type(PlayerVideo(playlist=[]), "on_volume_change")
        self.assertIs(getattr(kind, "__origin__", kind), Event)


if __name__ == "__main__":
    unittest.main()
