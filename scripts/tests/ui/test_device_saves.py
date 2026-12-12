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

    async def test_a_save_change_during_search_keeps_matching_videos_without_reopening_the_list(self):
        first, other = clip("match1"), clip("match2")
        await self.local.change_many((first, other, clip("unrelated")), True)
        await self.local.visit_saved()
        grid = self.local.saved
        grid.filter("match")
        self.assertTrue(grid.state.loading)
        await self.local.change(first, False)
        await asyncio.gather(*self.tasks)
        self.assertEqual(list(grid.videos), ["match2"])
        self.assertEqual(grid.state.query, "match")
        self.assertFalse(grid.state.loading or grid.stale)

    async def test_undo_during_a_database_read_ignores_the_old_snapshot(self):
        first, restored = clip("match1"), clip("match2")
        await self.local.change(first, True)
        await self.local.visit_saved()
        grid = self.local.saved
        original = self.local.records.saved
        captured, resume = threading.Event(), threading.Event()

        def delayed_read(*args, **kwargs):
            snapshot = original(*args, **kwargs)
            if not captured.is_set():
                captured.set()
                resume.wait(3)
            return snapshot

        with patch.object(self.local.records, "saved", side_effect=delayed_read):
            grid.filter("match")
            try:
                self.assertTrue(await asyncio.to_thread(captured.wait, 2))
                await self.local.change(restored, True)
            finally:
                resume.set()
                await asyncio.gather(*self.tasks)
        self.assertEqual(list(grid.videos), ["match2", "match1"])
        self.assertFalse(grid.state.loading or grid.stale)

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

    async def test_selection_saves_only_resolved_videos_on_the_same_host(self):
        from app.ui.components.selection_bar import edit_saves, selected_videos

        store = self.owner.hanime_feeds["saves"]
        one, two = clip("one"), clip("two")
        store.videos = {v.video_id: v for v in (one, two)}
        store._rebuild()
        store.select_all()
        selected = store.state.selected
        videos = selected_videos(self.local, store)
        self.assertEqual(videos, (one, two))
        self.owner.state.site = "ai"
        self.assertFalse(selected_videos(self.owner.bookmarks.current, store))
        await edit_saves(self.local, store, selected, videos)
        self.assertIsNone(self.local.state.index)
        self.owner.state.site = "tv"
        store.toggle(store.cards[0])
        await edit_saves(self.local, store, selected, videos)
        self.assertIsNone(self.local.state.index)
        store.select_all()
        with patch.object(self.local.records, "index", wraps=self.local.records.index) as read:
            await edit_saves(self.local, store, selected, videos)
            read.assert_called_once()
        self.assertFalse(store.state.selecting)
        self.assertEqual(self.local.state.index.videos, {"one", "two"})
        self.notice.call_args.kwargs["on_action"]()
        self.owner.open.assert_called_once_with("/subscriptions/bookmarks")
        store.select_all()
        two.source_kind = "oreno3d"
        self.assertFalse(selected_videos(self.local, store))
        two.source_kind = "iwara_image"
        store._rebuild()
        self.assertFalse(selected_videos(self.local, store))

    async def test_bulk_delete_requires_confirmation_and_restarts_filtered_pagination(self):
        from app.ui.components.selection_bar import edit_saves, selected_videos

        self.owner.state.provider = "hanime1"
        local = self.owner.bookmarks.current
        fresh = tuple(video(f"hanime1-{n+1}", f"Song {n}") for n in range(125))
        self.assertEqual(await local.change_many(fresh, True), 125)
        self.assertEqual(await local.change_many(fresh, True), 0)
        await local.visit_saved()
        store = local.saved
        store.filter("Song")
        await self.tasks[-1]
        await store.load(True)
        store.select_all()
        selected, videos = store.state.selected, selected_videos(local, store)
        self.assertEqual(len(videos), 120)
        self.enterContext(patch("app.ui.components.selection_bar.notice"))
        with patch("app.ui.components.selection_bar.confirm", return_value=False) as ask:
            await edit_saves(local, store, selected, videos)
            self.assertEqual(len(local.state.index.videos), 125)
            self.assertEqual(store.state.selected, selected)
            ask.return_value = True
            await edit_saves(local, store, selected, videos)
        await local.visit_saved()
        self.assertEqual(store.state.query, "Song")
        self.assertFalse(store.state.selecting)
        self.assertEqual(list(store.videos), [v.video_id for v in fresh[120:]])
        self.assertIsNone(store.next_page)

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
