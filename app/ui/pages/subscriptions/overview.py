"""Shared layout for a source list next to its videos and personal library actions."""
from __future__ import annotations

import flet as ft

from ....i18n import tr
from ....presentation.subscription import text as sub_text
from ... import layout, routes
from ...components import bookmarks
from ...icons import AppIcon, StateIcon
from ...components.list_detail import ListDetail


def personal_button(shell, tab: str, title: str, short: str, icon, *, icon_only: bool = False) -> ft.Control:
    def open_list(_e):
        shell.open(routes.route(routes.SUBSCRIPTIONS, tab))

    view = shell.state.layout
    if icon_only or view.content_width < 360:
        return ft.IconButton(icon=icon, tooltip=title, on_click=open_list)
    if view.width_class != layout.WIDTH_COMPACT and view.body_width() >= 600:
        return ft.OutlinedButton(content=title, icon=icon, on_click=open_list)
    return ft.TextButton(content=short, icon=icon, tooltip=title, on_click=open_list)


def personal_actions(shell) -> list[ft.Control]:
    from ..collection import likes_title

    signed_in = shell.state.logged_in
    compact = signed_in and shell.state.layout.content_width < 480
    label = bookmarks.list_title(shell.bookmarks.current, bookmarks.SAVED)
    actions = [personal_button(shell, bookmarks.SAVED, label, tr("Saved", "收藏", "保存"),
                               StateIcon.SAVED.rest, icon_only=compact)]
    if signed_in:
        actions.append(personal_button(shell, "likes", likes_title(), tr("Likes", "点赞", "いいね"),
                                       StateIcon.LIKE.active, icon_only=compact))
    return actions


def overview_actions(shell, add) -> list[ft.Control]:
    store = shell.subscriptions
    actions = personal_actions(shell)
    items = []
    if shell.state.logged_in:
        items.append(ft.PopupMenuItem(content=sub_text.import_followed_text(), icon=AppIcon.AUTHORS,
                                      on_click=lambda _e: shell.page.run_task(store.import_followed)))
    if store.sources:
        actions.append(add)
        items.append(ft.PopupMenuItem(
            content=tr("Refresh all", "全部刷新", "すべて更新"), icon=AppIcon.REFRESH, disabled=store.state.refreshing,
            on_click=lambda _e: shell.page.run_task(store.refresh, None)))
    if len(items) == 1:
        item = items[0]
        actions.append(ft.IconButton(icon=item.icon, tooltip=item.content, disabled=item.disabled, on_click=item.on_click))
    elif items:
        actions.append(ft.PopupMenuButton(icon=AppIcon.MORE, tooltip=tr("More", "更多", "その他"), items=items))
    return actions


def split_view(view, sources: ft.Control, videos, *, default: float = 320) -> ft.Control:
    return ListDetail(
        sources, videos, total_width=view.body_width(layout.MAX_WIDTH_GRID),
        store_key="flet_subscriptions_list_width", default=default, low=240, high=520, key="subscriptions",
    )
