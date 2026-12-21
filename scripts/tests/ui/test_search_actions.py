"""Destructive actions and keyboard events in the search dialog."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock, patch

import flet as ft

from app.presentation import shortcuts
from app.ui import routes
from app.ui.components.quick_search import quick_search_button
from app.ui.icons import AppIcon
from scripts.tests.ui.search_fixtures import SearchDialogCase


def saved_action(rows, icon):
    menu = next(row.controls[-1] for row in rows.controls
                if isinstance(row, ft.Row) and isinstance(row.controls[-1], ft.PopupMenuButton))
    return next(item for item in menu.items if item.icon == icon)


class QuickActionTests(SearchDialogCase):
    async def test_rebound_shortcut_yields_to_recording_and_fullscreen_video(self):
        event = SimpleNamespace(key="k", ctrl=not shortcuts.IS_MAC, shift=False, alt=False, meta=shortcuts.IS_MAC)
        with patch.object(shortcuts, "load_overrides", return_value={"focus_search": "Ctrl+Shift+K"}):
            self.shell.shortcuts.refresh()
            tip = quick_search_button(self.shell).tooltip
            self.assertIn(shortcuts.native_text("Ctrl+Shift+K"), tip)
            await self.shell.on_keyboard(event)
            self.assertFalse(self.dialogs)
            event.shift = True
            self.shell.key_capture = Mock()
            await self.shell.on_keyboard(event)
            self.shell.key_capture.assert_called_once_with("Ctrl+Shift+K", "k")
            self.shell.key_capture = None
            self.shell.typing = {"a note"}  # a bookmark's note being edited
            await self.shell.on_keyboard(event)
            self.assertFalse(self.dialogs)
            self.shell.typing = set()
            self.shell._video_fullscreen = True
            await self.shell.on_keyboard(event)
            self.assertFalse(self.dialogs)
            self.shell._video_fullscreen = False
            await self.shell.on_keyboard(event)
            self.assertEqual(self.dialogs[-1].key, "quick-search-dialog")
            self.assertEqual(self.shell.state.path, "/home")

    async def test_save_failure_keeps_the_editor_and_the_same_name_for_retry(self):
        self.shell.select(routes.SEARCH)
        self.store.set_keyword("First")
        _, _, rows = self.popup()
        rows.controls[0].controls[0].on_click(None)
        dialog = self.dialogs[-1]
        field = dialog.content.content.controls[0]
        with patch.object(self.store.presets, "_write", side_effect=OSError("unavailable")):
            await field.on_submit(None)
        self.assertTrue(dialog.open and field.error)
        self.assertFalse(dialog.actions[-1].disabled or field.disabled)
        self.assertFalse(self.store.saved_queries())
        self.assertEqual(field.value, "First")
        await dialog.actions[-1].on_click(None)
        self.assertEqual(self.store.saved_queries()[0].name, "First")
        self.assertFalse(dialog.open)

    async def test_rename_and_replacement_are_separate_and_neither_runs_a_search(self):
        await self.store.presets.save("tv", "Before", self.entry)
        self.shell.select(routes.SEARCH)
        self.store.set_keyword("New conditions")
        _, _, rows = self.popup()
        saved_action(rows, AppIcon.EDIT).on_click(None)
        editor = self.dialogs[-1]
        name = editor.content.content.controls[0]
        self.type_text(name, "After")
        await name.on_submit(None)
        renamed, = self.store.saved_queries()
        self.assertEqual((renamed.name, renamed.entry), ("After", self.entry))
        saved_action(rows, AppIcon.SYNC).on_click(None)
        replacement = self.dialogs[-1]
        await replacement.actions[-1].on_click(None)
        updated, = self.store.saved_queries()
        self.assertEqual(updated.name, "After")
        self.assertEqual(updated.entry, self.store.current_query())
        self.assertFalse(self.tasks)
        self.search.assert_not_called()

    async def test_deletion_requires_confirmation_and_reveals_the_existing_history_row(self):
        self.store.state.history = [self.entry]
        await self.store.presets.save("tv", "Album", self.entry)
        _, _, rows = self.popup()

        def confirm(dialog):
            self.show(dialog)
            dialog.actions[button].on_click(None)

        def dismiss():
            self.dialogs[-1].open = False

        self.shell.page.pop_dialog = dismiss
        self.shell.page.show_dialog = confirm
        for button in (0, 1):
            saved_action(rows, AppIcon.DELETE).on_click(None)
            await self.drain()
            self.assertEqual(len(self.store.saved_queries()), 1 - button)
        self.assertEqual(len(self.store.recent()), 1)
        self.assertEqual(rows.controls[-1].controls[-1].icon, AppIcon.SAVE_SEARCH)
        self.search.assert_not_called()

    async def test_free_queries_honor_automatic_engine_routing_but_saved_queries_keep_their_source(self):
        from app.config import app_config
        from app.presentation.search.history_entries import query_entry

        self.enterContext(patch.object(type(app_config), "search_chinese_via_oreno3d", True))
        self.enterContext(patch("app.presentation.search.options.oreno3d_available", return_value=True))
        self.enterContext(patch("app.ui.services.notify.notice"))
        await self.store.presets.save("tv", "Iwara only", query_entry("tv", "海边", "iwara", "videos", "date"))
        for text, expected in (("天空", "oreno3d"), ("Sky", "iwara"), ("Iwara only", "iwara")):
            _, listener, rows = self.popup()
            self.type_text(listener.content, text)
            if text == "天空":
                self.assertEqual(rows.controls[0].controls[0].tooltip, "Oreno3D")
            listener.content.on_submit(None)
            await self.drain()
            self.assertEqual(self.search.call_args.kwargs["source"], expected)
        self.assertEqual(self.search.call_args.args[0].keyword, "海边")
        self.assertEqual(self.search.call_count, 3)

    async def test_manual_source_and_sites_without_the_index_never_silently_reroute(self):
        from app.config import app_config

        self.enterContext(patch.object(type(app_config), "search_chinese_via_oreno3d", True))
        for available in (False, True):
            with patch("app.presentation.search.options.oreno3d_available", return_value=available):
                if available:
                    self.store.set_source("iwara", auto=False)
                _, listener, _ = self.popup()
                self.type_text(listener.content, "演出")
                listener.content.on_submit(None)
                await self.drain()
                self.assertEqual(self.search.call_args.kwargs["source"], "iwara")
