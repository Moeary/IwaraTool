"""A portable list UI for native profiles and session-only browsers."""
from __future__ import annotations

import asyncio
import threading
import unittest
from unittest.mock import Mock, patch

from app.core import hanime1
from app.core.search.models import SearchVideo
from scripts.tests.ui.hanime_fixtures import HAS_FLET, shell, video


def clip(key="v1", rating="general"):
    return SearchVideo(key, f"Title {key}", author_name="Artist", rating=rating,
                       source_url=f"https://www.iwara.tv/video/{key}")


@unittest.skipUnless(HAS_FLET, "Flet required")
class DeviceSavesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(hanime1, "enabled", return_value=True))
        self.owner = shell()
        self.owner.state.provider = "iwara"
        self.owner.state.logged_in = False
        self.owner.open = Mock()
        self.tasks = []

        def run_task(fn, *args):
            task = asyncio.create_task(fn(*args))
            self.tasks.append(task)
            return task

        self.owner.page.run_task = run_task
        self.addCleanup(self.owner.bookmarks.close)
        self.notice = self.enterContext(patch("app.ui.components.bookmarks.notice"))
        self.local = self.owner.bookmarks.current

    async def test_guest_gets_saves_and_signed_in_users_also_get_likes(self):
        from app.ui.components.bookmarks import detail_buttons
        from app.ui.pages.subscriptions.overview import personal_actions

        await self.local.prepare()
        save, follow = detail_buttons(self.owner, clip(), "", True)
        self.assertIsNone(follow)
        await save.on_click(None)
        self.notice.call_args.kwargs["on_action"]()
        self.owner.open.assert_called_once_with("/subscriptions/bookmarks")
        [saved] = personal_actions(self.owner)
        saved.on_click(None)
        self.owner.open.assert_called_with("/subscriptions/bookmarks")
        self.owner.state.logged_in = True
        saved, likes = personal_actions(self.owner)
        likes.on_click(None)
        self.owner.open.assert_called_with("/subscriptions/likes")
        self.assertIn("v1", self.owner.bookmarks.current.state.index.videos)

    async def test_rating_change_drops_previous_cards_selection_and_filter(self):
        for key, rating in [("safe", "general"), ("adult", "ecchi"), ("unknown", "")]:
            self.assertTrue(await self.local.change(clip(key, rating), True))
        await self.local.visit_saved()
        grid = self.local.saved
        self.assertEqual(len(grid.cards), 3)
        grid.filter("adult")
        await self.tasks[-1]
        grid.toggle(grid.cards[0])
        self.assertTrue(grid.state.selected)
        self.owner.state.rating = "general"
        await self.local.visit_saved()
        self.assertEqual([c.history_id for c in grid.cards], ["safe"])
        self.assertFalse(grid.state.selected or grid.state.query)
        self.owner.state.rating = "ecchi"
        await self.local.visit_saved()
        self.assertEqual([c.history_id for c in grid.cards], ["adult"])

    async def test_searches_past_page_one_and_ignores_late_query_results(self):
        for n in range(64):
            self.local.records.save(clip(f"item{n}"), True)
        await self.local.prepare()
        await self.local.visit_saved()
        grid = self.local.saved
        self.assertNotIn("item0", grid.videos)
        grid.filter("item")
        grid.filter("item0")
        await asyncio.gather(*self.tasks)
        self.assertEqual(list(grid.videos), ["item0"])
        original = self.local.records.saved
        started, finish = threading.Event(), threading.Event()

        def late(*args, **kwargs):
            if kwargs["query"] == "item7":
                started.set()
                finish.wait(3)
            return original(*args, **kwargs)

        with patch.object(self.local.records, "saved", side_effect=late):
            grid.filter("item7")
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            try:
                grid.filter("")
                await self.tasks[-1]
            finally:
                finish.set()
                await asyncio.gather(*self.tasks)
        self.assertEqual(len(grid.cards), 60)
        await grid.load(True)
        self.assertEqual(len(grid.cards), 64)
        grid.filter("item7")
        self.owner.state.rating = "ecchi"
        await self.local.visit_saved()
        await self.tasks[-1]
        self.assertFalse(grid.state.query or grid.cards or grid.state.loading)

    async def test_menu_and_undo_cannot_act_on_a_different_host(self):
        from app.core.download.locations import FileLocation
        from app.presentation.media import video_actions as va
        from app.presentation.media.cards import video_card
        from app.ui.components.video_actions import VideoMenu

        row = clip()
        card = video_card(row)
        self.enterContext(patch.object(va, "record_location", return_value=FileLocation()))
        menu = VideoMenu(self.owner, scope="home", item_for=lambda _: row)
        save, = [a for a in await menu.actions(card) if a.id == va.BOOKMARK]
        await menu.run(card, save)
        remove, = [a for a in await menu.actions(card) if a.id == va.UNBOOKMARK]
        await menu.run(card, remove)
        undo = self.notice.call_args.kwargs["on_action"]
        self.owner.state.site = "ai"
        row = clip()
        row.source_url = "https://www.iwara.ai/video/v1"
        await menu.run(card, save)
        await undo()
        self.assertFalse(self.local.records.index().videos)
        self.assertFalse(self.owner.bookmarks.current.records.index().videos)
        save_ai, = [a for a in await menu.actions(card) if a.id == va.BOOKMARK]
        await menu.run(card, save_ai)
        self.assertIn("v1", self.owner.bookmarks.current.records.index().videos)
        self.assertFalse(self.local.records.index().videos)

    async def test_playlist_menu_offers_independent_device_saves(self):
        from app.ui.components.bookmarks import playlist_option

        self.owner.state.provider = "hanime1"
        local = self.owner.bookmarks.current
        await local.prepare()
        self.assertIsNone(playlist_option(local, clip()))
        option = playlist_option(local, video())
        self.assertFalse(option.checked)
        await option.on_click(None)
        self.assertTrue(playlist_option(local, video()).checked)
        self.assertFalse(self.local.records.index().videos)
