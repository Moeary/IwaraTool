"""Navigation entries: the primary five, Tools and Settings at the rail's foot, Tools grouping rules,
repair and the upload tools (routes.TOOL_GROUP, maintainer's request 2026-11-26)."""
from __future__ import annotations

import importlib.util
import unittest
import unittest.mock
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

HAS_FLET = importlib.util.find_spec("flet") is not None


class EntryTests(unittest.TestCase):
    def test_desktop_and_phone_entries(self):
        from app.ui import routes

        self.assertEqual(routes.entries(desktop=True), routes.PRIMARY + (routes.TOOLS, routes.SETTINGS))
        self.assertEqual(routes.entries(desktop=False), routes.PRIMARY + (routes.RULES, routes.SETTINGS))
        self.assertEqual(routes.TOOL_GROUP, (routes.RULES, routes.REPAIR, routes.TOOLS))

    def test_the_marked_entry(self):
        from app.ui import routes

        for destination in routes.TOOL_GROUP:
            self.assertEqual(routes.entry_for(destination, desktop=True), routes.TOOLS)
        self.assertEqual(routes.entry_for(routes.RULES, desktop=False), routes.RULES)
        self.assertEqual(routes.entry_for(routes.SEARCH, desktop=True), routes.SEARCH)


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class SelectEntryTests(unittest.TestCase):
    def _shell(self, platform, destination, *, two_pane=True):
        from app.ui.platform.capabilities import capabilities
        from app.ui.shell import Shell

        calls = []
        navigator = SimpleNamespace(switch=lambda d: calls.append(("switch", d)), go_root=lambda d: calls.append(("root", d)))
        shell = SimpleNamespace(
            state=SimpleNamespace(destination=destination, layout=SimpleNamespace(two_pane=two_pane)),
            _last_tool="rules", caps=capabilities(SimpleNamespace(platform=platform)), navigator=navigator,
            select=lambda d: calls.append(("select", d)), open=lambda p: calls.append(("open", p)),
            tools=SimpleNamespace(choose_tool=lambda k: calls.append(("tool", k))),
        )
        shell.open_tool = lambda key: Shell.open_tool(shell, key)
        return shell, calls, lambda entry: Shell.select_entry(shell, entry)

    def test_tools_opens_rules_first_then_the_tool_used_last(self):
        from app.ui import routes

        shell, calls, select_entry = self._shell("macos", routes.HOME)
        select_entry(routes.TOOLS)
        shell.open_tool("covers")
        shell.state.destination = routes.HOME
        select_entry(routes.TOOLS)
        self.assertEqual(calls, [("switch", routes.RULES), ("tool", "covers"), ("switch", routes.TOOLS),
                                 ("tool", "covers"), ("switch", routes.TOOLS)])

    def test_narrow_windows_open_the_tools_list(self):
        from app.ui import routes

        shell, calls, select_entry = self._shell("macos", routes.HOME, two_pane=False)
        select_entry(routes.TOOLS)
        shell.open_tool("compress")
        self.assertEqual(calls, [("select", routes.TOOLS), ("tool", "compress"), ("open", routes.route(routes.TOOLS, "compress"))])

    def test_phones_have_no_repair_and_pass_other_entries(self):
        from app.ui import routes

        shell, calls, select_entry = self._shell("android", routes.HOME)
        shell.open_tool("repair")
        select_entry(routes.RULES)
        self.assertEqual(calls, [("select", routes.RULES)])


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class SecondaryPageTests(unittest.TestCase):
    def test_phone_back_from_settings_returns_where_it_was_opened(self):
        from app.ui import layout, routes
        from app.ui.shell import Shell

        moves = []
        shell = SimpleNamespace(
            state=SimpleNamespace(destination=routes.SEARCH, path="/search", can_back=False, account_open=False,
                                  layout=SimpleNamespace(nav_mode=layout.NAV_BAR)),
            _return_to=routes.HOME, caps=SimpleNamespace(mobile=True), back_steps=[], leave_player=lambda: None,
            audio=SimpleNamespace(state=SimpleNamespace(expanded=False)),
            navigator=SimpleNamespace(back=lambda: False, can_go_back=lambda: False, switch=lambda d: moves.append(d)),
        )
        shell.secondary_page = lambda: Shell.secondary_page(shell)
        self.assertFalse(shell.secondary_page())
        Shell._on_navigated(shell, routes.SETTINGS, "/settings")
        self.assertTrue(shell.secondary_page())
        self.assertTrue(Shell.back(shell))
        self.assertEqual(moves, [routes.SEARCH])
        shell.state.layout.nav_mode = layout.NAV_RAIL  # wide windows keep settings in the rail
        self.assertFalse(shell.secondary_page())


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class BackOrderTests(unittest.TestCase):
    """What the system Back closes before it leaves a page, and what a move or a site choice shows."""

    def setUp(self):
        from app.ui import routes
        from app.ui.navigation import ShellNavigator
        from app.ui.shell import Shell
        from app.ui.stores.app_state import AppState

        self.routes = routes
        self.shell = shell = Shell.__new__(Shell)
        shell.state = AppState()
        shell._return_to = routes.HOME
        shell.back_steps = []
        shell.navigator = ShellNavigator(shell._on_navigated)
        shell.audio = SimpleNamespace(state=SimpleNamespace(expanded=False))
        shell.audio.set_expanded = lambda on: setattr(shell.audio.state, "expanded", on)
        caps = patch.object(Shell, "caps", new_callable=PropertyMock, return_value=SimpleNamespace(mobile=True, desktop=False))
        self.caps = caps.start()
        self.addCleanup(caps.stop)

    def test_the_full_audio_player_closes_before_the_page_or_the_app(self):
        shell = self.shell
        shell.open("/detail/video/asmr-RJ1")
        shell.audio.state.expanded = True
        self.assertTrue(shell.back())
        self.assertEqual((shell.audio.state.expanded, shell.state.path), (False, "/detail/video/asmr-RJ1"))
        self.assertTrue(shell.back())
        self.assertEqual(shell.state.path, "/home")
        shell.audio.state.expanded = True  # opened from the bar on Home
        self.assertTrue(shell.back())
        self.assertFalse(shell.back())

    def test_going_anywhere_uncovers_the_page(self):
        shell = self.shell
        for go in (lambda: shell.open("/settings/about"), lambda: shell.open("/settings/about"),
                   lambda: shell.select(self.routes.SEARCH), lambda: shell.select(self.routes.SEARCH)):
            shell.audio.state.expanded = True
            go()
            self.assertFalse(shell.audio.state.expanded)

    def test_a_selection_closes_first_on_a_phone_only(self):
        shell, closed = self.shell, []

        def close():
            closed.append(True)
            shell.back_steps.remove(close)

        shell.open("/detail/video/a")
        shell.back_steps.append(close)
        self.assertTrue(shell.back())
        self.assertEqual((closed, shell.state.path), ([True], "/detail/video/a"))
        shell.back_steps.append(close)
        self.caps.return_value = SimpleNamespace(mobile=False, desktop=True)
        self.assertTrue(shell.back())
        self.assertEqual((closed, shell.state.path), ([True], "/home"))

    def test_a_site_picked_on_a_shared_page_shows_its_home(self):
        shell = self.shell
        shell.set_site = lambda key: setattr(shell.state, "site", key)
        shell.navigator.switch(self.routes.LIBRARY)
        shell.pick_site("ai")
        self.assertEqual((shell.state.browse_site.key, shell.state.destination), ("ai", self.routes.HOME))
        shell.navigator.switch(self.routes.SEARCH)
        shell.pick_site("tv")
        self.assertEqual(shell.state.destination, self.routes.SEARCH)  # Search follows the site itself
        shell.set_site = lambda key: None  # refused
        shell.navigator.switch(self.routes.DOWNLOADS)
        shell.pick_site("ai")
        self.assertEqual(shell.state.destination, self.routes.DOWNLOADS)


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class SiteMenuTests(unittest.TestCase):
    def test_the_menu_lists_the_sites_in_use_and_leads_to_the_others(self):
        import flet as ft

        from app.config import app_config
        from app.core import asmr
        from app.ui.components.site_switcher import _menu
        from app.ui.stores.app_state import AppState

        off = dict.fromkeys(("hanime1_enabled", "dlsite_enabled", "jellyfin_enabled", "emby_enabled"), False)
        self.enterContext(patch.dict(app_config.__dict__))
        self.enterContext(patch.multiple(type(app_config), **off, asmr_enabled=True, site_order="asmr", sites_hidden="ai"))
        self.enterContext(patch.object(asmr, "available", return_value=True))
        picked, opened = [], []
        shell = SimpleNamespace(state=AppState(), open=opened.append)

        def keys(menu):
            self.assertFalse([item for item in menu if isinstance(item, ft.SubmenuButton)])
            return [item.key for item in menu if item.key]

        menu = _menu(shell, picked.append)
        ratings = ["rating-all", "rating-general", "rating-ecchi"]
        self.assertEqual(keys(menu), ["site-asmr", "site-tv", "manage-sites", *ratings])
        next(item for item in menu if item.key == "site-asmr").on_click(None)
        next(item for item in menu if item.key == "manage-sites").on_click(None)
        self.assertEqual((picked, opened), (["asmr"], ["/settings/sites"]))
        shell.state.site = "ai"  # on screen through a link, though left out of the menu
        self.assertEqual(keys(_menu(shell, picked.append))[:3], ["site-asmr", "site-tv", "site-ai"])


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class RailDragTests(unittest.TestCase):
    def test_drag_widens_then_collapses_and_saves(self):
        from app.ui import layout, window
        from app.ui.shell import Shell
        from app.ui.tokens import Size

        saved = {}
        config = SimpleNamespace(set_ui_value=lambda k, v: saved.__setitem__(k, v))
        shell = SimpleNamespace(state=SimpleNamespace(layout=layout.LayoutState(1000, 800, "macos")), _rail_reach=None)
        with unittest.mock.patch.object(window, "app_config", config):
            Shell.drag_rail(shell, 200)  # the labelled rail's width + 200
            self.assertEqual(shell.state.layout.nav_mode, layout.NAV_RAIL_EXTENDED)
            self.assertEqual(shell.state.layout.nav_width, Size.NAV_RAIL + 200)
            Shell.drag_rail(shell, -200)  # back: the labelled rail
            self.assertEqual(shell.state.layout.nav_mode, layout.NAV_RAIL)
            Shell.end_rail_drag(shell)
        self.assertFalse(saved[window.RAIL_EXTENDED_KEY])
        self.assertEqual(saved[window.RAIL_WIDTH_KEY], Size.NAV_RAIL + 200)
        self.assertIsNone(shell._rail_reach)


if __name__ == "__main__":
    unittest.main()
