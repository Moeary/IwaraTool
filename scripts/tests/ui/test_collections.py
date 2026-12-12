"""Private video grids, creator filters and stale response handling."""
from __future__ import annotations

import asyncio
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.core.search.personal import CollectionPage
from app.presentation.search.download_status import SearchDownloadStatus
from scripts.tests.ui.hanime_fixtures import HAS_FLET, shell, video


@unittest.skipUnless(HAS_FLET, "Flet required")
class CollectionTests(unittest.IsolatedAsyncioTestCase):
    def test_picker_filters_long_lists_and_uses_ids_even_for_same_name(self):
        from app.ui.pages.subscriptions.choices import choice_field

        select = Mock()
        rows = [(f"list-{i}", f"List {i}") for i in range(9)] + [("another", "List 1")]
        field = choice_field(rows, "list-1", select, "Playlists").content.controls[0]
        self.assertTrue(field.enable_filter and field.editable)
        self.assertNotEqual(field.options[1].text, field.options[-1].text)
        for key in ("List 1", "typed", None):
            field.on_select(SimpleNamespace(control=SimpleNamespace(value=key)))
        select.assert_not_called()
        field.on_select(SimpleNamespace(control=SimpleNamespace(value=field.options[-1].key)))
        select.assert_called_once_with("another")
        small = choice_field([("", "All"), ("A", "A")], "A", select, "Creators").content.controls[0]
        self.assertFalse(small.editable or small.enable_filter)
        small.on_select(SimpleNamespace(control=SimpleNamespace(value="")))
        select.assert_called_with("")

    async def test_account_change_invalidates_queued_likes_and_previous_profile(self):
        from app.ui import shell as ui
        from app.ui.pages import collection
        from app.ui.stores.detail import DetailStore

        owner = shell()
        owner.likes = owner.hanime_feeds["saves"]
        owner.state.provider = "iwara"
        owner.manager = Mock()
        owner.home = Mock()
        owner.details = DetailStore(owner, owner.manager)
        old = owner.details.model("video", "8")
        old.state.liked = True
        h = owner.details.model("video", "hanime1-8")
        owner.load_profile = AsyncMock()
        owner.page.run_task = Mock()
        owner.state.profile = {}
        owner._profile_asked = False
        effects = []
        self.enterContext(patch.object(collection, "use_shell", return_value=owner))
        self.enterContext(patch.object(collection, "subscribe"))
        self.enterContext(patch.object(collection, "PageFrame"))
        self.enterContext(patch.object(collection, "page_actions", return_value=[]))
        self.enterContext(patch.object(collection.ft, "use_effect", side_effect=lambda fn, _: effects.append(fn)))
        collection.LikedVideos.__wrapped__()
        effects[0]()
        first_visit, = owner.page.run_task.call_args.args
        entered, resume = threading.Event(), threading.Event()

        def delayed_profile(_):
            entered.set()
            resume.wait(2)
            return {"name": "Previous user"}

        with patch.object(ui.account, "current_profile", delayed_profile):
            task = asyncio.create_task(ui.Shell.load_profile(owner))
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            ui.Shell._on_login_changed(owner, True)
            resume.set()
            await task
        await first_visit()
        owner.manager._api_call.assert_not_called()
        self.assertFalse(owner.state.profile or owner.likes.key)
        self.assertFalse(owner.details.model("video", "8").state.liked)
        self.assertIs(owner.details.model("video", "hanime1-8"), h)
        collection.LikedVideos.__wrapped__()
        owner.manager._api_call.return_value = ([{"video": {"id": "new", "title": "Next"}}], 1, False, "")
        effects[1]()
        next_visit, = owner.page.run_task.call_args.args
        await next_visit()
        self.assertEqual(list(owner.likes.videos), ["new"])

    async def test_personal_lists_remember_creator_selection_and_filters_until_logout(self):
        from app.ui import routes

        owner = shell()
        feeds = owner.hanime_feeds
        loader = AsyncMock(return_value=CollectionPage([video()], creators=("Studio", "Other")))
        await feeds["updates"].visit((3, "updates", "Studio"), loader)
        feeds["updates"].filter("Studio")
        for tab in ("saves", "playlists"):
            await feeds[tab].visit((3, tab, ""), loader)
            self.assertFalse(feeds[tab].state.query)
            self.assertEqual(routes.parse(f"/home/mine/{tab}").path, f"/subscriptions/{tab}")
        await feeds["updates"].visit((3, "updates", "Studio"), loader)
        self.assertEqual(loader.await_count, 3)
        self.assertEqual(feeds["updates"].state.query, "Studio")
        self.assertEqual(routes.parse("/home/mine/updates").path, "/subscriptions")
        feeds.follow_changed("Studio", False)
        self.assertFalse(feeds["updates"].key)
        self.assertTrue(feeds["saves"].cards)
        feeds.clear()
        self.assertFalse(any(feeds[tab].cards for tab in ("saves", "updates", "playlists")))

    async def test_selector_survives_filtering_but_never_crosses_accounts(self):
        store = shell().hanime_feeds["updates"]
        loader = AsyncMock(side_effect=[
            CollectionPage([video()], creators=("A", "B")), CollectionPage([]), RuntimeError("private detail")])
        await store.visit((3, "updates", ""), loader)
        await store.visit((3, "updates", "B"), loader)
        self.assertEqual(store.creators, ("A", "B"))
        await store.visit((4, "updates", "B"), loader)
        self.assertFalse(store.creators)
        self.assertTrue(store.state.error)
        self.assertNotIn("private detail", store.state.error)

    async def test_private_grid_download_sends_a_public_video_payload_only(self):
        from app.ui.services.downloads import DownloadService

        owner = shell()
        owner.refresh_badges = AsyncMock()
        nas = Mock(remote=True)
        nas.download_states.return_value = {}
        nas.client.info.return_value = {"hanime1": True}
        nas.stage_preview.return_value = {"staged": 1}
        service = owner.downloads = DownloadService(owner, nas)
        service._notice = Mock()
        store = owner.hanime_feeds["saves"]
        row = video()
        row.raw = {"id": row.video_id, "token": "private-test", "playlist": "private-title"}
        row.source_url += "&list=private-list"
        await store.visit((5, "playlists", "private-list"), AsyncMock(return_value=CollectionPage([row])))
        store.select_all()
        with patch("app.core.hanime1.enabled", return_value=True), \
                patch("app.presentation.preferences.current_rating", return_value="all"):
            outcome = await service.stage_search_selection(store.selected_values(), rule_id="")
        self.assertEqual(outcome["staged"], 1)
        self.assertNotIn("private-", str(nas.mock_calls))
        items, playlists = nas.preview_selection.call_args.args
        self.assertFalse(playlists)
        self.assertEqual((items[0]["id"], items[0]["source_url"]), ("hanime1-8", "https://hanime1.me/watch?v=8"))
        self.assertEqual(items[0]["provider"], "hanime1")

    async def test_remote_marks_and_selection_use_the_right_namespace(self):
        owner = shell()
        store = owner.hanime_feeds["saves"]
        backend = Mock(remote=True)
        backend.download_states.return_value = {"hanime1-8": {"status": "remote"}, "8": {"status": "downloaded"}}
        owner.downloads.manager = backend
        await store.visit((1, "saves"), AsyncMock(return_value=CollectionPage([video()])))
        backend.download_states.assert_called_once_with(["hanime1-8"])
        self.assertEqual(store.statuses, {"hanime1-8": SearchDownloadStatus.REMOTE})
        store.select_all()
        self.assertEqual(store.selected_values()[0]["data"].video_id, "hanime1-8")
        store.changed("hanime1-8", removed=True)
        self.assertFalse(store.state.selecting or store.selected_values() or store.cards)

    async def test_paging_dedup_filtering_and_back_to_same_grid(self):
        store = shell().hanime_feeds["saves"]
        first, second = video(), video("hanime1-9", "Ocean")
        loader = AsyncMock(side_effect=[CollectionPage([first], 1), CollectionPage([first, second], 2),
                                        CollectionPage([first, second], 3)])
        await store.visit(("mine",), loader)
        key = store.scroll_key
        await store.load(more=True)
        await store.visit(("mine",), loader)
        self.assertEqual(store.scroll_key, key)
        self.assertEqual(len(store.cards), 2)
        self.assertEqual(loader.await_count, 2)
        store.select_all()
        store.filter("OCEAN")
        self.assertEqual([card.title for card in store.cards], ["Ocean"])
        self.assertFalse(store.state.selected)
        await store.load(more=True)
        self.assertIsNone(store.next_page)
        self.assertEqual(len(store.videos), 2)

    async def test_unlike_preserves_scroll_and_fills_shifted_page_boundary(self):
        store = shell().hanime_feeds["saves"]
        videos = [video(f"hanime1-{i}") for i in range(1, 8)]
        reads = []

        async def load(page):
            reads.append(page)
            end = (page + 1) * 2
            return CollectionPage(videos[page * 2:end], page + 1 if end < len(videos) else None)

        await store.visit(("likes", "tv", "all", 1), load)
        await store.load(more=True)
        store.select_all()
        pos = store.scroll_key
        store.changed(videos.pop(1).video_id, removed=True)
        await store.visit(store.key, load)
        self.assertEqual(store.scroll_key, pos)
        self.assertEqual(len(store.state.selected), 3)
        self.assertEqual(reads, [0, 1])
        await store.load(more=True)
        self.assertEqual(reads, [0, 1, 1, 2])
        self.assertEqual(list(store.videos), [row.video_id for row in videos])
        self.assertIsNone(store.next_page)

    async def test_old_page_cannot_reinsert_a_removed_card(self):
        store = shell().hanime_feeds["saves"]
        entered, resume = asyncio.Event(), asyncio.Event()

        async def load(page):
            if page:
                entered.set()
                await resume.wait()
            return CollectionPage([video()], 1)

        await store.visit(("mine",), load)
        task = asyncio.create_task(store.load(more=True))
        await entered.wait()
        store.changed("hanime1-8", removed=True)
        resume.set()
        await task
        self.assertFalse(store.videos or store.state.loading)

    async def test_switch_and_logout_drop_delayed_pages(self):
        store = shell().hanime_feeds["saves"]
        entered, resume = asyncio.Event(), asyncio.Event()

        async def slow(_page):
            entered.set()
            await resume.wait()
            return CollectionPage([video()])

        task = asyncio.create_task(store.visit(("previous",), slow))
        await entered.wait()
        await store.visit(("fresh",), AsyncMock(return_value=CollectionPage([video("hanime1-9")])))
        resume.set()
        await task
        self.assertEqual(list(store.videos), ["hanime1-9"])
        self.assertEqual(store.key, ("fresh",))
        entered.clear()
        resume.clear()
        task = asyncio.create_task(store.visit(("third",), slow))
        await entered.wait()
        store.clear()
        resume.set()
        await task
        self.assertFalse(store.videos or store.key or store.state.loaded)
