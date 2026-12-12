"""Shared layout for a source list next to its videos and one personal library action."""
from __future__ import annotations

import flet as ft

from ... import layout, routes
from ...components.list_detail import ListDetail


def personal_button(shell, tab: str, title: str, short: str, icon, *, icon_only: bool = False) -> ft.Control:
    def open_list(_e):
        shell.open(routes.route(routes.SUBSCRIPTIONS, tab))

    view = shell.state.layout
    if view.width_class != layout.WIDTH_COMPACT:
        return ft.OutlinedButton(content=title, icon=icon, on_click=open_list)
    if icon_only or view.content_width < 360:
        return ft.IconButton(icon=icon, tooltip=title, on_click=open_list)
    return ft.TextButton(content=short, icon=icon, tooltip=title, on_click=open_list)


def split_view(view, sources: ft.Control, videos, *, default: float = 320) -> ft.Control:
    return ListDetail(
        sources, videos, total_width=view.body_width(layout.MAX_WIDTH_GRID),
        store_key="flet_subscriptions_list_width", default=default, low=240, high=520, key="subscriptions",
    )
