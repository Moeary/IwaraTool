"""Hanime1's Watch Later, playlist and followed-creator pages."""
from __future__ import annotations

from functools import partial

import flet as ft

from ....core.hanime1.account import Account
from ....i18n import tr
from ... import layout, routes
from ...components import bookmarks
from ...components.page_frame import PageFrame
from ...icons import AppIcon, StateIcon
from ...stores.app_state import subscribe, use_shell
from ...tokens import Space
from ..collection import CollectionVideos, page_actions
from .choices import choice_field, creator_layout, list_tabs
from .overview import personal_button

SAVED_TABS = ("saves", "playlists")


def _empty(tab: str, has_lists: bool) -> str:
    if tab == "playlists" and not has_lists:
        return tr("Create a playlist from Save on a video.", "还没有播放清单，可在视频详情的「收藏」中新建。", "動画の「保存」から再生リストを作成できます。")
    if tab == "updates":
        return tr("No updates yet. Follow a creator on a video page.", "暂无订阅动态，可在视频详情中关注作者。",
                  "新着がありません。動画ページで作者をフォローできます。")
    if tab == "saves":
        return tr("Save a video to Watch later to see it here.", "在视频详情中收藏到「稍后观看」，就能在这里找到它。",
                  "「後で見る」に保存した動画がここに表示されます。")
    return tr("This playlist is empty.", "这个播放清单还没有视频。", "この再生リストは空です。")


@ft.component
def Feed(tab: str, epoch: int):
    shell = use_shell()
    view = shell.state.layout
    store = shell.hanime_feeds[tab]
    subscribe(store.state)
    prefix = (epoch, tab)
    selection, select = ft.use_state(store.key[2] if store.key[:2] == prefix else "")
    key = (*prefix, selection)

    def load():
        session = shell.hanime_account
        if session.signed_in and session.state.epoch == epoch:
            shell.page.run_task(store.visit, key, partial(session.call, epoch, Account.feed, tab, selection))

    ft.use_effect(load, [epoch, tab, selection])

    def videos(width=None):
        if store.key != key:
            return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
        return CollectionVideos(store, "subscription", _empty(tab, bool(store.playlists)), width=width)

    controls = []
    if tab == "playlists" and store.playlists:
        target = selection if selection in dict(store.playlists) else store.playlists[0][0]
        controls.append(choice_field(store.playlists, target, select, tr("Playlist", "播放清单", "再生リスト")))
    if tab == "updates" and (store.creators or selection):
        names = list(dict.fromkeys((*store.creators, *([selection] if selection else []))))
        choices = [("", tr("All creators", "全部关注", "すべての作者")), *((name, name) for name in names)]
        return creator_layout(view, choices, selection, select, videos)
    controls.append(videos())
    return ft.Column(expand=True, spacing=Space.MD, controls=controls)


@ft.component
def HanimeSubscriptions(tab: str):
    shell = use_shell()
    session, local = shell.hanime_account, shell.bookmarks.current
    subscribe(session.state)
    subscribe(local.state)

    def prepare():
        shell.page.run_task(local.prepare, True)

    ft.use_effect(prepare, [session.state.epoch])
    if not session.signed_in or tab in (bookmarks.CREATORS, bookmarks.SAVED):
        from .local import LocalLists

        return LocalLists(tab)
    return AccountLists(tab, session.state.epoch, key=f"account:{session.state.epoch}:{tab}")


@ft.component
def AccountLists(tab: str, epoch: int):
    shell = use_shell()
    local = shell.bookmarks.current
    subscribe(local.state)
    saved = tab in SAVED_TABS
    tab = tab if saved else "updates"
    store = shell.hanime_feeds[tab]
    subscribe(store.state)
    saved_title = tr("Saved", "我的收藏", "保存済み")
    title = saved_title if saved else routes.label(routes.SUBSCRIPTIONS)
    if not saved and shell.state.layout.content_width < 460:
        title = routes.short_label(routes.SUBSCRIPTIONS)
    actions = []
    if not saved:
        index = local.state.index
        has_local = bool(index and (index.creators or index.videos))
        compact = has_local and shell.state.layout.content_width < 480
        if has_local:
            target = bookmarks.SAVED if index.videos else bookmarks.CREATORS
            label = (tr("On device", "本机列表", "端末のリスト") if local.persistent else
                     tr("This session", "本次会话", "今回のリスト"))
            actions.append(personal_button(shell, target, label, label, StateIcon.SAVED.rest, icon_only=compact))
        actions.append(personal_button(shell, "saves", saved_title, tr("Saved", "收藏", "保存"), AppIcon.PLAYLIST,
                                       icon_only=compact))
    split = not saved and shell.state.layout.two_pane and bool(store.creators)
    actions.extend(page_actions(shell, store, split=split))
    tabs = list_tabs(shell, tab, {
        "saves": tr("Watch later", "稍后观看", "後で見る"),
        "playlists": tr("Playlists", "播放清单", "再生リスト"),
    }) if saved else None
    return PageFrame(title=title, actions=actions, below=tabs, body=Feed(tab, epoch, key=f"{epoch}:{tab}"),
                     max_width=layout.MAX_WIDTH_GRID)
