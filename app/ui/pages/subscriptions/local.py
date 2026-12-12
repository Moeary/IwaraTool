"""Public works from one selected creator and videos saved without a site account."""
from __future__ import annotations

import flet as ft

from ....core.hanime1 import client
from ....core.rating import RATING_ALL, rating_label
from ....i18n import tr
from ... import routes
from ...components import bookmarks
from ...components.bookmarks import CREATORS, SAVED
from ...components.page_frame import PageFrame
from ...icons import AppIcon, StateIcon
from ...stores.app_state import subscribe, use_shell
from ..collection import CollectionVideos, centered, page_actions
from .choices import creator_layout, list_tabs


def _empty(shell, tab):
    local = shell.bookmarks.current
    label = bookmarks.list_title(local, tab)
    if tab == SAVED:
        message = tr("Tap the bookmark on a video to keep it here.", "在视频详情点书签图标，就能在这里找到它。",
                     "動画詳細のブックマークを押すと、ここに表示されます。")
    else:
        message = tr(f"Choose “{label}” next to a creator to see their public videos here.",
                     f"在作者旁点「{label}」，就能在这里查看该作者的公开作品。",
                     f"作者の横の「{label}」を押すと、公開作品がここに表示されます。")
    if not local.persistent:
        message += "\n" + tr("These lists last only for this session.", "列表仅在本次会话中保留。",
                             "リストは今回のセッション中のみ有効です。")
    return centered(StateIcon.SAVED.rest if tab == SAVED else StateIcon.SUBSCRIBE.rest, message,
                    ft.OutlinedButton(content=tr("Browse videos", "浏览视频", "動画を探す"), icon=AppIcon.SEARCH,
                                      on_click=lambda _e: shell.open(routes.route(routes.SEARCH))))


@ft.component
def LocalLists(tab: str):
    shell = use_shell()
    local = shell.bookmarks.current
    state = local.state
    subscribe(state)

    def prepare():
        if not shell.state.hanime:
            shell.page.run_task(local.prepare, True)

    ft.use_effect(prepare, [local])
    index = state.index
    if not shell.state.hanime:
        tab = SAVED
    elif tab not in (SAVED, CREATORS):
        only_videos = index and index.videos and not index.creators
        tab = SAVED if tab in ("saves", "playlists") or only_videos else CREATORS
    if shell.state.hanime:
        tabs = list_tabs(shell, tab, {key: bookmarks.list_title(local, key) for key in (CREATORS, SAVED)})
        title = routes.label(routes.SUBSCRIPTIONS)
        if shell.state.layout.content_width < 460:
            title = routes.short_label(routes.SUBSCRIPTIONS)
    else:
        tabs = None
        title = bookmarks.list_title(local, SAVED)
    if state.error:
        body = centered(AppIcon.REFRESH, state.error, ft.OutlinedButton(
            content=tr("Retry", "重试", "再試行"), on_click=lambda _e: shell.page.run_task(local.prepare, True)))
    elif index is None:
        body = ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
    elif (index.videos if tab == SAVED else index.creators):
        return LocalFeed(local, title, tabs, tab, key=f"local:{local.records.site.key}:{tab}")
    else:
        body = _empty(shell, tab)
    return PageFrame(title=title, below=tabs, body=body)


@ft.component
def LocalFeed(local, title, tabs, tab: str):
    shell = use_shell()
    subscribe(local.state)
    saved = tab == SAVED
    store = local.saved if saved else local.creator
    subscribe(store.state)
    view = shell.state.layout
    selected = "" if saved else local.state.selected

    def visit():
        if saved:
            shell.page.run_task(local.visit_saved)
        else:
            shell.page.run_task(local.visit_creator, selected, client.creator_videos)

    # The root route can show saved videos without a /bookmarks suffix. Refresh
    # the mounted grid on Undo, even if another card kept the grid mounted.
    dependency = local.state.index.videos if saved else selected
    ft.use_effect(visit, [local.saved_key if saved else local.records.site.key, dependency])
    if not local.active:
        return ft.Container()
    actions = page_actions(shell, store, split=not saved and view.two_pane)
    if saved:
        site = local.records.site
        empty = tr("No saved videos.", "暂无收藏。", "保存した動画はありません。")
        caption = site.label
        if not site.fixed_rating and shell.state.rating != RATING_ALL:
            label = rating_label(shell.state.rating)
            caption += f" · {label}"
            empty = tr(f"No saved videos match {label}.", f"没有符合 {label} 分级的收藏。", f"{label} に一致する保存動画はありません。")
        # Never render the previous rating while a new visit is being scheduled.
        body = (CollectionVideos(store, "subscription", empty, caption) if store.key == local.saved_key
                else ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing()))
    else:
        def select(name):
            if name in local.state.index.creators:
                local.state.selected = name

        def videos(width=None):
            if store.key[2:] != (selected,):
                return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
            empty = tr("No public videos matched this creator name.", "没有找到署名与该作者一致的公开作品。",
                       "この作者名に一致する公開作品がありません。")
            return CollectionVideos(store, "subscription", empty, width=width)

        remove = ft.IconButton(
            icon=AppIcon.CLOSE, disabled=local.state.writing,
            tooltip=tr(f"Unfollow {selected}", f"取消关注 {selected}", f"{selected} のフォローを解除"),
            on_click=lambda _e: shell.page.run_task(bookmarks.change, local, selected, False))
        choices = [(name, name) for name in local.state.index.creators]
        body = creator_layout(view, choices, selected, select, videos, remove)
    return PageFrame(title=title, actions=actions, below=tabs, body=body)
