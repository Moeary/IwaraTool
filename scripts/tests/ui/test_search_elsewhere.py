"""A search taken to another site: offered after a change of site, and where a search found nothing."""
from __future__ import annotations

import asyncio
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.config import app_config
from app.core import asmr, dlsite, hanime1, mediaserver
from app.core.search.models import SearchPageResult

OFF = dict(jellyfin_enabled=False, emby_enabled=False, jellyfin_server="", emby_server="", site_order="",
           sites_hidden="", search_default_source="iwara", search_auto_search_enabled=False)


@unittest.skipUnless(importlib.util.find_spec("flet"), "Flet required")
class ElsewhereCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.ui.browsing import BrowsingActions
        from app.ui.site_stores import SiteStores
        from app.ui.stores.app_state import AppState
        from app.ui.stores.search import SearchStore

        self.enterContext(patch.multiple(type(app_config), hanime1_enabled=True, asmr_enabled=True, dlsite_enabled=True,
                                         **OFF))
        for module in (asmr, dlsite, hanime1, mediaserver):
            self.enterContext(patch.object(module, "available", return_value=True))
        self.iwara = self.enterContext(patch("app.presentation.preferences.current_site", return_value="tv"))
        self.enterContext(patch("app.presentation.preferences.set_site",
                                side_effect=lambda key: setattr(self.iwara, "return_value", key)))
        self.rating = self.enterContext(patch("app.presentation.preferences.current_rating", return_value="all"))

        class Shell(BrowsingActions, SiteStores):
            pass

        shell = self.shell = Shell()
        shell.state = AppState()
        shell.page, shell.open = Mock(), Mock()
        self.play = SimpleNamespace(signed_in=False, saved_login=False)
        guest = SimpleNamespace(signed_in=False, saved_login=False)
        shell.dlsite_account, shell.hanime_account, shell.asmr_account = self.play, guest, guest
        shell.media_accounts = {}

        def changed(provider):
            shell.state.provider = provider

        shell.browsing_changed = changed
        shell._sync_iwara_site = lambda: setattr(shell.state, "site", self.iwara.return_value)
        manager = SimpleNamespace(history=SimpleNamespace(get_records=lambda _ids: {}))
        self.store = shell.search = SearchStore(shell, manager, persistent=False)

    def go(self, key):
        self.shell.set_site(key)
        self.assertEqual(self.shell.state.browse_site.key, key)

    async def find_nothing(self, words):
        self.store.set_keyword(words)
        with patch("app.ui.stores.search.run_search", return_value=SearchPageResult("videos")):
            await self.store.search(record=False)
        self.assertTrue(self.store.state.searched and not self.store.cards)


class OfferTests(ElsewhereCase):
    def test_the_last_search_waits_on_the_next_sites_until_it_is_used(self):
        store = self.store
        store.set_keyword("sea shanty")
        for key in ("hanime1", "asmr", "ai"):
            self.go(key)
            self.assertEqual((store.state.keyword, store.state.offer), ("", "sea shanty"))  # never typed in by itself
        self.go("tv")
        self.assertEqual((store.state.keyword, store.state.offer), ("sea shanty", ""))  # it is there already
        self.go("asmr")
        store.search_words(store.state.offer)
        self.assertEqual((store.state.keyword, store.state.offer, store.state.source), ("sea shanty", "", "asmr"))
        self.assertFalse(store._source_pinned)
        self.assertEqual(self.shell.page.run_task.call_args.args[1], True)  # searched, and kept in the history
        store.set_keyword("rain")
        self.go("hanime1")
        self.assertEqual(store.state.offer, "rain")  # what was searched last

    def test_typing_or_dismissing_drops_it(self):
        store = self.store
        store.set_keyword("sea")
        self.go("asmr")
        store.set_keyword("")  # an emptied field is no search
        self.assertEqual(store.state.offer, "sea")
        store.set_keyword("r")
        self.assertEqual(store.state.offer, "")
        store.set_keyword("")
        self.go("hanime1")
        self.assertEqual(store.state.offer, "")
        self.go("tv")
        self.go("asmr")
        self.assertEqual(store.state.offer, "sea")
        store.drop_offer()
        self.go("hanime1")
        self.assertEqual(store.state.offer, "")

    def test_what_means_nothing_elsewhere_is_not_offered(self):
        store = self.store
        store.browse_works(keyword="$circle:Moon$")
        self.go("tv")
        self.assertEqual(store.state.offer, "Moon")
        store.drop_offer()
        store.set_scope("tags")
        store.set_keyword("dance, blender")
        self.go("asmr")
        self.assertEqual(store.state.offer, "")
        store.browse_works(keyword="RJ01234567")
        self.go("hanime1")
        self.assertEqual(store.state.offer, "")
        self.go("dlsite")
        self.assertEqual(store.state.offer, "RJ01234567")

    def test_sfw_leaves_the_search_on_the_18_plus_site(self):
        self.go("hanime1")
        self.store.set_keyword("private")
        self.rating.return_value = "general"
        self.go("tv")
        self.assertEqual((self.store.state.offer, self.store._carried), ("", None))

    def test_the_chip_searches_and_goes_away(self):
        from app.i18n import pinned_language
        from app.ui.pages.search.elsewhere import offer

        self.store.set_keyword("sea")
        self.assertIsNone(offer(self.shell))
        self.go("dlsite")
        self.assertIsNone(offer(self.shell))  # nothing can be searched there before a sign-in
        self.play.signed_in = True
        with pinned_language("en"):
            chip = offer(self.shell)
        self.assertEqual(chip.label, "Search “sea” here too")
        chip.on_delete(None)
        self.assertIsNone(offer(self.shell))


class NothingFoundTests(ElsewhereCase):
    def others(self):
        from app.ui.pages.search.elsewhere import other_sites

        return [(site.key, words) for site, words in other_sites(self.shell)]

    async def test_the_other_sites_of_the_menu_that_can_be_searched(self):
        await self.find_nothing("sea")
        self.assertEqual(self.others(), [("ai", "sea"), ("hanime1", "sea"), ("asmr", "sea")])
        self.play.saved_login = True
        self.enterContext(patch.multiple(type(app_config), site_order="dlsite,asmr", sites_hidden="ai"))
        self.assertEqual(self.others(), [("dlsite", "sea"), ("asmr", "sea"), ("hanime1", "sea")])
        self.rating.return_value = "general"
        self.assertEqual(self.others(), [("dlsite", "sea"), ("asmr", "sea")])
        self.store.set_keyword("not searched yet")
        self.assertEqual(self.others()[0], ("dlsite", "sea"))  # what found nothing, not what is being typed

    async def test_an_empty_search_leads_nowhere_else(self):
        from app.ui.pages.search.elsewhere import elsewhere

        await self.find_nothing("")
        self.assertIsNone(elsewhere(self.shell))

    async def test_a_button_searches_there(self):
        await self.find_nothing("sea")
        self.shell.search_on("asmr", "sea")
        self.assertEqual((self.shell.state.provider, self.store.state.keyword), ("asmr", "sea"))
        self.assertEqual((self.store.state.offer, self.store.state.scope), ("", "videos"))
        self.shell.open.assert_called_once()
        self.assertEqual(self.shell.open.call_args.args, ("/search",))
        with patch.object(type(app_config), "hanime1_enabled", False):  # turned off meanwhile
            self.shell.search_on("hanime1", "sea")
        self.assertEqual(self.shell.state.provider, "asmr")


class BeforeTheSignInTests(ElsewhereCase):
    """A kept sign-in is read back when its site shows for the first time: a search asked for before that waits."""

    async def asyncSetUp(self):
        self.tasks = []
        self.shell.page.run_task = lambda fn, *args: self.tasks.append(asyncio.ensure_future(fn(*args)))
        await self.find_nothing("sea")
        self.play.saved_login = True
        self.search = self.enterContext(patch("app.ui.stores.search.run_search", return_value=SearchPageResult("videos")))
        self.shell.search_on("dlsite", "sea")
        await self.settle()
        self.search.assert_not_called()
        self.assertFalse(self.store.state.searched or self.store.state.loading)

    async def settle(self):
        while self.tasks:
            await self.tasks.pop(0)

    async def sign_in(self):
        self.play.signed_in = self.shell.state.dlsite_signed_in = True
        self.store.account_changed("dlsite")
        await self.settle()

    async def test_it_runs_once_the_account_is_there(self):
        await self.sign_in()
        self.search.assert_called_once()
        self.assertEqual(self.search.call_args.args[0].keyword, "sea")
        self.assertTrue(self.store.state.searched)
        self.store.account_changed("dlsite")  # into another account: only what waited is asked for again
        await self.settle()
        self.search.assert_called_once()

    async def test_the_account_may_come_back_while_its_words_are_written_to_the_history(self):
        async def slow(*_args, **_kwargs):
            if not self.play.signed_in:
                self.play.signed_in = self.shell.state.dlsite_signed_in = True
                self.store.account_changed("dlsite")

        with patch.object(self.store.history, "record", side_effect=slow):
            self.store.search_words("rain")
            await self.settle()
        self.search.assert_called_once()
        self.assertEqual(self.search.call_args.args[0].keyword, "rain")
        self.assertTrue(self.store.state.searched)

    async def test_other_words_or_another_site_drop_it(self):
        self.store.set_keyword("rain")
        await self.sign_in()
        self.search.assert_not_called()
        self.play.signed_in = self.shell.state.dlsite_signed_in = False
        self.store.search_words("sea")
        await self.settle()
        self.go("tv")
        self.go("dlsite")
        await self.sign_in()
        self.search.assert_not_called()


if __name__ == "__main__":
    unittest.main()
