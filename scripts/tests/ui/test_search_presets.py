"""Named searches stay independent of history, browser sessions and other hosts."""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.config import app_config
from app.core import providers
from app.core.hanime1.catalog import Refinements
from app.core.search.post_filter import PostFilter
from app.presentation.search.history_entries import query_entry, search_history_label
from app.presentation.search.presets import (
    NAME_LIMIT,
    SearchPreset,
    decode_presets,
    encode_presets,
    matches,
    name_issue,
    savable_entry,
    suggested_name,
)
from app.ui.stores.search_presets import SearchPresets


class PresetTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.data = {}
        self.read = self.enterContext(patch.object(app_config, "get_ui_value", side_effect=self.data.get))
        self.write = self.enterContext(patch.object(app_config, "set_ui_value", side_effect=self.data.__setitem__))
        self.tv = query_entry("tv", "Night sky", "iwara", "images", "likes",
                              post_filter=PostFilter(min_views=150, sort="views"))
        self.ai = {**self.tv, "site": "ai"}
        self.chart = query_entry("hanime1", "", "hanime1", "videos", "weekly", "MMD",
                                 Refinements(("A", "B", "C", "音樂"), True, "2025 年 2 月", "10 分鐘 +"))

    async def test_native_relaunch_and_history_removal_do_not_lose_named_searches(self):
        from app.ui.stores.search_history import SearchHistory

        saved = SearchPresets(persistent=True)
        for site, entry in (("ai", self.ai), ("tv", self.tv), ("hanime1", self.chart)):
            await saved.save(site, "  First  ", entry)
        await SearchHistory(SimpleNamespace(history=[]), persistent=True).remove("tv", None)
        another = SearchPresets(persistent=True)
        for site, entry in (("ai", self.ai), ("tv", self.tv), ("hanime1", self.chart)):
            self.assertEqual(another.items(site), (SearchPreset("First", entry),))
        await another.remove("tv", another.items("tv")[0])
        self.assertFalse(SearchPresets(persistent=True).items("tv"))
        self.assertTrue(SearchPresets(persistent=True).items("ai"))

    async def test_session_only_and_explicit_update_keep_order_and_detect_stale_edits(self):
        saved = SearchPresets(persistent=False)
        other = {**self.tv, "keyword": "Day sky"}
        await saved.save("tv", "First", self.tv)
        previous, = saved.items("tv")
        await saved.save("tv", "Day", other)
        with self.assertRaises(ValueError):
            await saved.save("tv", "day", self.tv, previous=previous)
        with self.assertRaises(ValueError):
            await saved.save("tv", "copy", dict(other, keyword="DAY Sky"))
        await saved.save("tv", "Night", self.tv, previous=previous)
        with self.assertRaises(ValueError):
            await saved.save("tv", "Old", self.tv, previous=previous)
        self.assertEqual([s.name for s in saved.items("tv")], ["Day", "Night"])
        updated = dict(self.tv, sort="views")
        await saved.save("tv", "Night", updated, previous=saved.items("tv")[1])
        self.assertEqual(saved.items("tv")[1].entry, updated)
        await saved.remove("tv", previous)
        self.assertEqual(len(saved.items("tv")), 2)
        self.assertFalse(SearchPresets(persistent=False).items("tv"))
        self.read.assert_not_called()
        self.write.assert_not_called()

    async def test_concurrent_changes_survive_and_write_failure_leaves_last_good_state(self):
        saved = SearchPresets(persistent=True)
        await asyncio.gather(*(saved.save("tv", str(i), dict(self.tv, keyword=str(i))) for i in range(3)))
        self.assertEqual(len(SearchPresets(persistent=True).items("tv")), 3)
        self.write.side_effect = OSError("disk unavailable")
        with self.assertRaises(OSError):
            await saved.remove("tv", saved.items("tv")[0])
        self.assertEqual(len(saved.items("tv")), 3)

    def test_only_valid_queries_for_the_requested_site_survive_decode(self):
        self.assertFalse(decode_presets("tv", "{invalid"))
        rows = [{"name": "one", "entry": self.tv}, {"name": "ONE", "entry": dict(self.tv, keyword="new")},
                {"name": "two", "entry": self.tv}, None, 42, {}, {"name": "wrong", "entry": self.ai}]
        self.assertEqual(decode_presets("tv", rows), (SearchPreset("one", self.tv),))
        for fields in ({"sort": "invalid"}, {"source": []}, {"source": "unknown"}, {"scope": "other"},
                       {"scope": "tags", "keyword": ""}, {"site": "invalid"}, {"keyword": "https://iwara.tv/video/ABC"}):
            self.assertIsNone(savable_entry("tv", dict(self.tv, **fields)))
        self.assertIsNone(savable_entry("ai", query_entry("ai", "x", "oreno3d", "videos", "date")))
        self.assertIsNone(savable_entry("tv", self.chart))
        self.assertTrue(name_issue(" ", ()))
        self.assertTrue(name_issue("x" * (NAME_LIMIT + 1), ()))
        self.assertTrue(suggested_name(self.chart))
        self.assertEqual(suggested_name(self.tv), "Night sky")

    def test_chart_matching_includes_hidden_tags_and_simplified_spelling(self):
        label = search_history_label(self.chart)
        self.assertNotIn("音樂", label)
        self.assertTrue(matches(self.chart, label, "音乐 mmd show", "Shows"))
        self.assertFalse(matches(self.chart, label, "音乐 other"))
        reversed_tags = dict(self.chart, tags="音樂\nC\nB\nA")
        encoded = encode_presets((SearchPreset("One", self.chart), SearchPreset("Two", reversed_tags)))
        self.assertEqual(decode_presets("hanime1", encoded), (SearchPreset("One", self.chart),))

    async def test_draft_is_a_snapshot_and_a_shared_search_drops_tracking_and_foreign_fields(self):
        from app.ui.stores.search import SearchStore

        self.enterContext(patch.multiple(type(app_config), hanime1_enabled=True, search_default_source="iwara"))
        self.enterContext(patch("app.presentation.preferences.current_site", return_value="tv"))
        self.enterContext(patch("app.presentation.preferences.current_rating", return_value="all"))
        shell = SimpleNamespace(page=Mock(), state=SimpleNamespace(hanime=False))
        store = SearchStore(shell, Mock(), persistent=False)
        store.state.scope = "images"
        store.state.post_filter = PostFilter(min_views=150, sort="views")
        store.set_keyword("Night sky")
        store.state.sort = "likes"
        self.assertEqual(store.current_query(), self.tv)
        await store.presets.save("tv", "Night", store.current_query())
        store.set_keyword("Different")
        self.assertEqual(store.saved_queries()[0].entry, self.tv)
        store.switch_site(providers.BROWSE_SITES["hanime1"])
        self.assertFalse(store.saved_queries())
        store.set_keyword("https://hanime1.me/search?query=Sea&genre=MMD&tracking=ignore")
        clean = store.current_query()
        self.assertEqual((clean["keyword"], clean["genre"]), ("Sea", "MMD"))
        await store.presets.save("hanime1", "Search", dict(clean, rating="ecchi", tracking="ignore"))
        encoded = encode_presets(store.saved_queries())
        for unwanted in ("ignore", "rating", "https://", "Night"):
            self.assertNotIn(unwanted, encoded)
        store.set_keyword("https://hanime1.me/watch?v=314")
        self.assertIsNone(store.current_query())
        store.switch_site(providers.BROWSE_SITES["tv"])
        self.assertEqual(store.saved_queries()[0].entry, self.tv)
        shell.page.run_task.assert_not_called()

    def test_temporary_keyword_validates_the_scope_and_displays_the_available_order(self):
        chart = SearchPreset("Chart", self.chart)
        changed, issue = chart.with_keyword("  Sea ")
        self.assertFalse(issue)
        self.assertEqual(changed, dict(self.chart, keyword="Sea"))
        self.assertEqual(chart.entry["keyword"], "")
        self.assertIsNone(chart.with_keyword("https://iwara.tv/video/A1")[0])
        trend = SearchPreset("Trending", query_entry("tv", "", "iwara", "images", "trending"))
        self.assertEqual(trend.with_keyword("Blue")[0]["sort"], "date")
        self.assertEqual(trend.entry["sort"], "trending")
        author = SearchPreset("Artist", query_entry("tv", "Artist", "iwara", "authors", "relevance"))
        self.assertIsNone(author.with_keyword("  ")[0])
        self.assertEqual(author.with_keyword("New artist")[0]["sort"], "relevance")
