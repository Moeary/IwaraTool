"""Customize Home on a Jellyfin / Emby server (``/settings/rows/jellyfin``, ``/settings/rows/emby``).

The built-in rows can be hidden and moved; a library row (one library's items, newest, random…)
can be added for any library, so a favorite library can sit on top; and the libraries themselves
are ordered or left out, which the "Libraries" row and the "Recently added" tabs follow.
"""
from __future__ import annotations

from dataclasses import replace

import flet as ft

from ....core import mediaserver
from ....core.mediaserver import browse
from ....core.mediaserver import home_layout as hl
from ....i18n import tr
from ....presentation.home import layout as rows_rules
from ... import layout
from ...components.media_library_picker import open_library_picker
from ...components.page_frame import PageFrame
from ...icons import AppIcon, NavIcon, StateIcon
from ...services.dialogs import confirm
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from .common import rows_title
from .rows import dropdown, hint


def _ordered(draft: hl.HomeLayout, libraries: tuple[tuple[str, str], ...]) -> list[tuple[str, str]]:
    """Every library, hidden ones included, in the draft's order."""
    place = {ident: n for n, ident in enumerate(draft.order)}
    return sorted(libraries, key=lambda entry: place.get(entry[0], len(place)))


@ft.component
def MediaHomeRowsPage(kind: str):
    shell = use_shell()
    page = shell.page
    palette = palette_for(page)
    texts = rows_rules.list_texts()
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT
    store, session = shell.media_homes[kind], shell.media_accounts[kind]
    subscribe(store.view)
    subscribe(session.state)
    draft, set_draft = ft.use_state(lambda: hl.load(kind))
    dirty = draft.to_json() != hl.load(kind).to_json()
    libraries = store.libraries
    names = dict(libraries)

    def load_libraries() -> None:
        if not store.libraries:
            store.run(store.read_libraries)

    ft.use_effect(load_libraries, [])

    def set_rows(rows) -> None:
        set_draft(replace(draft, rows=tuple(rows)))

    def add_row(ident: str) -> None:
        if ident:
            set_rows([*draft.rows, hl.library_row(ident, names.get(ident, ""))])

    def pick_library(_e) -> None:
        open_library_picker(shell, libraries, "", add_row, include_every=False,
                            title=tr("Add a library row", "添加媒体库栏目", "ライブラリの欄を追加"))

    async def reset() -> None:
        title, question = rows_rules.reset_question()
        if await confirm(page, title, question, confirm_label=texts["reset"]):
            set_draft(hl.HomeLayout())

    def save(_e) -> None:
        from ....signal_bus import signal_bus

        hl.save(kind, draft)
        signal_bus.home_layout_changed.emit()
        shell.back()

    def card(content: ft.Control) -> ft.Control:
        return ft.Container(bgcolor=palette.card, border_radius=Radius.CONTROL, content=content,
                            padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=Space.XS))

    def arrows(key: str, index: int, count: int, on_move) -> list[ft.Control]:
        return [
            ft.IconButton(key=f"{key}-up", icon=StateIcon.EXPAND.active, tooltip=texts["up"], disabled=index == 0,
                          on_click=lambda _e: on_move(index, -1)),
            ft.IconButton(key=f"{key}-down", icon=StateIcon.EXPAND.rest, tooltip=texts["down"],
                          disabled=index == count - 1, on_click=lambda _e: on_move(index, 1)),
        ]

    def row_view(index: int, row: hl.RowSpec) -> ft.Control:
        checkbox = ft.Checkbox(value=row.enabled, on_change=lambda e: set_draft(
            hl.with_row(draft, index, replace(row, enabled=bool(e.control.value)))))
        missing = row.what == hl.LIBRARY and libraries and row.library not in names
        summary = (tr("Built-in row", "内置栏目", "標準の欄") if row.built_in
                   else tr("This library is no longer on the server", "服务器上已没有这个媒体库", "このライブラリはもうありません")
                   if missing else tr("A library's items", "某个媒体库的内容", "ライブラリの項目"))
        info = ft.Column(spacing=0, expand=True, controls=[
            ft.Text(row.display_title(names), style=text_style(TYPE.label), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text(summary, style=text_style(TYPE.meta, color=palette.danger.fg if missing else palette.on_surface_variant),
                    max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
        ])
        tools: list[ft.Control] = []
        if not row.built_in:
            tools.append(dropdown(row.sort, [(sort, browse.sort_label(sort)) for sort in hl.ROW_SORTS],
                                  lambda value: set_draft(hl.with_row(draft, index, replace(row, sort=value))),
                                  width=150))
        tools += arrows(f"row-{row.id}", index, len(draft.rows),
                        lambda i, step: set_rows(hl.move(draft.rows, i, step)))
        if not row.built_in:
            tools.append(ft.IconButton(icon=AppIcon.DELETE, tooltip=texts["remove"],
                                       on_click=lambda _e: set_rows(r for n, r in enumerate(draft.rows) if n != index)))
        if compact:
            return card(ft.Column(spacing=0, controls=[
                ft.Row(spacing=Space.XS, controls=[checkbox, info]),
                ft.Row(alignment=ft.MainAxisAlignment.END, wrap=True, controls=tools),
            ]))
        return card(ft.Row(spacing=Space.XS, controls=[checkbox, info, *tools]))

    ordered = _ordered(draft, libraries)

    def move_library(index: int, step: int) -> None:
        ids = tuple(ident for ident, _name in ordered)
        set_draft(replace(draft, order=hl.move(ids, index, step)))

    def show_library(ident: str, on: bool) -> None:
        hidden = tuple(h for h in draft.hidden if h != ident) if on else (*draft.hidden, ident)
        set_draft(replace(draft, hidden=hidden))

    def library_view(index: int, ident: str, name: str) -> ft.Control:
        return card(ft.Row(spacing=Space.XS, controls=[
            ft.Checkbox(value=ident not in draft.hidden, on_change=lambda e: show_library(ident, bool(e.control.value))),
            ft.Icon(NavIcon.LIBRARY.rest, size=Size.ICON_SM, color=palette.on_surface_variant),
            ft.Text(name, style=text_style(TYPE.label), expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            *arrows(f"lib-{ident}", index, len(ordered), move_library),
        ]))

    heading = lambda text: ft.Text(text, style=text_style(TYPE.subtitle))  # noqa: E731
    controls: list[ft.Control] = [
        heading(tr("Rows", "栏目", "欄")),
        hint(page, tr("Tick the rows to show and move them into the order you like. A library row shows one "
                      "library's items in the order chosen (newest, random…), so a library you use most can come first.",
                      "勾选要显示的栏目并调整顺序。“媒体库栏目”显示某个库的内容（最近添加、随机等），"
                      "常看的库可以放在最上面。",
                      "表示する欄を選び、順序を調整します。ライブラリの欄は 1 つのライブラリの項目を選んだ順（新しい順・ランダムなど）で表示します。")),
        *[row_view(n, row) for n, row in enumerate(draft.rows)],
        ft.Row(wrap=True, spacing=Space.SM, controls=[
            ft.OutlinedButton(content=tr("Add a library row", "添加媒体库栏目", "ライブラリの欄を追加"), icon=AppIcon.ADD,
                              disabled=not libraries or sum(not r.built_in for r in draft.rows) >= hl.MAX_ROWS,
                              on_click=pick_library),
        ]),
        ft.Container(height=Space.SM),
        heading(tr("Libraries", "媒体库", "ライブラリ")),
        hint(page, tr(f"The Libraries row and the Recently added tabs (the first {hl.LATEST_TABS}) follow this order; "
                      "untick a library to leave it off Home.",
                      f"首页的“媒体库”一栏和“最近添加”的标签（前 {hl.LATEST_TABS} 个）按此顺序排列；取消勾选即不在首页显示。",
                      f"「ライブラリ」欄と「最近追加」のタブ（先頭 {hl.LATEST_TABS} 件）はこの順です。チェックを外すとホームに表示しません。")),
    ]
    if ordered:
        controls += [library_view(n, ident, name) for n, (ident, name) in enumerate(ordered)]
    elif session.signed_in or session.state.busy:
        controls.append(hint(page, tr("Reading the libraries…", "正在读取媒体库…", "ライブラリを読み込み中…")))
    else:
        controls.append(hint(page, session.state.error or tr(
            f"Sign in to {mediaserver.label(kind)} to arrange its libraries.",
            f"登录 {mediaserver.label(kind)} 后才能排列媒体库。",
            f"ライブラリを並べるには {mediaserver.label(kind)} へのログインが必要です。")))
    controls += [
        ft.Row(controls=[ft.TextButton(content=texts["reset"], on_click=lambda _e: page.run_task(reset))]),
        ft.Container(height=Size.TOUCH_TARGET),
    ]
    title = rows_title(shell, mediaserver.label(kind))
    if compact:
        actions = [ft.IconButton(icon=AppIcon.SAVE, tooltip=texts["save"], disabled=not dirty, on_click=save)]
    else:
        actions = [ft.FilledButton(content=texts["save"], icon=AppIcon.SAVE, disabled=not dirty, on_click=save)]
    return PageFrame(title=title, body=ft.ListView(expand=True, controls=[ft.Column(spacing=Space.MD, controls=controls)]),
                     actions=actions, max_width=layout.MAX_WIDTH_FORM)
