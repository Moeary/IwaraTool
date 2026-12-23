"""The new interface's settings groups (presentation/settings/groups.py) lose no Classic card."""
from __future__ import annotations

import unittest

from app.core import providers
from app.presentation.settings import catalog, groups


class GroupTests(unittest.TestCase):
    def test_every_classic_card_has_a_group(self):
        classic = {card for c in catalog.CATEGORIES for card in c.cards}
        grouped = {card for g in groups.groups() for card in groups.shared_cards(g)}
        self.assertLessEqual(classic, grouped)
        self.assertIn("rating", grouped)
        self.assertIn("about", grouped)

    def test_old_links_land_on_a_group(self):
        for key in [c.key for c in catalog.CATEGORIES] + ["account", "proxy", "site", "aria2", "ffmpeg", "updates"]:
            self.assertIsNotNone(groups.find(key), key)
        self.assertEqual(groups.find("tools").key, "system")
        self.assertEqual(groups.find("download_dir").key, "downloads")
        self.assertEqual(groups.find("account").key, "iwara")
        self.assertEqual(groups.find("quality").key, "iwara")
        self.assertEqual(groups.find("media_servers").key, "jellyfin")
        self.assertEqual(groups.find("language").key, "appearance")
        self.assertIsNone(groups.find("shortcuts", desktop=False))
        self.assertEqual(groups.visible(desktop=True)[-1].key, "about")

    def test_shared_pages_come_first_then_one_page_per_site(self):
        every = groups.visible(desktop=True)
        sites = [g.key for g in every if g.section == groups.SITES]
        self.assertEqual(sites, ["iwara", "hanime1", "asmr", "dlsite", "jellyfin", "emby"])
        general = [g for g in every if g.section == groups.GENERAL and g.key != "about"]
        self.assertFalse({"quality", "account", "asmr", "media_servers"} & {c for g in general for c in g.cards})
        self.assertEqual(groups.site_group("hanime1"), "hanime1")
        self.assertEqual({groups.site_group(provider) for provider in providers.NATIVE_PROVIDERS}, set(sites))

    def test_saved_search_and_quick_search_names_find_the_shared_card_for_both_sites(self):
        from app.i18n import pinned_language

        queries = {"en": ("Saved searches", "Quick search"), "zh": ("常用搜索", "快捷搜索", "搜索记录"),
                   "ja": ("保存した検索", "クイック検索")}
        for lang, terms in queries.items():
            with pinned_language(lang):
                for hanime in (False, True):
                    group = groups.find("search", desktop=False, hanime=hanime)
                    shown = [(group, card) for card in group.cards]
                    for query in terms:
                        self.assertEqual(groups.search(query, shown, hanime=hanime), [(group, "search_history")])

    def test_every_card_can_be_found_by_its_title(self):
        from app.i18n import pinned_language

        shown = [(g, c) for g in groups.groups() for c in g.cards]
        with pinned_language("zh"):
            titles = groups.card_titles()
            self.assertEqual({c for _g, c in shown} - set(titles), set())
            self.assertEqual([c for _g, c in groups.search("代理", shown)], ["proxy"])
            self.assertEqual([c for _g, c in groups.search("  ", shown)], [])
            # The group's title matches too, and every word must be found.
            self.assertIn("aria2", [c for _g, c in groups.search("下载", shown)])
            self.assertEqual([c for _g, c in groups.search("下载 aria2", shown)], ["aria2"])
        with pinned_language("en"):
            self.assertEqual([c for _g, c in groups.search("PROXY", shown)], ["proxy"])

if __name__ == "__main__":
    unittest.main()
