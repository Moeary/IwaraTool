"""Guest flows never require an account or write to a connected download server."""
from __future__ import annotations

import asyncio
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app.core import hanime1
from app.core.bookmarks import BookmarkIndex
from app.core.search.personal import CollectionPage
from scripts.tests.ui.hanime_fixtures import HAS_FLET, shell, video


@unittest.skipUnless(HAS_FLET, "Flet required")
class GuestTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(hanime1, "enabled", return_value=True))
        self.owner = shell()
        self.owner.open = Mock()
        self.owner.page.run_task = lambda fn, *args: asyncio.create_task(fn(*args))
        self.local = self.owner.bookmarks.current
        self.addCleanup(self.owner.bookmarks.close)
        self.notice = self.enterContext(patch("app.ui.components.bookmarks.notice"))
        self.owner.hanime_account.call = AsyncMock(side_effect=AssertionError("private request"))

    async def asyncTearDown(self):
        self.owner.hanime_account.call.assert_not_called()

    async def test_detail_saves_and_follows_survive_account_cleanup_then_can_be_undone(self):
        from app.ui.components.bookmarks import detail_buttons

        clip = video()
        await self.local.prepare()
        save, follow = detail_buttons(self.owner, clip, clip.author_name, False)
        await save.on_click(None)
        self.notice.call_args.kwargs["on_action"]()
        self.owner.open.assert_called_once_with("/subscriptions/bookmarks")
        await follow.on_click(None)
        self.assertEqual(self.local.state.selected, clip.author_name)
        self.owner.hanime_account.close()
        self.assertEqual(self.local.state.index, BookmarkIndex(frozenset([clip.video_id]), (clip.author_name,)))
        await self.local.visit_saved()
        self.assertEqual(len(self.local.saved.cards), 1)
        remove, unfollow = detail_buttons(self.owner, clip, clip.author_name, True)
        await remove.on_click(None)
        self.assertFalse(self.local.saved.cards)
        await self.notice.call_args.kwargs["on_action"]()
        self.assertIn(clip.video_id, self.local.state.index.videos)
        await unfollow.on_click(None)
        self.assertFalse(self.local.state.index.creators)
        await self.notice.call_args.kwargs["on_action"]()
        self.assertEqual(self.local.state.index.creators, (clip.author_name,))

    async def test_card_menu_on_device_list_cannot_mutate_an_account_or_cross_sites(self):
        from app.core.download.locations import FileLocation
        from app.presentation.media import video_actions as va
        from app.presentation.media.cards import video_card
        from app.ui.components.video_actions import VideoMenu

        row = video()
        card = video_card(row)
        self.owner.search = Mock(hanime_available=lambda: True)
        self.enterContext(patch.object(va, "record_location", return_value=FileLocation()))
        menu = VideoMenu(self.owner, scope="home", item_for=lambda _: row)
        action, = [a for a in await menu.actions(card) if a.id == va.BOOKMARK]
        await menu.run(card, action)
        view = self.notice.call_args.kwargs["on_action"]
        self.owner.state.provider = "iwara"
        view()
        self.owner.open.assert_not_called()
        self.assertFalse(await self.local.change(row, False))
        self.owner.state.provider = "hanime1"
        account = self.owner.hanime_account
        with patch.object(type(account), "signed_in", True):
            saved = VideoMenu(self.owner, scope="subscription", item_for=lambda _: row, collection="bookmarks")
            options = {a.id: a for a in await saved.actions(card, touch=True)}
            self.assertFalse({va.WATCH_LATER, va.REMOVE_LATER} & options.keys())
            await saved.run(card, options[va.UNBOOKMARK])
            undo = self.notice.call_args.kwargs["on_action"]
            self.owner.state.provider = "iwara"
            await undo()
        self.assertFalse(self.local.records.index().videos)

    async def test_only_the_selected_creator_is_loaded_and_late_results_are_ignored(self):
        first = threading.Event()
        release = threading.Event()

        def load(name, page):
            if name == "A":
                first.set()
                release.wait(3)
            return CollectionPage([video(title=name)])

        await self.local.change("B", True)
        await self.local.change("A", True)
        task = asyncio.create_task(self.local.visit_creator("A", load))
        self.assertTrue(await asyncio.to_thread(first.wait, 2))
        try:
            self.local.state.selected = "B"
            await self.local.visit_creator("B", load)
            stale = Mock()
            await self.local.visit_creator("A", stale)
            stale.assert_not_called()
        finally:
            release.set()
        await task
        self.assertEqual([c.title for c in self.local.creator.cards], ["B"])
        await self.local.change("B", False)
        self.assertEqual(self.local.state.selected, "A")
        self.assertFalse(self.local.creator.cards)

    async def test_read_and_write_errors_do_not_trigger_login_or_claim_success(self):
        from app.ui.components.bookmarks import change

        with patch.object(self.local.records, "index", side_effect=OSError("private path")):
            self.assertFalse(await self.local.prepare())
            self.assertNotIn("private path", self.local.state.error)
        self.assertTrue(await self.local.prepare(force=True))
        with patch.object(self.local.records, "save", side_effect=OSError("private path")):
            await change(self.local, video(), True)
            self.assertEqual(self.notice.call_args.args[1], "warning")
            self.assertNotIn("private path", self.local.state.error)
        self.assertFalse(self.local.state.index.videos or self.local.state.writing)
        await change(self.local, video(), True)
        self.assertFalse(self.local.state.error)

    async def test_undo_refreshes_the_mounted_saved_grid_on_the_subscriptions_root(self):
        import flet as ft

        from app.ui.components.bookmarks import change, detail_buttons
        from app.ui.pages.subscriptions import local as ui

        owner = self.owner
        owner.state.path = "/subscriptions"
        self.enterContext(patch.object(ui, "use_shell", return_value=owner))
        self.enterContext(patch.object(ui, "subscribe"))
        self.enterContext(patch.object(ui, "PageFrame"))
        self.enterContext(patch.object(ui, "CollectionVideos"))
        self.enterContext(patch.object(ui, "page_actions", return_value=[]))
        effect = self.enterContext(patch.object(ft, "use_effect"))

        async def render(previous=None):
            ui.LocalFeed.__wrapped__(self.local, "Saved", None, "bookmarks")
            callback, deps = effect.call_args.args
            if previous != deps:
                owner.page.run_task = Mock()
                callback()
                await owner.page.run_task.call_args.args[0]()
                owner.page.run_task = lambda fn, *args: asyncio.create_task(fn(*args))
            return deps

        first = video()
        second = video("hanime1-9")
        await self.local.change(first, True)
        await self.local.change(second, True)
        deps = await render()
        await change(self.local, second, False)
        deps = await render(deps)
        self.assertEqual(len(self.local.saved.cards), 1)
        await self.notice.call_args.kwargs["on_action"]()
        await render(deps)
        self.assertEqual(len(self.local.saved.cards), 2)
        self.assertEqual(self.notice.call_count, 1)
        owner.state.provider = "iwara"
        self.assertEqual(detail_buttons(owner, first, first.author_name, False), (None, None))

    async def test_external_change_refreshes_saved_grid_and_its_selection(self):
        clip = video()
        await self.local.change(clip, True)
        await self.local.visit_saved()
        self.local.saved.toggle(self.local.saved.cards[0])
        self.assertTrue(self.local.saved.state.selected)
        self.local.records.save(clip, False)
        await self.local.prepare(force=True)
        self.assertFalse(self.local.saved.state.selected or self.local.saved.cards)
        self.assertFalse(self.local.state.index.videos)
