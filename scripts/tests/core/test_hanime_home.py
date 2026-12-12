"""Hanime1 Home has its own layout and only stores an explicit row definition."""
from __future__ import annotations

import json
import unittest
from types import SimpleNamespace

from app.core.home.feed import HOME_SECTIONS_KEY
from app.presentation.home import hanime as home


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.values = {HOME_SECTIONS_KEY: "old Iwara data"}
        self.store = SimpleNamespace(get_ui_value=self.values.get, set_ui_value=self.values.__setitem__)

    def test_default_sections_map_to_private_latest_and_ranked_requests(self):
        private, latest, ranks = [s.section() for s in home.load_specs(self.store)]
        self.assertTrue(private.tabs[0].needs_login)
        self.assertEqual([t.sort for t in latest.tabs], ["date", "release", "watching"])
        self.assertEqual([t.sort for t in ranks.tabs][:3], ["daily", "weekly", "monthly"])
        self.assertTrue(all(t.opens_in_search for t in (*latest.tabs, *ranks.tabs)))

    def test_migration_and_explicit_reset_do_not_touch_iwara(self):
        self.values.update(hanime1_home_chart="weekly", hanime1_home_genre="MMD")
        migrated = home.load_specs(self.store)
        self.assertEqual(migrated[-1].genre, "MMD")
        self.assertEqual(migrated[-1].sort, "weekly")
        home.save_specs(home.default_specs(), self.store)
        self.assertEqual(home.load_specs(self.store), home.default_specs())
        self.assertEqual(self.values[HOME_SECTIONS_KEY], "old Iwara data")

    def test_hidden_and_custom_rows_round_trip_in_order(self):
        specs = [home.RowSpec("new", home.CUSTOM, "A", "Studio", "MMD", "monthly"),
                 home.RowSpec("old", home.RANKINGS, enabled=False)]
        home.save_specs(specs, self.store)
        self.assertEqual(home.load_specs(self.store), specs)
        tab = specs[0].section().tabs[0]
        self.assertEqual((tab.sort, tab.value, dict(tab.params)["genre"]), ("monthly", "Studio", "MMD"))
        self.assertTrue(specs[0].section().id.startswith("hanime1_"))

    def test_invalid_settings_never_lose_the_whole_home_or_duplicate_private_requests(self):
        for broken in ("?", {}, "true", [None], [{"mode": "invalid", "id": "A"}],
                       [{"id": "X", "mode": "updates", "enabled": False}]):
            self.values[home.ROWS_KEY] = broken
            self.assertEqual(home.load_specs(self.store), home.default_specs())
        self.values[home.ROWS_KEY] = json.dumps([
            {"id": "A", "mode": "updates", "keyword": "drop", "genre": "MMD"},
            {"id": "A", "mode": "latest"},
            {"id": "B", "mode": "updates"},
            {"id": "C", "mode": "custom", "sort": [], "genre": ["??"]},
        ])
        self.assertEqual(home.load_specs(self.store), [home.RowSpec("A", home.UPDATES), home.RowSpec("C", home.CUSTOM)])
