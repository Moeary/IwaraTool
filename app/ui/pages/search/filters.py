"""Direct choices fit wide search pages. Short windows use compact controls."""
from __future__ import annotations

import flet as ft

from ....core import hanime1
from ....core.hanime1.catalog import Refinements
from ....i18n import tr
from ....presentation.search.hanime import genre_label
from ... import layout
from ...components.cover_size import PerRowMenu
from ...components.site_switcher import site_chip
from ...icons import AppIcon
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from .categories import CategoryDialog, category_title, genre_chips, picker, selected_filters


def compact_filters(view) -> bool:
    return view.width_class == layout.WIDTH_COMPACT or view.height_class == layout.HEIGHT_COMPACT


def option_line(shell, controls: list[ft.Control]) -> ft.Control:
    """The options in one scrolling line where room is short; on a phone after the site they belong to, which
    nothing else on the Search page names."""
    line = ft.Row(spacing=Space.SM, scroll=ft.ScrollMode.AUTO, controls=controls)
    if shell.state.layout.nav_mode != layout.NAV_BAR:
        return line
    return ft.Row(spacing=Space.SM, controls=[site_chip(shell), ft.Container(expand=True, content=line)])


def size_in_options(view) -> bool:
    """Keep the pager and at least one short query visible in narrow desktop panes."""
    return view.width_class != layout.WIDTH_COMPACT and view.body_width() < 560


def sort_controls(shell, choices, selected: str, on_pick) -> list[ft.Control]:
    view = shell.state.layout
    size = [PerRowMenu(view.body_width(), key="per-row")] if size_in_options(view) else []
    if compact_filters(view):
        return [*size, picker(shell, tr("Sort", "排序", "並べ替え"), selected,
                       [(key, label) for label, key in choices], on_pick, icon=AppIcon.SORT)]
    palette = palette_for(shell.page)
    return size + [
        ft.Container(
            key=f"sort-{key}", border_radius=Radius.FULL, ink=True,
            padding=ft.Padding.symmetric(vertical=Space.SM, horizontal=Space.MD),
            bgcolor=palette.primary if selected == key else None,
            content=ft.Text(label, style=text_style(TYPE.label, color=(
                palette.on_primary if selected == key else palette.on_surface_variant))),
            on_click=lambda _e, key=key: on_pick(key),
        ) for label, key in choices
    ]


def apply_hanime(shell, *, genre=None, sort=None, filters=None) -> None:
    """The advanced dialog edits only its own fields, retaining the current keyword and order."""
    store = shell.search
    state = store.state
    if state.source != hanime1.SOURCE or not store.hanime_available():
        return
    store.browse_hanime(
        keyword="" if hanime1.is_site_url(state.keyword) else state.keyword,
        genre=state.genre if genre is None else genre,
        sort=state.sort if sort is None else sort,
        filters=state.hanime if filters is None else filters,
    )


@ft.component
def HanimeOptions():
    shell = use_shell()
    store = shell.search
    state = store.state
    subscribe(state)
    opened, set_opened = ft.use_state(False)
    compact = compact_filters(shell.state.layout)
    orders = sort_controls(shell, store.sort_choices(), state.sort, lambda key: apply_hanime(shell, sort=key))
    count = len(state.hanime.tags) + bool(state.hanime.duration) + bool(state.hanime.date)
    label = category_title() if not compact else tr("Filters", "分类筛选", "絞り込み")
    button = ft.Chip(
        key="categories", label=f"{label} · {count}" if count else label,
        selected=bool(count or (compact and state.genre)), show_checkmark=False,
        leading=ft.Icon(AppIcon.TAG, size=Size.ICON_SM), tooltip=category_title(),
        on_click=lambda _e: set_opened(True),
    )
    conditions = selected_filters(state.hanime, lambda f: apply_hanime(shell, filters=f))
    rows = []
    if compact:
        rows.append(option_line(shell, [button, *orders]))
        if state.genre:
            conditions.insert(0, ft.Chip(label=genre_label(state.genre), on_delete=lambda _e: apply_hanime(shell, genre="")))
    else:
        rows.extend([
            ft.Row(spacing=Space.XS, wrap=True, run_spacing=Space.XS, controls=[*orders, button]),
            ft.Row(spacing=Space.SM, wrap=True, run_spacing=Space.XS,
                   controls=genre_chips(state.genre, lambda value: apply_hanime(shell, genre=value))),
        ])
    if conditions:
        rows.append(ft.Row(spacing=Space.XS, controls=[
            ft.Row(expand=True, scroll=ft.ScrollMode.AUTO, spacing=Space.SM, controls=conditions),
            ft.IconButton(icon=AppIcon.FILTER_OFF,
                          tooltip=tr("Clear filters and keep the keyword and order", "清除筛选，保留关键词和排序",
                                     "キーワードと並び順を残して条件をクリア"),
                          on_click=lambda _e: apply_hanime(shell, genre="", filters=Refinements())),
        ]))
    if opened:
        rows.append(CategoryDialog(on_close=lambda: set_opened(False), on_apply=lambda **picks: apply_hanime(shell, **picks)))
    return ft.Column(spacing=Space.SM, controls=rows)
