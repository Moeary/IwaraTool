"""The audio player's queue: the track that plays is in view when it opens (no window)."""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.core.asmr.playback import Track
from app.ui.components import audio_queue

TRACKS = tuple(Track(f"asmr-1-{at}", f"{at:02d}.mp3", 60) for at in range(40))


class QueueTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tasks, self.refs, self.effect = [], [], None
        page = SimpleNamespace(theme_mode=ft.ThemeMode.DARK, platform_brightness=ft.Brightness.DARK,
                               run_task=lambda fn, *args: self.tasks.append(asyncio.ensure_future(fn(*args))))
        self.shell = SimpleNamespace(page=page, audio=SimpleNamespace(jump=AsyncMock()))
        self.enterContext(patch.object(audio_queue, "use_shell", return_value=self.shell))
        self.enterContext(patch.object(audio_queue, "SETTLE", 0))
        self.enterContext(patch.object(ft, "use_ref", side_effect=self.use_ref))
        self.enterContext(patch.object(ft, "use_effect", side_effect=self.use_effect))
        self.scroll = self.enterContext(patch.object(ft.Column, "scroll_to", AsyncMock()))

    def use_ref(self, value):
        self.turn += 1
        if len(self.refs) < self.turn:
            self.refs.append(SimpleNamespace(current=value))
        return self.refs[self.turn - 1]

    def use_effect(self, run, on):
        if on != self.effect:
            self.effect = on
            run()

    async def draw(self, index, serial=1):
        """Where the list moves to for this track: the row at the top and the time taken."""
        self.turn = 0
        self.scroll.reset_mock()
        self.rows = audio_queue.Queue.__wrapped__(serial, TRACKS, index, ()).controls
        await asyncio.gather(*self.tasks)
        if not self.scroll.await_args:
            return None
        asked = self.scroll.await_args.kwargs
        return [row.key for row in self.rows].index(asked["scroll_key"]), asked["duration"] > 0

    async def test_it_opens_at_the_track_that_plays_and_goes_on_with_the_queue(self):
        self.assertEqual(await self.draw(30), (28, False))
        self.assertIsNone(await self.draw(30))
        self.assertEqual(await self.draw(31), (29, True))
        self.assertEqual(await self.draw(0), (0, True))  # the queue began again
        self.assertEqual(await self.draw(20, serial=2), (18, False))  # another work's

    async def test_the_first_tracks_are_in_view_without_moving(self):
        self.assertIsNone(await self.draw(2))

    async def test_a_track_picked_in_the_list_does_not_move_it(self):
        await self.draw(30)
        self.rows[33].on_click(Mock())
        self.assertIsNone(await self.draw(33))
        self.shell.audio.jump.assert_awaited_once_with(33)
        self.assertEqual(await self.draw(34), (32, True))


if __name__ == "__main__":
    unittest.main()
