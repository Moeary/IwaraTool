"""The user's own list of sites: which are in the menu, in what order, and where to go when one leaves it."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from app.config import app_config
from app.core import asmr, dlsite, hanime1, mediaserver, providers

OFF = dict(hanime1_enabled=False, asmr_enabled=False, dlsite_enabled=False, jellyfin_enabled=False,
           emby_enabled=False, jellyfin_server="", emby_server="", site_order="", sites_hidden="")


class SiteListCase(unittest.TestCase):
    def use(self, **settings):
        self.enterContext(patch.dict(app_config.__dict__))
        self.enterContext(patch.multiple(type(app_config), **OFF | settings))
        for module in (asmr, dlsite, hanime1, mediaserver):
            self.enterContext(patch.object(module, "available", return_value=True))


def keys(sites) -> list[str]:
    return [site.key for site in sites]


class SiteListTests(SiteListCase):
    def test_only_the_sites_turned_on_are_listed_in_the_order_given(self):
        self.use()
        self.assertEqual(keys(providers.listed()), ["tv", "ai"])
        self.use(asmr_enabled=True, hanime1_enabled=True, emby_enabled=True, emby_server="https://emby.example")
        self.assertEqual(keys(providers.listed()), ["tv", "ai", "hanime1", "asmr", "emby"])
        self.use(asmr_enabled=True, hanime1_enabled=True, site_order="asmr,ai,nothing,,tv")
        # A site the saved order does not know (added to the app since) comes last.
        self.assertEqual(keys(providers.listed()), ["asmr", "ai", "tv", "hanime1"])

    def test_the_site_on_screen_is_listed_even_when_it_is_left_out(self):
        self.use(sites_hidden="ai", hanime1_enabled=True)
        self.assertEqual(keys(providers.listed()), ["tv", "hanime1"])
        self.assertEqual(keys(providers.listed("ai")), ["tv", "ai", "hanime1"])
        self.assertEqual(keys(providers.listed("asmr")), ["tv", "hanime1"])  # off: a link cannot bring it either
        self.use(sites_hidden="tv,ai")
        self.assertEqual(keys(providers.listed()), ["tv"])  # never an empty menu

    def test_only_an_iwara_host_can_be_left_out_without_being_off(self):
        self.use(asmr_enabled=True, sites_hidden="asmr,tv")
        self.assertTrue(providers.BROWSE_SITES["asmr"].listed())
        self.assertFalse(providers.BROWSE_SITES["tv"].listed())
        self.assertTrue(providers.BROWSE_SITES["tv"].enabled())  # its links still open

    def test_order_and_hidden_sites_are_saved(self):
        self.use(asmr_enabled=True)
        saved = {}
        with patch.object(type(app_config), "_set", lambda _self, key, value: saved.__setitem__(key, value)):
            from app.config import _Setting

            for name in ("site_order", "sites_hidden"):
                setting = _Setting()
                setting.__set_name__(type(app_config), name)
                self.enterContext(patch.object(type(app_config), name, setting))
            with patch.object(type(app_config), "_get", lambda _self, key: saved.get(key, "")):
                providers.set_order(["asmr", "unknown", "tv", "ai"])
                providers.set_hidden("ai", True)
                providers.set_hidden("ai", True)
                self.assertEqual(saved, {"site_order": "asmr,tv,ai", "sites_hidden": "ai"})
                self.assertEqual(keys(providers.listed()), ["asmr", "tv"])
                providers.set_hidden("ai", False)
                self.assertEqual(saved["sites_hidden"], "")

    def test_leaving_a_site_leads_to_the_top_of_the_menu(self):
        self.use(asmr_enabled=True)
        self.assertEqual(providers.first("ai").key, "ai")  # Iwara: the host used last
        self.use(asmr_enabled=True, site_order="asmr")
        self.assertEqual(providers.first("ai").key, "asmr")
        self.use(sites_hidden="ai")
        self.assertEqual(providers.first("ai").key, "tv")

    def test_a_media_server_is_offered_before_it_has_an_address(self):
        self.use(site_order="emby")
        self.assertEqual(keys(providers.offered()), ["emby", "tv", "ai", "hanime1", "asmr", "dlsite", "jellyfin"])
        self.assertNotIn("emby", keys(providers.choices()))
        with patch.object(mediaserver, "available", return_value=False), \
                patch.object(dlsite, "available", return_value=False):
            self.assertEqual(keys(providers.offered()), ["tv", "ai", "hanime1", "asmr"])


if __name__ == "__main__":
    unittest.main()
