"""The settings groups (presentation/settings/groups.py): no card is lost, earlier names still lead somewhere."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from app.config import app_config
from app.core import asmr, dlsite, hanime1, mediaserver, providers
from app.presentation.settings import groups

SITES = dict(hanime1_enabled=False, asmr_enabled=False, dlsite_enabled=False, jellyfin_enabled=False,
             emby_enabled=False, jellyfin_server="", emby_server="", site_order="", sites_hidden="")

# What the settings page before v1.3 was made of.
OLD_CATEGORIES = ("general", "home", "network", "downloads", "search", "subscriptions", "tools", "system", "shortcuts")
OLD_CARDS = {
    "appearance", "font", "language", "updates", "data_paths", "home_layout", "home_cache", "site", "account", "proxy",
    "download_dir", "quality", "behavior", "concurrency", "download_policy", "aria2", "search_engine", "search_history",
    "search_limit", "search_bridge", "subscription_automation", "subscription_prompt", "cover_performance", "ffmpeg",
    "window", "card_clicks", "playback", "request_policy", "maintenance",
}


class GroupTests(unittest.TestCase):
    def setUp(self):
        self.use_sites()
        for module in (asmr, dlsite, hanime1, mediaserver):
            self.enterContext(patch.object(module, "available", return_value=True))

    def use_sites(self, **settings):
        self.enterContext(patch.dict(app_config.__dict__))
        self.enterContext(patch.multiple(type(app_config), **SITES | settings))

    def test_every_old_card_has_a_group(self):
        grouped = {card for g in groups.groups() for card in groups.shared_cards(g)}
        self.assertLessEqual(OLD_CARDS, grouped)
        self.assertIn("rating", grouped)
        self.assertIn("about", grouped)

    def test_old_links_land_on_a_group(self):
        for key in (*OLD_CATEGORIES, "account", "proxy", "site", "aria2", "ffmpeg", "updates"):
            self.assertIsNotNone(groups.find(key), key)
        self.assertEqual(groups.find("tools").key, "system")
        self.assertEqual(groups.find("download_dir").key, "downloads")
        self.assertEqual(groups.find("account").key, "iwara")
        self.assertEqual(groups.find("quality").key, "iwara")
        self.assertEqual(groups.find("media_servers").key, "jellyfin")
        self.assertEqual(groups.find("language").key, "appearance")
        self.assertEqual(groups.find("site").key, "sites")
        self.assertEqual({groups.find(key).key for key in ("home", "subscriptions", "search_engine")}, {"iwara"})
        self.assertIsNone(groups.find("shortcuts", desktop=False))
        self.assertEqual(groups.visible(desktop=True)[-1].key, "about")

    def sites_shown(self):
        return [g.key for g in groups.visible(desktop=True) if g.section == groups.SITES]

    def test_shared_pages_come_first_then_the_pages_of_the_sites_in_use(self):
        self.assertEqual(self.sites_shown(), ["sites", "iwara"])
        self.use_sites(asmr_enabled=True, emby_enabled=True, emby_server="https://emby.example",
                       jellyfin_enabled=True)  # (Jellyfin without its address is not in use yet)
        self.assertEqual(self.sites_shown(), ["sites", "iwara", "asmr", "emby"])
        self.use_sites(asmr_enabled=True, dlsite_enabled=True, site_order="dlsite,ai,asmr", sites_hidden="tv")
        self.assertEqual(self.sites_shown(), ["sites", "dlsite", "iwara", "asmr"])  # in the site menu's order
        self.use_sites(asmr_enabled=True, sites_hidden="tv,ai")
        self.assertEqual(self.sites_shown(), ["sites", "asmr"])

    def test_the_page_of_a_site_that_is_off_is_still_there_to_turn_it_on(self):
        every = [g.key for g in groups.every(desktop=True) if g.provider]
        self.assertEqual(every, ["iwara", "hanime1", "asmr", "dlsite", "jellyfin", "emby"])
        self.assertEqual({groups.site_group(provider) for provider in providers.NATIVE_PROVIDERS}, set(every))
        self.assertEqual(groups.find("asmr").key, "asmr")
        with patch.object(dlsite, "available", return_value=False):  # a site that cannot run here has none
            self.assertIsNone(groups.find("dlsite"))

    def test_what_one_site_has_is_on_its_own_page_only(self):
        general = {c for g in groups.groups() if g.section == groups.GENERAL for c in g.cards}
        own = {c for g in groups.groups() if g.provider for c in g.cards}
        self.assertFalse(general & own)
        self.assertLessEqual({"home_layout", "home_cache", "search_engine", "search_bridge", "subscription_automation",
                              "subscription_prompt", "hanime_home"}, own)

    def test_saved_search_and_quick_search_names_find_the_shared_card(self):
        from app.i18n import pinned_language

        queries = {"en": ("Saved searches", "Quick search"), "zh": ("常用搜索", "快捷搜索", "搜索记录"),
                   "ja": ("保存した検索", "クイック検索")}
        for lang, terms in queries.items():
            with pinned_language(lang):
                group = groups.find("search", desktop=False)
                shown = [(group, card) for card in group.cards]
                for query in terms:
                    self.assertEqual(groups.search(query, shown), [(group, "search_history")])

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
