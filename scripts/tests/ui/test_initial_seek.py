"""Resume prompts and seeks belong to one playback session and one source."""
from __future__ import annotations

import asyncio
import importlib.util
import unittest
from unittest.mock import AsyncMock, Mock, call, patch


@unittest.skipUnless(importlib.util.find_spec("flet"), "Flet required")
class InitialSeekTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.ui.components import initial_seek

        self.enterContext(patch.object(initial_seek.asyncio, "sleep", AsyncMock()))
        self.notice = self.enterContext(patch.object(initial_seek, "notice"))
        self.seek = initial_seek.InitialSeek()
        self.page = Mock(run_task=lambda fn: asyncio.create_task(fn()))
        self.video = AsyncMock()
        self.video.get_duration.return_value = 180000
        self.seek.schedule(75000, offer=True)

    async def test_ignore_zero_duration_then_resume_once_and_dismiss_only_own_notice(self):
        self.video.get_duration.side_effect = [0, 180000]
        self.video.get_current_position.side_effect = [0, 75100]
        await self.seek.loaded(self.page, self.video)
        self.assertTrue(self.seek.pending)
        self.video.seek.assert_not_called()
        await self.seek.loaded(self.page, self.video)
        await self.seek.loaded(self.page, self.video)
        self.video.seek.assert_awaited_once_with(75000)
        self.assertFalse(self.seek.pending)
        restart = self.notice.call_args.kwargs["on_action"]
        await restart()
        self.assertEqual(self.video.seek.await_args_list, [call(75000), call(0)])
        self.seek.cancel()
        self.assertFalse(self.notice.return_value.open)
        self.page.pop_dialog.assert_not_called()
        await restart()
        self.assertEqual(self.video.seek.await_count, 2)

    async def test_retry_buffering_but_never_report_an_ignored_seek(self):
        self.video.get_current_position.side_effect = [0, 500, 510, 1000, 1100, 1600]
        await self.seek.loaded(self.page, self.video)
        self.assertFalse(self.seek.pending)
        self.assertEqual(self.video.seek.await_count, 3)
        self.notice.assert_not_called()

    async def test_user_scrub_wins_and_quality_changes_do_not_offer_start_over(self):
        self.video.get_current_position.side_effect = [0, 95000, 0, 95100]
        await self.seek.loaded(self.page, self.video)
        self.seek.schedule(95000)
        await self.seek.loaded(self.page, self.video)
        self.assertEqual(self.video.seek.await_args_list, [call(75000), call(95000)])
        self.notice.assert_not_called()

    async def test_late_media_duration_cannot_consume_a_new_target(self):
        def replace():
            self.seek.schedule(34000)
            return 180000

        self.video.get_duration.side_effect = replace
        await self.seek.loaded(self.page, self.video)
        self.video.seek.assert_not_called()
        self.assertTrue(self.seek.pending)
        self.video.get_duration.side_effect = None
        self.video.get_current_position.side_effect = [0, 34000]
        await self.seek.loaded(self.page, self.video)
        self.video.seek.assert_awaited_once_with(34000)
