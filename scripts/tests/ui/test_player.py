"""The built-in player's app-wide sleep timer (no window)."""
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
        player._PLAYERS.add(self.ref)
        self.addCleanup(player._PLAYERS.discard, self.ref)
        self.addCleanup(player.set_sleep_timer, self.page, 0)
        self.notice = self.enterContext(patch.object(player, "notice"))

    async def test_minutes_pause_every_player_once_and_a_new_choice_replaces_the_old(self):
        with patch.object(self.player.asyncio, "sleep", AsyncMock()):
            self.player.set_sleep_timer(self.page, 30)
            self.player.set_sleep_timer(self.page, 15)  # the 30-minute timer is dropped
            self.assertEqual(self.player.sleep_choice(), 15)
            await asyncio.gather(*self.tasks)
        self.video.pause.assert_awaited_once()
        self.notice.assert_called_once()
        self.assertEqual(self.player.sleep_choice(), 0)

    async def test_end_of_video_is_spent_by_the_next_ending_only(self):
        self.player.set_sleep_timer(self.page, self.player.SLEEP_END_OF_VIDEO)
        self.assertFalse(self.tasks)
        self.assertTrue(self.player._sleep_at_end())
        self.assertFalse(self.player._sleep_at_end())
        self.assertEqual(self.player.sleep_choice(), 0)


if __name__ == "__main__":
    unittest.main()
