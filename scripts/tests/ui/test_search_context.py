"""A site change must isolate history, drafts and in-flight link resolution."""
from __future__ import annotations

import asyncio
import importlib.util
import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.config import app_config
from app.core import hanime1, providers
from app.core.search.models import SearchPageResult, SearchVideo


@unittest.skipUnless(importlib.util.find_spec("flet"), "Flet required")
class SearchContextTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.ui.stores.search import SearchStore

        self.enterContext(patch.multiple(type(app_config), hanime1_enabled=True, search_default_source="iwara",
                                         search_auto_search_enabled=False))
        self.rating = self.enterContext(patch("app.presentation.preferences.current_rating", return_value="all"))
        self.enterContext(patch("app.presentation.search.options.oreno3d_available", return_value=True))
        self.shell = SimpleNamespace(page=Mock(), state=SimpleNamespace(hanime=False, logged_in=False))
        self.shell.browsing_changed = lambda provider: setattr(self.shell.state, "hanime", provider == hanime1.SOURCE)
        self.store = SearchStore(self.shell, SimpleNamespace(history=SimpleNamespace(get_records=lambda _: {})))

    async def test_sfw_hides_private_site_history_without_losing_its_draft(self):
        store = self.store
        store.switch_site(providers.BROWSE_SITES[hanime1.SOURCE])
        store.set_keyword("separate search")
        store.set_genre("MMD")
        store.state.history = [{"source": "hanime1", "keyword": "private"}, {"source": "iwara", "keyword": "public"}]
        store.switch_site(providers.BROWSE_SITES["tv"])
        self.rating.return_value = "general"
        await store.rerun()
        self.assertEqual([item["keyword"] for item in store.recent()], ["public"])
        store.apply_history(store.state.history[0])
        self.assertEqual(store.state.source, "iwara")
        store.switch_site(providers.BROWSE_SITES[hanime1.SOURCE])
        self.assertEqual((store.state.keyword, store.state.genre), ("separate search", "MMD"))
        store.disable_hanime()
        store.switch_site(providers.BROWSE_SITES[hanime1.SOURCE])
        self.assertEqual((store.state.keyword, store.state.genre), ("", ""))

    async def test_only_submit_opens_a_pasted_work_and_restores_the_search_under_it(self):
        self.shell.open_link = Mock()
        store = self.store
        store.set_keyword("old query")
        previous = SearchVideo("A3", "Previous")
        with patch("app.ui.stores.search.run_search", return_value=SearchPageResult("videos", videos=[previous])), \
                patch("app.ui.stores.search.record_search") as record:
            await store.search(record=False)
            store.set_keyword("https://hanime1.me/watch?v=314&tracking=ignore")
            await store._auto_search(True, store._generation)
            self.shell.open_link.assert_not_called()
            await store.submit()
            record.assert_not_called()
        link, = self.shell.open_link.call_args.args
        self.assertEqual((link.key, link.site, link.url), ("hanime1-314", "hanime1", "https://hanime1.me/watch?v=314"))
        self.assertEqual((store.state.keyword, store.cards[0].history_id), ("old query", "A3"))
        store.set_keyword("https://iwara.ai/image/X7/title")
        await store.submit()
        link, = self.shell.open_link.call_args.args
        self.assertEqual((link.kind, link.key, link.site), ("image", "X7", "ai"))

    def test_links_follow_the_selected_host_and_recheck_content_access_at_click_time(self):
        from app.presentation.clipboard_links import browse_link
        from app.ui.browsing import BrowsingActions
        from app.ui.stores.app_state import AppState

        owner = BrowsingActions()
        owner.state = AppState()
        owner.open, owner.search = Mock(), Mock()

        def select(key):
            site = providers.BROWSE_SITES[key]
            owner.state.provider = site.provider
            if site.provider == providers.IWARA:
                owner.state.site = key

        owner.set_site = Mock(side_effect=select)
        link = browse_link("https://hanime1.me/watch?v=42")
        owner.state.rating = "general"
        owner.open_link(link, from_clipboard=True)
        owner.set_site.assert_not_called()
        with patch.object(type(app_config), "hanime1_enabled", False):
            self.assertIsNone(browse_link(link.url))
            owner.open_link(link)
            owner.set_site.assert_not_called()
        owner.open_link(browse_link("https://hanime1.me/search?query=Sea&genre=MMD&tracking=ignore"))
        owner.search.browse_hanime.assert_called_once()
        self.assertEqual(owner.search.browse_hanime.call_args.kwargs["keyword"], "Sea")
        self.assertEqual(owner.search.browse_hanime.call_args.kwargs["genre"], "MMD")
        owner.open.assert_called_once_with("/search")
        owner.open_link(browse_link("https://iwara.ai/profile/artist?ref=abc"))
        self.assertEqual(owner.state.browse_site.key, "ai")
        owner.open.assert_called_with("/author/artist")

    async def test_changed_iwara_filter_invalidates_old_results_but_preserves_query(self):
        store = self.store
        store.set_keyword("keep me")
        videos = [SearchVideo("abc", "only on old site", download_video_id="abc")]
        with patch("app.ui.stores.search.run_search", return_value=SearchPageResult("videos", videos=videos)):
            await store.search(record=False)
            self.assertTrue(store.cards)
            store.switch_site(providers.BROWSE_SITES[hanime1.SOURCE])
            self.rating.return_value = "general"
            await store.rerun()
            store.switch_site(providers.BROWSE_SITES["tv"])
            self.assertEqual(store.state.keyword, "keep me")
            self.assertFalse(store.cards or store.state.searched)

    def test_unregistered_sources_cannot_enter_the_history_menu_or_change_the_source(self):
        store = self.store
        store.state.history = [{"source": "removed"}, {"source": "oreno3d"}]
        self.assertEqual(store.recent(), [{"source": "oreno3d"}])
        store.set_source("removed")
        store.apply_history({"source": "removed"})
        self.assertEqual(store.state.source, "iwara")
        self.shell.page.run_task.assert_not_called()

    async def test_delayed_lookups_cannot_open_an_iwara_detail_after_a_site_switch(self):
        entered, finish = Event(), Event()

        def slow(_resolver):
            entered.set()
            finish.wait(4)
            return {"errors": ["stale"]}

        store = self.store
        store.set_source("oreno3d", auto=False)
        item = SearchVideo("42", "Test", source_kind="oreno3d")
        with patch("app.core.search.resolution.OrenoLinkResolver.run", slow):
            pending = asyncio.create_task(store.resolve_one(item))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                store.switch_site(providers.BROWSE_SITES[hanime1.SOURCE])
                revision = store.state.revision
            finally:
                finish.set()
            self.assertIsNone(await pending)
            self.assertEqual(store.state.revision, revision)
