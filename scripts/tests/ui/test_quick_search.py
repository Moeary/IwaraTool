"""Exercise the actual Flet callbacks without a client, network, or keyboard focus."""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.config import app_config
from app.core.hanime1.catalog import Refinements
from app.core.search.models import SearchPageResult
from app.core.search.post_filter import PostFilter
from app.presentation.search.history_entries import query_entry
from app.ui import layout, routes
from app.ui.components.quick_search import open_quick_search, quick_search_button
from app.ui.navigation import ShellNavigator
from app.ui.shell import Shell
from app.ui.shortcuts import ShortcutMap
from app.ui.stores.app_state import AppState
from app.ui.stores.search import SearchStore


class QuickSearchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.multiple(type(app_config), search_default_source="iwara",
                                         search_auto_search_enabled=False, hanime1_enabled=True))
        self.enterContext(patch("app.presentation.preferences.current_site", return_value="tv"))
        self.enterContext(patch("app.presentation.preferences.current_rating", return_value="general"))
        self.enterContext(patch("app.presentation.shortcuts.load_overrides", return_value={}))
        self.enterContext(patch.object(ft.BaseControl, "update"))
        self.scroll = self.enterContext(patch.object(ft.Column, "scroll_to", new_callable=AsyncMock))
        self.shell = shell = Shell.__new__(Shell)
        shell.state = AppState()
        shell.navigator = ShellNavigator(shell._on_navigated)
        shell.key_capture = None
        shell.shortcuts = ShortcutMap()
        shell.loop = asyncio.get_running_loop()
        shell._video_fullscreen = False
        shell._video_fullscreen_ended = -10
        self.dialogs = []
        self.tasks = []
        shell.page = SimpleNamespace(
            _dialogs=SimpleNamespace(controls=self.dialogs), show_dialog=self.show,
            run_task=lambda fn, *args: self.tasks.append(asyncio.create_task(fn(*args))),
            theme_mode=ft.ThemeMode.LIGHT, platform_brightness=ft.Brightness.LIGHT)
        self.store = shell.search = SearchStore(shell, Mock(), persistent=False)
        self.search = self.enterContext(patch("app.ui.stores.search.run_search", side_effect=self.result))
        self.entry = query_entry("tv", "clouds", "iwara", "images", "likes", post_filter=PostFilter(min_views=12))

    @staticmethod
    def result(filters, scope, page, **kwargs):
        return SearchPageResult(scope, next_page=None)

    def show(self, dialog):
        dialog.open = True
        self.dialogs.append(dialog)

    async def drain(self):
        while self.tasks:
            await self.tasks.pop(0)

    def popup(self):
        open_quick_search(self.shell)
        return self.dialogs[-1].content.content.controls

    @staticmethod
    def type_text(field, value):
        field.value = value
        field.on_change(None)

    async def test_cancel_preserves_the_draft_and_detail_and_escape_never_navigates_behind_the_dialog(self):
        self.shell.open("/detail/video/abc")
        self.store.set_keyword("Unfinished")
        await self.shell.run_action("focus_search")
        header, listener, _ = self.dialogs[-1].content.content.controls
        self.assertTrue(listener.content.autofocus)
        self.type_text(listener.content, "New")
        await self.shell.run_action("focus_search")
        self.assertEqual(len(self.dialogs), 1)
        await self.shell.on_keyboard(SimpleNamespace(key="Escape", ctrl=False, shift=False, alt=False, meta=False))
        header.controls[-1].on_click(None)
        self.assertFalse(self.dialogs[-1].open)
        self.assertEqual(self.shell.state.path, "/detail/video/abc")
        self.assertEqual(self.store.state.keyword, "Unfinished")
        self.assertFalse(self.tasks)

    async def test_named_search_runs_once_with_current_rating_and_returns_to_original_path(self):
        self.shell.open("/detail/video/abc")
        await self.store.presets.save("tv", "Cloud album", self.entry)
        self.store.state.history = [self.entry]
        _, listener, rows = self.popup()
        self.assertEqual(len([c for c in rows.controls if isinstance(c, ft.Row)]), 1)
        self.type_text(listener.content, "CLOUD album")
        listener.content.on_submit(None)
        await self.drain()
        self.search.assert_called_once()
        filters, scope, page = self.search.call_args.args
        self.assertEqual((filters.keyword, filters.sort, filters.rating, scope, page),
                         ("clouds", "likes", "general", "images", 0))
        self.assertEqual(self.store.state.post_filter, PostFilter(min_views=12))
        self.assertEqual(self.shell.state.path, "/search")
        self.assertTrue(self.shell.back())
        self.assertEqual(self.shell.state.path, "/detail/video/abc")

    async def test_current_filters_can_be_saved_without_submitting_and_duplicate_names_remain_editable(self):
        self.shell.select(routes.SEARCH)
        self.store.state.keyword = "First"
        self.store.set_post_filter(PostFilter(orientation="portrait"))
        await self.store.presets.save("tv", "Taken", self.entry)
        _, _, rows = self.popup()
        current = next(row for row in rows.controls if row.key == "save-current")
        current.controls[0].on_click(None)
        editor = self.dialogs[-1]
        name = editor.content.content.controls[0]
        self.assertEqual(name.value, "First")
        self.type_text(name, " taken ")
        await name.on_submit(None)
        self.assertTrue(name.error)
        self.assertTrue(editor.open)
        self.type_text(name, "Vertical")
        await editor.actions[-1].on_click(None)
        self.assertFalse(editor.open)
        self.assertEqual(self.store.saved_queries()[0].entry["local_orientation"], "portrait")
        self.assertFalse(any(c.key == "save-current" for c in rows.controls))
        self.assertFalse(self.tasks)
        self.search.assert_not_called()

    async def test_compact_button_and_keyboard_selection_replay_a_chart_without_a_keyword(self):
        from app.ui.pages.search import controls

        self.shell.state.layout = layout.LayoutState(360, 700, "android")
        self.shell.state.provider = "hanime1"
        self.shell.state.path = routes.route(routes.SEARCH)
        self.shell.search = self.store = SearchStore(self.shell, Mock(), provider="hanime1", persistent=False)
        filters = Refinements(("One", "Two", "Three", "音樂"), True, "過去 1 週", "10 分鐘 +")
        entry = query_entry("hanime1", "", "hanime1", "videos", "weekly", "MMD", filters)
        await self.store.presets.save("hanime1", "Weekly", entry)
        with patch.object(controls, "use_shell", return_value=self.shell), patch.object(controls, "subscribe"):
            bar = controls.QueryBar.__wrapped__()
        trigger = bar.controls[0].prefix_icon
        self.assertEqual(trigger.key, "quick-search")
        trigger.on_click(None)
        _, listener, _ = self.dialogs[-1].content.content.controls
        self.assertFalse(listener.content.autofocus)
        self.type_text(listener.content, "音乐")
        await listener.on_key_down(SimpleNamespace(key="Arrow Down"))
        self.scroll.assert_awaited_once()
        listener.content.on_submit(None)
        await self.drain()
        self.search.assert_called_once()
        params = self.search.call_args.args[0]
        self.assertEqual((params.keyword, params.sort, params.genre, params.hanime), ("", "weekly", "MMD", filters))

    async def test_supported_links_are_explicit_and_other_urls_never_become_search_terms(self):
        self.shell.open_link = Mock()
        self.store.set_keyword("Draft")
        _, listener, rows = self.popup()
        self.type_text(listener.content, "https://invalid.example/search?q=ignored")
        listener.content.on_submit(None)
        self.assertTrue(self.dialogs[-1].open)
        self.type_text(listener.content, "https://iwara.ai/video/ABC?tracking=ignore")
        listener.content.on_submit(None)
        self.shell.open_link.assert_called_once()
        link = self.shell.open_link.call_args.args[0]
        self.assertEqual((link.site, link.key), ("ai", "ABC"))
        self.assertNotIn("ignore", link.url)
        self.assertEqual(self.store.state.keyword, "Draft")
        self.assertFalse(self.store.state.history)
        self.assertFalse(self.tasks)

    async def test_free_text_begins_a_new_video_query_and_clears_old_filters(self):
        self.shell.state.layout = layout.LayoutState(1440, 900)
        self.store.state.scope = "images"
        self.store.set_post_filter(PostFilter(min_likes=20))
        button = quick_search_button(self.shell)
        self.assertIsInstance(button, ft.TextButton)
        button.on_click(None)
        _, listener, _ = self.dialogs[-1].content.content.controls
        self.type_text(listener.content, "  New sky  ")
        listener.content.on_submit(None)
        listener.content.on_submit(None)
        await self.drain()
        self.search.assert_called_once()
        params, scope, _ = self.search.call_args.args
        self.assertEqual((params.keyword, scope), ("New sky", "videos"))
        self.assertFalse(self.store.post_filter_applies())

    async def test_late_click_after_switch_or_deletion_cannot_revive_a_query(self):
        await self.store.presets.save("tv", "Album", self.entry)
        _, listener, _ = self.popup()
        self.type_text(listener.content, "Album")
        await self.store.presets.remove("tv", self.store.saved_queries()[0])
        listener.content.on_submit(None)
        self.assertFalse(self.tasks)
        self.shell.state.site = "ai"
        self.store.site_key = "ai"
        listener.content.on_submit(None)
        self.assertFalse(self.tasks)
        self.assertEqual(self.shell.state.path, "/home")

    async def test_history_can_be_saved_from_the_manager_and_removed_without_deleting_a_shortcut(self):
        self.store.state.history = [self.entry]
        header, _, _ = self.popup()
        header.controls[-2].on_click(None)
        manager = self.dialogs[-1]
        rows = manager.content.content.controls[-1]
        rows.controls[0].controls[-2].on_click(None)
        name_dialog = self.dialogs[-1]
        await name_dialog.actions[-1].on_click(None)
        self.assertEqual(len(rows.controls[0].controls), 2)
        rows.controls[0].controls[-1].on_click(None)
        await self.drain()
        self.assertFalse(manager.open)
        self.assertFalse(self.store.recent())
        self.assertEqual(self.store.saved_queries()[0].entry, self.entry)
        self.search.assert_not_called()

    async def test_tap_search_again_from_its_root_opens_picker_but_detail_returns_to_results(self):
        from app.ui.components.navigation import bar_items, build_bar

        self.shell.state.layout = layout.LayoutState(360, 700, "android")
        bar = build_bar(self.shell)
        bar.selected_index = bar_items(self.shell).index(routes.SEARCH)
        event = SimpleNamespace(control=bar)
        bar.on_change(event)
        self.assertEqual(self.shell.state.path, "/search")
        self.assertFalse(self.dialogs)
        self.shell.open("/detail/video/abc")
        bar.on_change(event)
        self.assertEqual(self.shell.state.path, "/search")
        self.assertFalse(self.dialogs)
        bar.on_change(event)
        self.assertEqual(self.dialogs[-1].key, "quick-search-dialog")
        self.assertFalse(self.tasks)

    async def test_wide_link_bar_keeps_the_picker_and_saves_only_the_shared_conditions(self):
        from app.ui.pages.search import controls

        self.shell.select(routes.SEARCH)
        self.shell.state.provider = "hanime1"
        self.shell.search = store = SearchStore(self.shell, Mock(), provider="hanime1", persistent=False)
        store.set_keyword("https://hanime1.me/search?genre=MMD&query=Wave&tracking=ignore")
        with patch.object(controls, "use_shell", return_value=self.shell), patch.object(controls, "subscribe"):
            bar = controls.QueryBar.__wrapped__()
        next(c for c in bar.controls if c.key == "quick-search").on_click(None)
        rows = self.dialogs[-1].content.content.controls[-1]
        next(c for c in rows.controls if c.key == "save-current").controls[0].on_click(None)
        await self.dialogs[-1].actions[-1].on_click(None)
        saved, = store.saved_queries()
        self.assertEqual((saved.name, saved.entry.get("genre")), ("Wave", "MMD"))
        self.assertNotIn("tracking", str(saved.entry))
        self.assertFalse(self.tasks)

    async def test_preview_searches_beyond_the_first_six_and_keeps_the_filter_in_the_manager(self):
        from app.ui.components.quick_search import RECENT_PREVIEW

        self.store.state.history = [dict(self.entry, keyword=f"Air {n}") for n in range(100)]
        _, listener, rows = self.popup()
        self.assertEqual(sum(isinstance(c, ft.Row) for c in rows.controls), RECENT_PREVIEW)
        self.type_text(listener.content, "air 99")
        self.assertIn("Air 99", rows.controls[-1].controls[0].tooltip)
        self.type_text(listener.content, "air 9")
        rows.controls[-1].on_click(None)
        field, matches = self.dialogs[-1].content.content.controls
        self.assertTrue(field.visible)
        self.assertEqual(field.value, "air 9")
        self.assertEqual(len(matches.controls), 19)
        self.assertFalse(self.tasks)

    async def test_temporary_keyword_keeps_filters_and_can_return_to_the_picker_without_running(self):
        await self.store.presets.save("tv", "Photos", self.entry)
        header, listener, rows = self.popup()
        field = listener.content
        self.type_text(field, "Pho")

        async def change_keyword():
            menu = next(row.controls[-1] for row in rows.controls
                        if isinstance(row, ft.Row) and isinstance(row.controls[-1], ft.PopupMenuButton))
            action = next(item for item in menu.items if item.key == "reuse-filters")
            with patch.object(ft.TextField, "focus", new_callable=AsyncMock) as focus:
                await action.on_click(None)
                focus.assert_awaited_once()

        await change_keyword()
        self.assertEqual(field.value, "clouds")
        self.assertIsNotNone(field.selection)
        self.type_text(field, "test")
        self.assertIsNone(field.selection)
        self.assertFalse(self.tasks)
        header.controls[0].on_click(None)
        self.assertEqual(field.value, "Pho")
        await change_keyword()
        self.type_text(field, "Ocean")
        field.on_submit(None)
        await self.drain()
        self.search.assert_called_once()
        filters, scope, _ = self.search.call_args.args
        self.assertEqual((filters.keyword, scope, filters.sort), ("Ocean", "images", "likes"))
        self.assertEqual(self.store.state.post_filter.min_views, 12)
        self.assertEqual(self.store.saved_queries()[0].entry["keyword"], "clouds")
