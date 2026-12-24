"""The page's sleep timer, and the audio queue growing quiet before it ends (no window)."""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.ui.components import player, sleep_timer
from app.ui.components.audio_controls import choose_sleep, sleep_choices
from app.ui.components.sleep_timer import SLEEP_END_OF_VIDEO, set_sleep_timer, sleep_at_end, sleep_choice
from app.ui.stores import audio_volume
from app.ui.stores.audio import AudioSession


class SleepTimerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tasks: list[asyncio.Task] = []
        self.page = SimpleNamespace(run_task=lambda fn, *args: self.tasks.append(asyncio.create_task(fn(*args))))
        self.video = SimpleNamespace(pause=AsyncMock())
        self.ref = type("Ref", (), {"current": self.video})()
        player._register_player(self.page, self.ref)
        self.addCleanup(player.forget_page, self.page)
        self.notice = self.enterContext(patch.object(sleep_timer, "notice"))
        self.sleep = self.enterContext(patch.object(sleep_timer.asyncio, "sleep", AsyncMock()))

    async def test_minutes_pause_every_player_once_and_a_new_choice_replaces_the_old(self):
        set_sleep_timer(self.page, 30)
        set_sleep_timer(self.page, 15)  # the 30-minute timer is dropped
        self.assertEqual(sleep_choice(self.page), 15)
        await asyncio.gather(*self.tasks)
        self.video.pause.assert_awaited_once()
        self.notice.assert_called_once()
        self.assertEqual(sleep_choice(self.page), 0)
        self.assertEqual(sum(call.args[0] for call in self.sleep.await_args_list), 45 * 60 - sleep_timer.FADE_SECONDS)

    async def test_end_of_video_is_spent_by_the_next_ending_only(self):
        set_sleep_timer(self.page, SLEEP_END_OF_VIDEO)
        self.assertFalse(self.tasks)
        self.assertEqual((sleep_at_end(self.page), sleep_at_end(self.page), sleep_choice(self.page)), (True, False, 0))

    async def test_a_timer_stays_in_its_own_browser_tab(self):
        """Server mode: one tab's timer neither shows in another nor pauses its videos."""
        other = SimpleNamespace(run_task=self.page.run_task)
        other_video = SimpleNamespace(pause=AsyncMock())
        player._register_player(other, type("Ref", (), {"current": other_video})())
        self.addCleanup(player.forget_page, other)
        set_sleep_timer(self.page, 15)
        set_sleep_timer(other, SLEEP_END_OF_VIDEO)
        await asyncio.gather(*self.tasks)
        self.video.pause.assert_awaited_once()
        other_video.pause.assert_not_awaited()
        self.assertEqual(sleep_choice(other), SLEEP_END_OF_VIDEO)

    async def test_a_closed_tab_leaves_nothing_behind_and_its_timer_never_fires(self):
        sleep_timer.on_sleep(self.page, AsyncMock(), AsyncMock())
        set_sleep_timer(self.page, 15)
        player.forget_page(self.page)
        await asyncio.gather(*self.tasks)
        self.video.pause.assert_not_awaited()
        self.notice.assert_not_called()
        for table in (sleep_timer._SLEEP, sleep_timer._HOOKS, player._PLAYERS):
            self.assertNotIn(id(self.page), table)

    async def test_an_audio_queue_grows_quiet_then_stops_and_is_as_loud_as_before(self):
        session = AudioSession(SimpleNamespace(page=self.page), None)
        heard = []
        self.video.pause = AsyncMock(side_effect=lambda: heard.append(session.state.fade))
        session.ref.current = self.video
        self.sleep.side_effect = lambda _seconds: heard.append(session.state.fade)
        choose_sleep(SimpleNamespace(page=self.page, audio=session), 45)
        await asyncio.gather(*self.tasks)
        self.assertEqual(heard, sorted(heard, reverse=True))
        self.assertEqual((heard[0], heard[-1]), (1, 0))  # silent before it stops
        self.assertEqual(session.state.fade, 1)

    async def test_a_timer_changed_while_the_sound_fades_brings_it_back(self):
        session = AudioSession(SimpleNamespace(page=self.page), None)
        session.ref.current = self.video

        async def awake(_seconds):
            if session.state.fade < 0.5:
                set_sleep_timer(self.page, 0)

        self.sleep.side_effect = awake
        set_sleep_timer(self.page, 15)
        await asyncio.gather(*self.tasks)
        self.video.pause.assert_not_awaited()
        self.assertEqual(session.state.fade, 1)

    async def test_what_the_player_reports_while_the_sound_fades_is_not_the_volume_chosen(self):
        self.enterContext(patch.dict(player._VOLUME, clear=True))
        session = AudioSession(SimpleNamespace(page=self.page), None)
        with patch.object(player, "_keep_volume"):
            session.set_volume(80)
        session._volume_set = float("-inf")
        session.state.fade = 0.25
        session.volume_reported(20)
        self.assertEqual(session.state.volume, 80)
        session.sound_back()
        session.volume_reported(22)  # still on its way down
        self.assertEqual(session.state.volume, 80)
        with patch.object(audio_volume.time, "monotonic", return_value=session._volume_set + 5):
            session.volume_reported(60)
        self.assertEqual(session.state.volume, 60)

    async def test_what_an_audio_queue_offers(self):
        self.assertEqual([minutes for minutes, _label in sleep_choices()], [15, 30, 45, 60, 90, SLEEP_END_OF_VIDEO])
        shell = SimpleNamespace(page=self.page, audio=SimpleNamespace(state=SimpleNamespace(revision=0)))
        choose_sleep(shell, 90)
        self.assertEqual(sleep_choice(self.page), 90)
        choose_sleep(shell, 90)  # again: off
        self.assertEqual(sleep_choice(self.page), 0)


if __name__ == "__main__":
    unittest.main()
