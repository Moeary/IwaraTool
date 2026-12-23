"""Turning sites on and off, what the overview says about each, and the pages of a site that is off."""
from __future__ import annotations

import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.config import app_config
from app.core import asmr, dlsite, hanime1, mediaserver, providers
from app.i18n import pinned_language

HAS_FLET = importlib.util.find_spec("flet") is not None
OFF = dict(hanime1_enabled=False, asmr_enabled=False, dlsite_enabled=False, jellyfin_enabled=False,
           emby_enabled=False, jellyfin_server="", emby_server="", site_order="", sites_hidden="",
           search_default_source="iwara")


def session(**values):
    state = SimpleNamespace(busy=False, error="", remembered=False)
    return SimpleNamespace(**{"signed_in": False, "saved_login": False, "state": state, "restore": AsyncMock(),
                              "sign_out": AsyncMock(), "close": Mock(), "turned_off": Mock(),
                              "server_changed": Mock()} | values)


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class SwitchCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.ui.site_stores import SiteStores
        from app.ui.stores.app_state import AppState

        self.enterContext(patch.dict(app_config.__dict__))
        self.enterContext(patch.multiple(type(app_config), **OFF))
        for module in (asmr, dlsite, hanime1, mediaserver):
            self.enterContext(patch.object(module, "available", return_value=True))
        self.enterContext(patch("app.presentation.preferences.current_site", return_value="tv"))
        self.confirm = self.enterContext(patch("app.ui.services.site_switches.confirm", new=AsyncMock(return_value=True)))
        shell = self.shell = SiteStores()
        shell.state = AppState()
        shell.page = Mock()
        shell.hanime_account, shell.asmr_account, shell.dlsite_account = session(), session(), session()
        shell.media_accounts = {kind: session() for kind in providers.MEDIA_SERVERS}
        shell.asmr_home, shell.works, shell.audio = Mock(), Mock(), Mock()
        shell.stop_mini = Mock()
        self.went = []

        def set_site(key):
            site = providers.BROWSE_SITES[key]
            self.went.append(key)
            shell.state.provider = site.provider
            if not site.opt_in:
                shell.state.site = key

        def disable_hanime():
            if shell.state.hanime:
                set_site(providers.first("tv").key)

        shell.set_site, shell.disable_hanime = set_site, Mock(side_effect=disable_hanime)

    def site(self, key):
        return providers.BROWSE_SITES[key]

    async def turn(self, key, on):
        from app.ui.services.site_switches import turn

        return await turn(self.shell, self.site(key), on)


class TurnTests(SwitchCase):
    async def test_a_site_turned_on_joins_the_menu_without_being_opened(self):
        self.assertTrue(await self.turn("asmr", True))
        self.assertEqual([site.key for site in providers.listed()], ["tv", "ai", "asmr"])
        self.assertEqual((self.went, self.shell.state.provider, self.shell.state.sites_revision), ([], "iwara", 1))
        self.shell.page.run_task.assert_called_once_with(self.shell.asmr_account.restore)  # a kept sign-in is back

    async def test_a_media_server_needs_its_address_first(self):
        from app.ui.services.site_switches import set_server

        self.assertFalse(await self.turn("emby", True))
        self.assertFalse(app_config.emby_enabled)
        set_server(self.shell, "emby", "https://emby.example")
        self.assertTrue(self.site("emby").listed())  # the first address turns it on
        await self.turn("emby", False)
        set_server(self.shell, "emby", "https://other.example")
        self.assertFalse(self.site("emby").listed())  # another one leaves the choice alone
        self.assertEqual(self.shell.media_accounts["emby"].server_changed.call_count, 2)
        await self.turn("emby", True)
        self.shell.set_site("emby")
        set_server(self.shell, "emby", "")
        self.assertEqual((self.shell.state.provider, app_config.emby_enabled), ("iwara", True))

    async def test_turning_off_the_site_on_screen_leads_to_the_top_of_the_menu(self):
        app_config.site_order = "dlsite,asmr"
        await self.turn("asmr", True)
        await self.turn("dlsite", True)
        self.shell.set_site("asmr")
        self.shell.state.mini = {"video_id": "asmr-12"}
        self.assertTrue(await self.turn("asmr", False))
        self.assertEqual(self.shell.state.provider, "dlsite")
        self.shell.stop_mini.assert_called_once_with()
        self.shell.audio.stop_online.assert_called_once_with("asmr")
        self.shell.asmr_account.close.assert_called_once_with()
        self.confirm.assert_not_called()

    async def test_hanime1_signs_out_and_only_moves_when_it_is_on_screen(self):
        await self.turn("hanime1", True)
        await self.turn("asmr", True)
        self.shell.set_site("asmr")
        self.shell.hanime_account.saved_login = True
        self.confirm.return_value = False
        self.assertFalse(await self.turn("hanime1", False))  # thought better of it
        self.assertTrue(self.site("hanime1").listed())
        self.shell.hanime_account.sign_out.assert_not_called()
        self.confirm.return_value = True
        app_config.search_default_source = "hanime1"
        with patch("app.presentation.settings.values.set_search_source") as source:
            self.assertTrue(await self.turn("hanime1", False))
        source.assert_called_once_with("iwara")
        self.shell.hanime_account.sign_out.assert_awaited_once()
        self.assertEqual((self.shell.state.provider, self.went), ("asmr", ["asmr"]))

    async def test_dlsite_asks_only_when_the_sign_in_would_be_lost(self):
        await self.turn("dlsite", True)
        account = self.shell.dlsite_account
        account.signed_in = account.state.remembered = True
        self.assertTrue(await self.turn("dlsite", False))
        self.confirm.assert_not_called()
        account.turned_off.assert_called_once_with()
        await self.turn("dlsite", True)
        account.state.remembered, self.confirm.return_value = False, False
        self.assertFalse(await self.turn("dlsite", False))
        self.assertTrue(app_config.dlsite_enabled)

    async def test_an_iwara_host_can_leave_the_menu_but_not_the_last_site(self):
        self.assertTrue(await self.turn("tv", False))
        self.assertEqual((self.went, app_config.sites_hidden), (["ai"], "tv"))
        self.assertFalse(await self.turn("ai", False))  # it is all there is
        await self.turn("asmr", True)
        self.assertTrue(await self.turn("ai", False))
        self.assertEqual([site.key for site in providers.listed()], ["asmr"])
        self.assertEqual(self.shell.state.provider, "asmr")
        await self.turn("asmr", False)  # the last one of all: Iwara is back
        self.assertTrue(self.site("tv").listed())
        self.assertEqual(self.shell.state.browse_site.key, "tv")


class OverviewTests(SwitchCase):
    def line(self, key):
        from app.ui.pages.settings.site_list import state_of

        with pinned_language("en"):
            return state_of(self.shell, self.site(key))

    def test_the_app_opens_on_a_site_of_the_menu(self):
        from app.ui.browsing import startup_site

        self.enterContext(patch("app.presentation.preferences.current_site", return_value="ai"))
        use = self.enterContext(patch("app.presentation.preferences.set_site"))
        self.enterContext(patch.object(type(app_config), "get_ui_value", return_value="iwara"))
        self.assertEqual(startup_site().key, "ai")
        use.assert_not_called()
        app_config.sites_hidden = "ai"  # a pasted link led there before the app was closed
        self.assertEqual(startup_site().key, "tv")
        use.assert_called_once_with("tv")
        app_config.sites_hidden, app_config.asmr_enabled = "tv,ai", True
        self.assertEqual(startup_site().key, "asmr")
        use.assert_called_once_with("tv")

    def test_each_row_says_what_the_site_needs(self):
        from app.ui.pages.settings.site_list import GOOD, WAITING

        self.assertEqual(self.line("hanime1")[1], "")
        self.assertIn("18+", self.line("hanime1")[0])  # off: what it is
        self.assertIn("address", self.line("jellyfin")[0])
        app_config.jellyfin_server, app_config.jellyfin_enabled = "https://jf.example", True
        self.assertEqual(self.line("jellyfin"), ("Sign in to browse it", WAITING))
        self.shell.media_accounts["jellyfin"].saved_login = True
        self.assertEqual(self.line("jellyfin"), ("Sign-in saved", GOOD))
        self.shell.state.server_names = {"jellyfin": "me"}
        self.assertEqual(self.line("jellyfin"), ("Signed in · me", GOOD))
        app_config.dlsite_enabled = True
        self.shell.dlsite_account.state.error = "The session ended"
        self.assertEqual(self.line("dlsite"), ("The session ended", WAITING))
        self.shell.state.dlsite_signed_in = True
        self.assertEqual(self.line("dlsite"), ("Signed in", GOOD))
        self.assertIn("guest", self.line("tv")[0])
        app_config.sites_hidden = "ai"
        self.assertEqual(self.line("ai")[0], "Not in the site menu")

    def test_a_site_can_be_browsed_by_a_guest_or_a_kept_account(self):
        self.assertTrue(self.shell.can_browse(self.site("hanime1")))
        self.assertFalse(self.shell.can_browse(self.site("dlsite")))
        self.shell.dlsite_account.saved_login = True
        self.assertTrue(self.shell.can_browse(self.site("dlsite")))

    def test_the_play_history_asks_about_the_sites_in_use_only(self):
        from app.ui.pages.settings.history import history_sites

        with patch.object(type(app_config), "play_history_off_sites", ""):
            self.assertEqual(history_sites(), ["iwara"])
            app_config.asmr_enabled, app_config.site_order = True, "asmr"
            self.assertEqual(history_sites(), ["iwara", "asmr"])
        with patch.object(type(app_config), "play_history_off_sites", "hanime1"):  # chosen before it was turned off
            self.assertEqual(history_sites(), ["iwara", "asmr", "hanime1"])

    def test_the_page_of_a_site_that_is_off_has_only_its_switch(self):
        from app.presentation.settings import groups
        from app.ui.pages.settings.cards import CARDS
        from app.ui.pages.settings.page import cards_of

        self.assertEqual(cards_of(groups.find("asmr"), desktop=True), ("asmr",))
        self.assertEqual(cards_of(groups.find("emby"), desktop=False), ("emby",))
        self.assertIn("iwara_media", cards_of(groups.find("iwara"), desktop=True))
        app_config.asmr_enabled = True
        self.assertEqual(cards_of(groups.find("asmr"), desktop=True), ("asmr", "asmr_account"))
        self.assertEqual({card for group in groups.groups() for card in group.cards} - set(CARDS), set())

    def test_each_site_has_its_own_row_editor(self):
        from app.ui.pages.settings import page

        with patch.object(page, "HomeRowsPage") as rows, patch.object(page, "MediaHomeRowsPage") as media:
            for parts, browsed in ((["rows", "hanime1"], "iwara"), (["home", "rows"], "hanime1")):
                self.assertIs(page.rows_editor(parts, browsed), rows.return_value)
                self.assertEqual(rows.call_args.args, ("hanime1", ""))
            page.rows_editor(["home", "rows", "edit-2"], "iwara")
            self.assertEqual(rows.call_args.args, ("iwara", "edit-2"))
            page.rows_editor(["rows", "emby"], "iwara")
            self.assertEqual(media.call_args.args, ("emby",))
            for parts in (["rows"], ["rows", "asmr"], ["home"], ["home", "rows"], []):
                self.assertIsNone(page.rows_editor(parts, "asmr"))


if __name__ == "__main__":
    unittest.main()
