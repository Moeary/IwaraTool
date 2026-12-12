"""Search recents stay in the right profile even when two sites use the same engine."""
from __future__ import annotations

import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch

from app.config import app_config
from app.core.hanime1.catalog import Refinements
from app.core.search.post_filter import PostFilter
from app.presentation.search.local_filters import local_filters
from app.presentation.search.history_entries import (
    SEARCH_HISTORY_KEY,
    _decode_search_history,
    history_site,
    read_search_history,
    search_history_label,
    without_searches,
)


def args(source="iwara", query="Keyword", sort="date"):
    return (query, source, "videos", sort, "", Refinements())


class HistoryEntryTests(unittest.TestCase):
    def test_legacy_keywords_and_explicit_sites_do_not_collapse(self):
        first = {"keyword": "Test", "source": "iwara"}
        rows = _decode_search_history([
            first, {**first, "site": "tv"}, {**first, "site": "ai"}, {**first, "site": []},
            {**first, "source": "hanime1"}, {**first, "source": "oreno3d"},
            {"keyword": "https://iwara.ai/video/a12", "source": "iwara"},
        ])
        self.assertEqual([history_site(row) for row in rows], ["tv", "ai", "hanime1", "tv", "ai"])
        self.assertEqual(len(without_searches(rows, "tv", rows[1])), 5)
        self.assertEqual([history_site(row) for row in without_searches(rows, "ai", None)], ["tv", "hanime1", "tv"])


@unittest.skipUnless(importlib.util.find_spec("flet"), "Flet required")
class RecentSearchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.ui.stores.search_history import SearchHistory

        self.make = SearchHistory
        self.data = {}
        self.enterContext(patch.object(type(app_config), "search_history_limit", PropertyMock(return_value=20)))
        self.read = self.enterContext(patch.object(app_config, "get_ui_value", side_effect=self.data.get))
        self.write = self.enterContext(patch.object(app_config, "set_ui_value", side_effect=self.data.__setitem__))

    async def test_native_deletes_one_query_only_or_all_for_selected_host(self):
        state = SimpleNamespace(history=[])
        recent = self.make(state, persistent=True)
        for site in ("tv", "ai", "tv"):
            await recent.record(site, *args())
        await recent.record("hanime1", *args("hanime1"))
        await recent.record("hanime1", *args("hanime1", sort="weekly"))
        self.assertEqual(len(state.history), 4)
        await recent.remove("hanime1", state.history[0])
        self.assertEqual(read_search_history()[0]["sort"], "date")
        await recent.remove("tv", None)
        self.assertEqual([history_site(item) for item in read_search_history()], ["hanime1", "ai"])
        await recent.resize(1)
        self.assertEqual(state.history, read_search_history())
        self.assertEqual(len(state.history), 1)
        self.assertNotIn('"ai"', self.data[SEARCH_HISTORY_KEY])

    async def test_browser_sessions_never_read_trim_or_clear_the_native_list(self):
        first, second = SimpleNamespace(history=[]), SimpleNamespace(history=[])
        one, two = self.make(first, persistent=False), self.make(second, persistent=False)
        await one.record("ai", *args())
        await one.record("tv", *args())
        await one.resize(1)
        await two.record("hanime1", *args("hanime1"))
        await two.remove("tv", None)
        self.assertEqual([history_site(item) for item in first.history], ["tv"])
        self.assertEqual([history_site(item) for item in second.history], ["hanime1"])
        self.assertEqual(two.limit, 20)
        self.assertFalse(self.data)
        self.read.assert_not_called()
        self.write.assert_not_called()

    async def test_same_keyword_with_different_local_filters_can_be_replayed_or_removed_separately(self):
        from app.ui.stores.search import SearchStore

        filters = PostFilter(min_likes=0, max_likes=100, min_views=8, max_views=900,
                             min_duration_minutes=1.5, max_duration_minutes=4.0, min_like_ratio_percent=2.5,
                             published_within_days=7, sort="duration_asc", orientation="landscape",
                             exclude_tags=("skip", "omit"))
        with patch.object(type(app_config), "search_default_source", "iwara"), \
                patch("app.presentation.preferences.current_site", return_value="tv"):
            store = SearchStore(SimpleNamespace(page=Mock(), state=SimpleNamespace(hanime=False)), Mock())
            await store.history.record("tv", *args())
            await store.history.record("tv", *args(), post_filter=filters)
            filtered, plain = read_search_history()
            self.assertIn("skip", search_history_label(filtered))
            self.assertNotIn("skip", search_history_label(plain))
            store.apply_history(filtered)
            self.assertEqual(store.state.post_filter, filters)
            store.apply_history(plain)
            self.assertEqual(store.state.post_filter, PostFilter())
            await store.history.remove("tv", filtered)
            self.assertEqual(read_search_history(), [plain])

    async def test_image_browsing_and_invalid_local_conditions(self):
        state = SimpleNamespace(history=[])
        recent = self.make(state, persistent=False)
        await recent.record("ai", "", "iwara", "images", "likes", "", Refinements())
        row, = state.history
        self.assertEqual((row["scope"], row["site"]), ("images", "ai"))
        for broken in ({"local_min_ratio": "NaN"}, {"local_min_minutes": "inf"},
                       {"local_min_likes": "100", "local_max_likes": "1"},
                       {"local_exclude_tags": [], "local_orientation": "no", "local_sort": "other"}):
            self.assertEqual(local_filters(broken), PostFilter())
        await recent.record("hanime1", *args("hanime1"), post_filter=PostFilter(min_likes=12))
        self.assertFalse(local_filters(state.history[0]).is_active())

    async def test_persistence_failure_does_not_leave_the_page_loading(self):
        from app.core.search.models import SearchPageResult
        from app.ui.stores.search import SearchStore

        with patch.object(type(app_config), "search_default_source", "iwara"):
            store = SearchStore(SimpleNamespace(page=Mock(), state=SimpleNamespace(logged_in=False)), Mock())
        self.write.side_effect = OSError("disk unavailable")
        store.set_keyword("Sample")
        with patch("app.ui.stores.search.run_search", return_value=SearchPageResult("videos")) as run, \
                patch("app.ui.stores.search.logger.warning") as log:
            await store.search()
        run.assert_called_once()
        self.assertFalse(store.state.loading)
        self.assertNotIn("Sample", str(log.call_args))
