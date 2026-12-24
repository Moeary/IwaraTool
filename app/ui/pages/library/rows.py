"""Library list and table rows, adaptive columns and the sortable table header."""
from __future__ import annotations

import flet as ft

from ....core.sqlite_utils import local_time
from ....presentation.history import library as lib
from ....i18n import tr
from ....presentation.history import library_text
from ...components.cover import Cover
from ...components.video_card import cover_icon
from ...icons import AppIcon, StateIcon
from ...stores.library import LibraryStore
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from .record import (
    badge_for,
    long_press_record,
    open_record,
)

THUMB_W = 96
ROW_H = 64
TABLE_ROW_H = 44
# Table columns after the title: (key, width, right-aligned)
COLUMNS = (("author", 140, False), ("quality", 80, False), ("published", 104, False),
           ("likes", 72, True), ("views", 80, True), ("downloaded", 150, False))

TITLE_MIN = 240
DROP_ORDER = ("quality", "published", "likes", "views", "author")  # first to go when the table is narrow
FIXED_W = 40 + 76 + 2 * Space.SM  # checkbox, state, row padding


def table_columns(width: float) -> tuple:
    """The columns that leave the title at least ``TITLE_MIN`` wide."""
    columns = list(COLUMNS)
    for key in DROP_ORDER:
        used = FIXED_W + sum(w for _k, w, _r in columns) + Space.MD * (len(columns) + 2)
        if width - used >= TITLE_MIN:
            break
        columns = [c for c in columns if c[0] != key]
    return tuple(columns)


# ── list rows (phones) ───────────────────────────────────────────────────────


def _list_row(shell, store: LibraryStore, record: dict, selecting: bool, selected: bool, palette) -> ft.Control:
    page = shell.page
    video_id = str(record.get("video_id", "") or "")
    card = store.card(record)
    badge = badge_for(store, record, page)
    trailing: list[ft.Control] = [badge] if badge else []
    if selecting:
        trailing.append(ft.Icon(StateIcon.SELECT.active if selected else StateIcon.SELECT.rest, size=Size.ICON_LG,
                                color=palette.primary if selected else palette.on_surface_variant))

    def tap(_e) -> None:
        store.toggle(video_id) if selecting else open_record(shell, video_id)

    return ft.Container(
        key=video_id,
        height=ROW_H,
        border_radius=Radius.CONTROL,
        bgcolor=palette.primary_container if selected else None,
        padding=ft.Padding.symmetric(horizontal=Space.XS, vertical=Space.XXS),
        on_click=tap,
        on_long_press=lambda _e: long_press_record(shell, video_id),
        content=ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            Cover(card.cover_kind, card.cover_key, card.cover_url, THUMB_W, card.cover_local, icon=cover_icon(card),
                  progress_id=video_id),
            ft.Column(spacing=0, expand=True, alignment=ft.MainAxisAlignment.CENTER, controls=[
                ft.Text(card.title, style=text_style(TYPE.label), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                ft.Text(lib.record_line(record, show_site=store.show_site),
                        style=text_style(TYPE.meta, color=palette.on_surface_variant),
                        max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ]),
            *trailing,
        ]),
    )


# ── table (wider windows) ────────────────────────────────────────────────────


def table_header(shell, store: LibraryStore, columns: tuple) -> ft.Control:
    palette = palette_for(shell.page)
    state = store.state
    labels = library_text.column_labels()

    def cell(key: str, width: float | None, right: bool = False) -> ft.Control:
        arrow = [ft.Icon(AppIcon.SORT_DESC if state.reverse else AppIcon.SORT_ASC, size=Size.ICON_SM)] if state.sort == key else []
        return ft.Container(
            width=width, expand=width is None, on_click=lambda _e: store.set_sort(key),
            content=ft.Row(spacing=Space.XXS, tight=True,
                           alignment=ft.MainAxisAlignment.END if right else ft.MainAxisAlignment.START,
                           controls=[ft.Text(labels[key], style=text_style(TYPE.meta, color=palette.on_surface_variant),
                                             max_lines=1), *arrow]),
        )

    every = bool(store.visible) and len(state.selected) >= len(store.visible)
    return ft.Container(
        height=TABLE_ROW_H, padding=ft.Padding.symmetric(horizontal=Space.SM),
        border=ft.Border.only(bottom=ft.BorderSide(1, palette.outline_variant)),
        content=ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Checkbox(value=every, on_change=lambda _e: store.clear_selection() if every else store.select_all()),
            cell("state", 76),
            ft.Row(expand=True, spacing=Space.SM, controls=[
                ft.Text(tr("Site", "站点", "サイト"), width=SITE_W,
                        style=text_style(TYPE.meta, color=palette.on_surface_variant)),
                cell("title", None),
            ]) if store.show_site else cell("title", None),
            *[cell(key, width, right) for key, width, right in columns],
        ]),
    )


def _table_row(shell, store: LibraryStore, record: dict, index: int, columns: tuple, selected: bool,
               focused: bool, palette) -> ft.Control:
    page = shell.page
    video_id = str(record.get("video_id", "") or "")
    label, key, detail = store.state_of(record)
    values = {
        "author": str(record.get("author", "") or ""),
        "quality": str(record.get("quality", "") or ""),
        "published": str(record.get("published_at", "") or "")[:10],
        "likes": lib.count_text(record.get("likes")),
        "views": lib.count_text(record.get("views")),
        "downloaded": local_time(record.get("downloaded_at"))[:16],
    }
    badge = badge_for(store, record, page)
    return ft.Container(
        key=video_id,
        height=TABLE_ROW_H,
        padding=ft.Padding.symmetric(horizontal=Space.SM),
        border_radius=Radius.CONTROL,
        bgcolor=palette.primary_container if focused else (palette.field if index % 2 else None),
        on_click=lambda _e: open_record(shell, video_id),
        on_long_press=lambda _e: long_press_record(shell, video_id),
        content=ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Checkbox(value=selected, on_change=lambda _e: store.toggle(video_id)),
            ft.Container(width=76, tooltip=detail, content=badge or ft.Text(label, style=text_style(TYPE.meta))),
            _title_cell(record, store.show_site, palette),
            *[ft.Text(values[key], width=width, style=text_style(TYPE.meta), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                      text_align=ft.TextAlign.RIGHT if right else ft.TextAlign.LEFT)
              for key, width, right in columns],
        ]),
    )


SITE_W = 64  # "iwara.tv", "Hanime1": a muted column of its own keeps the titles aligned


def _title_cell(record, show_site: bool, palette) -> ft.Control:
    title = ft.Text(lib.record_title(record, show_site=False), style=text_style(TYPE.body), expand=True, max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS, tooltip=str(record.get("title", "") or ""))
    if not show_site:
        return title
    site = ft.Text(lib.site_label(lib.record_site(record)), width=SITE_W, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                   style=text_style(TYPE.meta, color=palette.on_surface_variant))
    return ft.Row(expand=True, spacing=Space.SM, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[site, title])


# Rows are memoized components: "load more" (scrolling near the end) and a selection change only build the
# rows whose arguments changed, not every row shown so far (P9: that grew to ~0.9 s at 4 200 rows).
# Language, site labels and the palette also affect the rendered rows.


@ft.component
def _ListRowView(shell, store, record, selecting, selected, palette, language, show_site):
    return _list_row(shell, store, record, selecting, selected, palette)


@ft.component
def _TableRowView(shell, store, record, index, columns, selected, focused, palette, language, show_site):
    return _table_row(shell, store, record, index, columns, selected, focused, palette)


ListRow = ft.memo(_ListRowView)
TableRow = ft.memo(_TableRowView)
