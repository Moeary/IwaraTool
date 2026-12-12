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
