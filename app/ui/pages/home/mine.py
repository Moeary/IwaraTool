"""Hanime1's Watch Later, playlist and followed-creator pages."""
from __future__ import annotations

from collections import Counter
from functools import partial

import flet as ft

from ....core.hanime1.account import Account
from ....i18n import tr
from ... import routes
from ...components.hanime_account import sign_in_actions, sign_in_help, transport_help
from ...components.page_frame import PageFrame
from ...icons import AppIcon, StateIcon
from ...stores.app_state import subscribe, use_shell
from ...tokens import Space
from ..collection import CollectionVideos, centered, page_actions

TABS = ("saves", "playlists", "updates")


def _tabs(shell, tab):
    def choose(e):
        value = next(iter(e.control.selected or ()), tab)
        if value in TABS and value != tab:
            shell.navigator.show(routes.route(routes.HOME, "mine", value))

    labels = (
        tr("Watch later", "稍后观看", "後で見る"),
        tr("Playlists", "播放清单", "再生リスト"),
        tr("Following", "订阅动态", "購読の新着"),
    )
    return ft.Row(spacing=0, controls=[
        ft.SegmentedButton(expand=True, show_selected_icon=False, selected=[tab], on_change=choose,
                           style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=Space.XS)),
                           segments=[ft.Segment(value=key, label=label) for key, label in zip(TABS, labels)]),
    ])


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


def _dropdown(choices, selected: str, select, label: str):
    # A typed filter is not a creator or a playlist ID. Only select actual entries.
    values = dict(choices)
    searchable = len(values) > 8
    totals = Counter(values.values())
    seen = Counter()
    options = []
    for key, name in values.items():
        seen[name] += 1
        text = f"{name} ({seen[name]})" if totals[name] > 1 else name
        options.append(ft.DropdownOption(key=key, text=text))

    def choose(event):
        key = event.control.value
        if key in values:
            select(key)

    if searchable:
        label += " · " + tr("Type to filter", "输入名称筛选", "名前で絞り込み")
    return ft.Container(padding=ft.Padding.only(top=Space.SM), content=ft.Row(controls=[ft.Dropdown(
        expand=True, dense=True, label=label, value=selected,
        enable_filter=searchable, editable=searchable, options=options, on_select=choose,
    )]))


@ft.component
def MineFeed(tab: str, epoch: int):
    shell = use_shell()
    store = shell.hanime_collection
    subscribe(store.state)
    prefix = (epoch, tab)
    # Re-entering from a detail keeps the selected creator, loaded pages and filter.
    selection, select = ft.use_state(store.key[2] if store.key[:2] == prefix else "")
    key = (*prefix, selection)

    def load():
        session = shell.hanime_account
        if session.signed_in and session.state.epoch == epoch:
            shell.page.run_task(store.visit, key, partial(session.call, epoch, Account.feed, tab, selection))

    ft.use_effect(load, [epoch, tab, selection])
    if store.key != key:
        return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
    controls = []
    if tab == "playlists" and store.playlists:
        target = selection if selection in dict(store.playlists) else store.playlists[0][0]
        controls.append(_dropdown(store.playlists, target, select, tr("Playlist", "播放清单", "再生リスト")))
    if tab == "updates" and (store.creators or selection):
        names = list(dict.fromkeys((*store.creators, *([selection] if selection else []))))
        choices = [("", tr("All creators", "全部关注", "すべての作者")), *((name, name) for name in names)]
        if len(names) > 8:
            controls.append(_dropdown(choices, selection, select, tr("Creator", "关注的作者", "フォロー中の作者")))
        else:
            controls.append(ft.Row(scroll=ft.ScrollMode.AUTO, spacing=Space.SM, controls=[
                ft.Chip(label=name, selected=value == selection, show_checkmark=False,
                        on_select=lambda _e, value=value: select(value)) for value, name in choices
            ]))
    controls.append(CollectionVideos(store, "home", _empty(tab, bool(store.playlists))))
    return ft.Column(expand=True, spacing=Space.MD, controls=controls)


@ft.component
def HanimeMine(tab: str):
    shell = use_shell()
    session = shell.hanime_account
    store = shell.hanime_collection
    subscribe(session.state)
    subscribe(store.state)
    tab = tab if tab in TABS else TABS[0]
    title = tr("Saved & following", "收藏与订阅", "保存と購読")
    if shell.state.layout.content_width < 390:
        title = tr("My Hanime1", "收藏与订阅", "保存と購読")
    actions = []
    if session.signed_in:
        actions = page_actions(shell, store)
        body = MineFeed(tab, session.state.epoch, key=f"{session.state.epoch}:{tab}")
    elif session.state.busy:
        body = ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
    elif not session.allowed:
        body = centered(AppIcon.INFO, transport_help())
    else:
        body = centered(StateIcon.SUBSCRIBE.rest if tab == "updates" else AppIcon.PLAYLIST,
                        session.state.error or sign_in_help(),
                        ft.Column(tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                                  controls=sign_in_actions(shell)))
    return PageFrame(title=title, actions=actions, below=_tabs(shell, tab), body=body)
