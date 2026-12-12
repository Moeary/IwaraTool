"""The Hanime1 home feed. Chart and category changes do not replace a user's last search."""
from __future__ import annotations

import flet as ft

from ....core import hanime1
from ....i18n import tr
from ....presentation.search.hanime import genre_label
from ....presentation.search.options import sort_choices
from ... import layout, routes
from ...components.cover_size import PerRowMenu
from ...components.hanime_account import mine_buttons
from ...components.page_frame import PageFrame
from ...icons import AppIcon
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Space
from ..search.results import Results, SelectionBar

@ft.component
def HanimeHome():
    shell = use_shell()
    store = shell.hanime_home
    state = store.state
    subscribe(state)
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT
    palette = palette_for(shell.page)

    def first_visit():
        if not state.searched and not state.loading:
            store.show_chart(state.sort, state.genre)
        else:
            shell.page.run_task(store.refresh_statuses)

    ft.use_effect(first_visit, [])
    tabs = ft.Row(spacing=Space.XS, scroll=ft.ScrollMode.AUTO, controls=[
        ft.Container(
            border_radius=Radius.FULL, padding=ft.Padding.symmetric(vertical=Space.SM, horizontal=Space.MD),
            bgcolor=palette.primary if state.sort == key else None, ink=True,
            content=ft.Text(title, style=text_style(TYPE.label,
                            color=palette.on_primary if state.sort == key else palette.on_surface_variant)),
            on_click=lambda _e, key=key: store.show_chart(key, state.genre))
        for title, key in sort_choices(hanime1.SOURCE, "videos", "") if key in hanime1.CHARTS
    ])
    genres = ft.Row(spacing=Space.SM, run_spacing=Space.XS, wrap=not compact,
                    scroll=ft.ScrollMode.AUTO if compact else None, controls=[
        ft.Chip(label=genre_label(genre), selected=state.genre == genre, show_checkmark=False,
                on_select=lambda _e, genre=genre: store.show_chart(state.sort, genre))
        for genre in ("", *hanime1.GENRES)
    ])

    def refine(_e):
        shell.open(routes.route(routes.CATEGORIES, "home"))

    actions = [
        *mine_buttons(shell, compact=compact or shell.state.layout.content_width < 820),
        *([] if compact else [ft.OutlinedButton(content=tr("Browse tags", "按标签筛选", "タグで絞り込む"),
                                                 icon=AppIcon.TAG, on_click=refine)]),
        *([] if compact else [PerRowMenu(shell.state.layout.body_width(layout.MAX_WIDTH_GRID), key="per-row")]),
        ft.IconButton(icon=AppIcon.REFRESH, tooltip=tr("Refresh", "刷新", "更新"), disabled=state.loading,
                      on_click=lambda _e: store.show_chart(state.sort, state.genre)),
    ]
    error = store.notice_text()
    controls = [tabs, genres]
    if error:
        controls.append(ft.Text(error, style=text_style(TYPE.body, color=palette.danger.fg)))
    if state.selecting:
        controls.append(SelectionBar(home=True))
    if state.loading and store.cards:
        controls.append(ft.ProgressBar())
    controls.append(Results(home=True, key="hanime-home"))
    return PageFrame(title="Hanime1", actions=actions,
                     body=ft.Column(expand=True, spacing=Space.SM, controls=controls))
