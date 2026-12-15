"""Personal video grids keep the same menus, selection and download marks as public browsing."""
from __future__ import annotations

import asyncio

import flet as ft

from ...core import site as sites
from ...core.rating import rating_label
from ...core.search.personal import iwara_likes
from ...i18n import tr
from .. import layout, routes
from ..components.cover_size import PerRowMenu
from ..components.download_badges import card_badges
from ..components.field_clear import clear_suffix
from ..components.page_frame import PageFrame
from ..components.selection_bar import SelectionBar
from ..components.video_actions import VideoMenu
from ..components.video_grid import VideoGrid
from ..icons import AppIcon, StateIcon
from ..stores.app_state import subscribe, use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Space


def likes_title() -> str:
    return tr("Liked videos", "我的点赞", "いいねした動画")


def centered(icon, text: str, action=None) -> ft.Control:
    return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.Column(
        tight=True, spacing=Space.MD, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Icon(icon, size=36),
            ft.Text(text, text_align=ft.TextAlign.CENTER, style=text_style(TYPE.body)),
            *([action] if action else []),
        ]))


def page_actions(shell, store, *, split: bool = False):
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT
    return [
        *([] if compact or split else [PerRowMenu(shell.state.layout.body_width(layout.MAX_WIDTH_GRID))]),
        ft.IconButton(icon=AppIcon.REFRESH, tooltip=tr("Refresh", "刷新", "更新"), disabled=store.state.loading,
                      on_click=lambda _e: shell.page.run_task(store.load)),
    ]


@ft.component
def CollectionVideos(store, scope: str, empty: str, caption: str = "", width: float | None = None):
    shell = use_shell()
    state = store.state
    subscribe(state)
    subscribe(shell.tasks.index)
    palette = palette_for(shell.page)
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT

    def open_video(card):
        shell.details.remember(store.items.get(card.key), card.history_id)
        shell.open(routes.route(routes.DETAIL, "video", card.history_id))

    def more(_e=None):
        shell.page.run_task(store.load, True)

    # Keep the field mounted (and focused) through debounced searches and empty results.
    searching = store.paged_filter and (state.query or state.loaded and (state.loading or state.error))
    if not store.videos and not searching:
        if not state.error and (state.loading or not state.loaded):
            return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
        if state.error:
            return centered(AppIcon.REFRESH, state.error, ft.OutlinedButton(
                content=tr("Retry", "重试", "再試行"), on_click=lambda _e: shell.page.run_task(store.load)))
        if store.next_page is None:
            return centered(AppIcon.EMPTY, empty)

    count = len(store.cards)
    summary = (tr(f"{count} works", f"{count} 部作品", f"{count} 作品") if getattr(shell.state, "asmr", False)
               else tr(f"{count} videos", f"{count} 个视频", f"{count} 件"))
    if store.paged_filter:
        hint = (tr("Search saves", "搜索收藏", "保存動画を検索") if compact else
                tr("Search saved titles, creators or IDs", "搜索全部收藏的标题、作者或编号", "保存したすべての動画のタイトル・作者・IDを検索"))
        if store.next_page is not None:
            summary = tr(f"{count}+ videos", f"{count}+ 个视频", f"{count} 件以上")
    else:
        hint = (tr("Filter loaded videos", "筛选已加载的视频", "読込済みを絞り込む") if compact else
                tr("Filter loaded titles or creators", "筛选已加载的标题或作者", "読み込んだタイトル・作者を絞り込む"))
        if state.query:
            summary = f"{count} / {len(store.videos)}"
    controls = [
        ft.Row(spacing=Space.SM, controls=[
            ft.TextField(value=state.query, dense=True, prefix_icon=AppIcon.SEARCH, expand=True,
                         hint_text=hint,
                         suffix=clear_suffix(lambda _e: store.filter("")) if state.query else None,
                         on_change=lambda e: store.filter(e.control.value or "")),
            *([PerRowMenu(width)] if width is not None else []),
            ft.Text((caption + "  ·  " if caption and not compact else "") + summary,
                    style=text_style(TYPE.meta, color=palette.on_surface_variant)),
        ]),
    ]
    if state.selecting:
        controls.append(SelectionBar(store, scope, width))
    if state.error:
        controls.append(ft.Text(state.error, style=text_style(TYPE.meta, color=palette.danger.fg)))
    if state.loading:
        controls.append(ft.ProgressBar())
    if store.cards:
        controls.append(VideoGrid(
            store.cards, width=width, selected=state.selected, selecting=state.selecting,
            badges=card_badges(shell, store.cards, store.statuses),
            on_open=open_video, on_toggle=store.toggle,
            on_end_reached=more if store.next_page is not None and not state.error and (store.paged_filter or not state.query) else None,
            menu=VideoMenu(shell, scope=scope, item_for=lambda c: store.items.get(c.key), on_select=store.toggle,
                           collection=store.key[1] if len(store.key) > 1 else ""),
            wide_touch_cover_size=True, scroll_key=store.scroll_key, key=store.scroll_key,
        ))
    elif state.query and not state.loading and not state.error:
        controls.append(centered(AppIcon.SEARCH, tr("No matches here", "当前列表中没有匹配项", "一致する項目がありません"),
                                 ft.OutlinedButton(content=tr("Clear filter", "清除筛选", "絞り込みを解除"),
                                                   on_click=lambda _e: store.filter(""))))
    elif store.next_page is not None:
        controls.append(centered(AppIcon.SEARCH, empty if store.key[1:2] == ("creators",) else tr(
            "No videos match the current site and rating on these pages. Try loading more.",
            "已加载的页面中没有符合当前站点与分级的视频，可继续加载。",
            "このページには現在のサイトと区分に合う動画がありません。続きを読み込んでください。")))
    if store.next_page is not None:
        controls.append(ft.Container(alignment=ft.Alignment.CENTER, content=ft.TextButton(
            content=tr("Load more", "加载更多", "もっと見る"), disabled=state.loading, on_click=more)))
    return ft.Column(expand=True, spacing=Space.SM, controls=controls)


@ft.component
def LikedVideos():
    shell = use_shell()
    store = shell.likes
    subscribe(store.state)
    state = shell.state
    site, rating, epoch = state.site, state.rating, state.iwara_login_epoch
    key = ("likes", site, rating, epoch)

    async def visit():
        if state.logged_in and (state.site, state.rating, state.iwara_login_epoch) == (site, rating, epoch):
            async def fetch(page):
                return await asyncio.to_thread(iwara_likes, shell.manager, site, rating, page)
            await store.visit(key, fetch)

    def mount():
        # Resizing a phone may replace this component while the first page is in flight.
        shell.page.run_task(visit)

    ft.use_effect(mount, [site, rating, epoch, state.logged_in])
    if not state.logged_in:
        body = centered(StateIcon.LIKE.rest, tr("Sign in to Iwara to see your liked videos.",
                                                "登录 Iwara 后查看自己点过赞的视频。", "Iwara にログインするといいねした動画を表示できます。"),
                        ft.FilledButton(content=tr("Sign in to Iwara", "登录 Iwara", "Iwara にログイン"), icon=AppIcon.LOGIN,
                                        on_click=lambda _e: shell.open(routes.route(routes.SETTINGS, "account"))))
    elif store.key != key:
        body = ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
    else:
        body = CollectionVideos(
            store, "subscription", tr("No liked videos here. Check the site and content filter.",
                                      "这里还没有点赞视频，可以检查站点和内容分级。", "このサイトと区分でいいねした動画はありません。"),
            f"{sites.site(site).label}  ·  {rating_label(rating)}",
        )
    return PageFrame(title=likes_title(), body=body, actions=page_actions(shell, store) if state.logged_in else [])
