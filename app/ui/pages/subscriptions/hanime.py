"""Hanime1's Watch Later, playlist and followed-creator pages."""
from __future__ import annotations

from collections import Counter
from functools import partial

import flet as ft

from ....core.hanime1.account import Account
from ....i18n import tr
from ... import layout, routes
from ...components.hanime_account import sign_in_actions, sign_in_help, transport_help
from ...components.page_frame import PageFrame
from ...icons import AppIcon, StateIcon
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from ..collection import CollectionVideos, centered, page_actions
from .overview import personal_button, split_view

SAVED_TABS = ("saves", "playlists")


def _tabs(shell, tab):
    def choose(e):
        value = next(iter(e.control.selected or ()), tab)
        if value in SAVED_TABS and value != tab:
            shell.navigator.show(routes.route(routes.SUBSCRIPTIONS, value))

    labels = (
        tr("Watch later", "稍后观看", "後で見る"),
        tr("Playlists", "播放清单", "再生リスト"),
    )
    return ft.Row(spacing=0, controls=[
        ft.SegmentedButton(expand=True, show_selected_icon=False, selected=[tab], on_change=choose,
                           style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=Space.XS)),
                           segments=[ft.Segment(value=key, label=label) for key, label in zip(SAVED_TABS, labels)]),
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
def CreatorList(choices, selected: str, select):
    shell = use_shell()
    palette = palette_for(shell.page)
    query, set_query = ft.use_state("")
    many = len(choices) > 9
    term = query.strip().casefold() if many else ""
    rows = []
    for name, label in choices:
        if name and term not in name.casefold():
            continue
        current = name == selected
        rows.append(ft.Container(
            border_radius=Radius.CONTROL, ink=True, bgcolor=palette.primary_container if current else None,
            padding=Space.MD, on_click=lambda _e, value=name: select(value),
            content=ft.Row(controls=[
                ft.Icon(AppIcon.AUTHOR if name else AppIcon.AUTHORS, size=Size.ICON,
                        color=palette.primary if current else palette.on_surface_variant),
                ft.Text(label, style=text_style(TYPE.label), expand=True, max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS, tooltip=label),
            ]),
        ))
    if term and len(rows) == 1:
        rows.append(ft.Text(tr("No matching creators", "没有匹配的作者", "該当する作者がいません")))
    count = len(choices) - 1
    title = tr("Following", "我关注的作者", "フォロー中の作者")
    controls = [ft.Text(f"{title} · {count}", style=text_style(TYPE.subtitle))]
    if many:
        controls.append(ft.TextField(value=query, dense=True, prefix_icon=AppIcon.SEARCH,
                                     hint_text=tr("Find a creator", "查找作者", "作者を検索"),
                                     on_change=lambda e: set_query(e.control.value or "")))
    controls.append(ft.ListView(expand=True, spacing=2, controls=rows))
    return ft.Column(expand=True, spacing=Space.MD, controls=controls)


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
        controls.append(_dropdown(store.playlists, target, select, tr("Playlist", "播放清单", "再生リスト")))
    if tab == "updates" and (store.creators or selection):
        names = list(dict.fromkeys((*store.creators, *([selection] if selection else []))))
        choices = [("", tr("All creators", "全部关注", "すべての作者")), *((name, name) for name in names)]
        if view.two_pane:
            return split_view(view, CreatorList(choices, selection, select), videos, default=248)
        if len(names) > 8:
            controls.append(_dropdown(choices, selection, select, tr("Creator", "关注的作者", "フォロー中の作者")))
        else:
            controls.append(ft.Row(scroll=ft.ScrollMode.AUTO, spacing=Space.SM, controls=[
                ft.Chip(label=name, selected=value == selection, show_checkmark=False,
                        on_select=lambda _e, value=value: select(value)) for value, name in choices
            ]))
    controls.append(videos())
    return ft.Column(expand=True, spacing=Space.MD, controls=controls)


@ft.component
def HanimeSubscriptions(tab: str):
    shell = use_shell()
    session = shell.hanime_account
    subscribe(session.state)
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
        actions.append(personal_button(shell, "saves", saved_title, tr("Saved", "收藏", "保存"), AppIcon.PLAYLIST))
    if session.signed_in:
        split = not saved and shell.state.layout.two_pane and bool(store.creators)
        actions.extend(page_actions(shell, store, split=split))
        body = Feed(tab, session.state.epoch, key=f"{session.state.epoch}:{tab}")
    elif session.state.busy:
        body = ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
    elif not session.allowed:
        body = centered(AppIcon.INFO, transport_help())
    else:
        body = centered(AppIcon.PLAYLIST if saved else StateIcon.SUBSCRIBE.rest,
                        session.state.error or sign_in_help(),
                        ft.Column(tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                                  controls=sign_in_actions(shell)))
    return PageFrame(title=title, actions=actions, below=_tabs(shell, tab) if saved else None, body=body,
                     max_width=layout.MAX_WIDTH_GRID)
