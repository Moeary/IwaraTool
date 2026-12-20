"""Choosing one Jellyfin / Emby library in a dialog: a server can hold dozens, too many for a row of
chips, so the list scrolls and a search box narrows it."""
from __future__ import annotations

from collections.abc import Callable, Sequence

import flet as ft

from ...i18n import tr
from .. import layout
from ..icons import AppIcon, NavIcon, StateIcon
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space

EVERY = ""  # the "All libraries" entry


def every_label() -> str:
    return tr("All libraries", "全部媒体库", "すべてのライブラリ")


def library_label(libraries: Sequence[tuple[str, str]], selected: str) -> str:
    return dict(libraries).get(selected, every_label()) if selected else every_label()


def library_button(shell, libraries: Sequence[tuple[str, str]], selected: str,
                   on_pick: Callable[[str], None]) -> ft.Control:
    """A chip naming the library searched; it opens the dialog."""
    return ft.Chip(
        label=library_label(libraries, selected),
        leading=ft.Icon(NavIcon.LIBRARY.rest, size=Size.ICON_SM),
        selected=bool(selected), show_checkmark=False,
        tooltip=tr("Choose the library to search", "选择要搜索的媒体库", "検索するライブラリを選ぶ"),
        on_click=lambda _e: open_library_picker(shell, libraries, selected, on_pick),
    )


def open_library_picker(shell, libraries: Sequence[tuple[str, str]], selected: str,
                        on_pick: Callable[[str], None], *, include_every: bool = True,
                        title: str = "") -> None:
    page = shell.page
    palette = palette_for(page)
    compact = shell.state.layout.nav_mode == layout.NAV_BAR
    entries = [*([(EVERY, every_label())] if include_every else []), *libraries]
    rows = ft.Column(spacing=0, tight=True)
    shown = False

    def pick(ident: str) -> None:
        page.pop_dialog()
        on_pick(ident)

    def fill(text: str) -> None:
        words = text.casefold().strip()
        rows.controls = [
            ft.ListTile(
                dense=True,
                leading=ft.Icon(StateIcon.SELECT.pick(ident == selected),
                                color=palette.primary if ident == selected else palette.on_surface_variant),
                title=ft.Text(name, style=text_style(TYPE.label if ident == selected else TYPE.body),
                              max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                selected=ident == selected,
                shape=ft.RoundedRectangleBorder(radius=Radius.CONTROL),
                on_click=lambda _e, ident=ident: pick(ident),
            )
            for ident, name in entries
            if not words or ident == EVERY or words in name.casefold()
        ]
        if shown:
            rows.update()

    search = ft.TextField(dense=True, autofocus=not compact, prefix_icon=AppIcon.SEARCH,
                          hint_text=tr("Find a library", "查找媒体库", "ライブラリを検索"),
                          visible=len(libraries) > 8, on_change=lambda e: fill(e.control.value or ""))
    fill("")
    shown = True
    heading = title or tr("Library", "媒体库", "ライブラリ")
    if compact:
        page.show_dialog(ft.BottomSheet(
            show_drag_handle=True, scrollable=True,
            content=ft.Container(padding=ft.Padding.only(left=Space.LG, right=Space.LG, bottom=Space.LG),
                                 content=ft.Column(tight=True, spacing=Space.SM, scroll=ft.ScrollMode.AUTO,
                                                   horizontal_alignment=ft.CrossAxisAlignment.STRETCH, controls=[
                                     ft.Text(heading, style=text_style(TYPE.section_title_compact)), search, rows])),
        ))
    else:
        height = min(36 * len(entries) + (64 if search.visible else 0), shell.state.layout.usable_height - 240, 520)
        page.show_dialog(ft.AlertDialog(
            title=ft.Text(heading),
            content=ft.Container(width=Size.DIALOG_MAX_WIDTH - 2 * Space.XL, height=max(160, height),
                                 content=ft.Column(spacing=Space.SM, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, controls=[
                                     search, ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, controls=[rows])])),
            actions=[ft.TextButton(content=tr("Cancel", "取消", "キャンセル"), on_click=lambda _e: page.pop_dialog())],
        ))
