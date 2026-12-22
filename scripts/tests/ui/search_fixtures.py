"""A search shell that schedules only local callbacks against a fake provider."""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.config import app_config
from app.core.search.models import SearchPageResult
from app.core.search.post_filter import PostFilter
from app.presentation.search.history_entries import query_entry
from app.presentation.shortcuts import SCOPE_PLAYER
from app.ui.components.quick_search import open_quick_search
from app.ui.navigation import ShellNavigator
from app.ui.shell import Shell
from app.ui.shortcuts import ShortcutMap
from app.ui.stores.app_state import AppState
from app.ui.stores.search import SearchStore


class SearchDialogCase(unittest.IsolatedAsyncioTestCase):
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
        shell.typing = set()
        shell.shortcuts = ShortcutMap()
        shell.player_keys = ShortcutMap((SCOPE_PLAYER,))
        shell.audio = SimpleNamespace(key_action=lambda _action: False, state=SimpleNamespace(expanded=False))
        shell.back_steps = []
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
