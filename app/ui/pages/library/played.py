"""``/library/played``: what was played on this device (``core/play_history.py``), newest first.

Grouped by day; one site at a time or all; a search over titles, authors and tracks. A row opens
the item's page (a work: its page, with "Continue" at the track it stopped); its menu removes it.
Nothing here is sent anywhere, and Settings can pause the history or clear it.
"""
from __future__ import annotations

import time

import flet as ft

from ....core.play_history import Entry
from ....i18n import tr
from ....presentation import play_history as words
from ... import layout, routes
from ...components.cover import Cover
from ...components.page_frame import PageFrame
from ...icons import AppIcon, StateIcon
from ...services.dialogs import confirm
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...stores.play_history import site_label
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space

PLAYED_PART = "played"  # /library/played
THUMB_W = 136
PAGE = 300


def title_text() -> str:
    return tr("Play history", "播放历史", "再生履歴")


def _open(shell, entry: Entry) -> None:
    shell.open(routes.route(routes.DETAIL, "video", entry.key))


async def _clear(shell, site: str) -> None:
    store = shell.play_history
    where = site_label(site) if site else ""
    if not await confirm(
            shell.page, tr("Clear the play history", "清空播放历史", "再生履歴を消去"),
            tr(f"Remove everything played from {where} from this device's history?",
               f"从本机历史中删除 {where} 的全部播放记录？", f"{where} の再生記録をすべて消去しますか？") if site else
            tr("Remove everything from this device's play history? Resume points of single videos stay.",
               "删除本机的全部播放历史？单个视频的续播位置不受影响。",
               "この端末の再生履歴をすべて消去しますか？各動画の再開位置は残ります。"),
            confirm_label=tr("Clear", "清空", "消去"), danger=True):
        return
    removed = await store.clear(site)
    notice(shell.page, "success", tr(f"Removed {removed}", f"已删除 {removed} 条", f"{removed} 件消去しました"))


def _row(shell, entry: Entry, now: float, thumb: float) -> ft.Control:
    palette = palette_for(shell.page)
    store = shell.play_history
    meta = "  ·  ".join(part for part in (
        entry.author, site_label(entry.site), words.where_text(entry), words.when_text(entry.last_played, now)) if part)
    cover = ft.Stack(width=thumb, height=thumb * 9 / 16, controls=[
        Cover("video", entry.key, entry.cover, thumb, icon=AppIcon.AUDIO if entry.part_count else AppIcon.VIDEO),
        *([ft.Container(left=0, right=0, bottom=0, content=ft.ProgressBar(
            value=entry.share, bar_height=3, color=palette.primary, bgcolor=ft.Colors.with_opacity(0.35, palette.scrim)))]
          if 0 < entry.share < 1 else []),
    ])
    menu = ft.PopupMenuButton(icon=AppIcon.MORE, tooltip=tr("More", "更多", "その他"), items=[
        ft.PopupMenuItem(content=tr("Open", "打开", "開く"), icon=AppIcon.OPEN_IN_NEW,
                         on_click=lambda _e: _open(shell, entry)),
        ft.PopupMenuItem(content=tr("Remove from history", "从历史中删除", "履歴から削除"), icon=AppIcon.DELETE,
                         on_click=lambda _e: shell.page.run_task(store.delete, [entry.key])),
    ])
    return ft.Container(
        key=f"played:{entry.key}",
        padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=Space.XS),
        border_radius=Radius.CONTROL,
        on_click=lambda _e: _open(shell, entry),
        content=ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Container(border_radius=Radius.CHIP, clip_behavior=ft.ClipBehavior.ANTI_ALIAS, content=cover),
            ft.Column(spacing=2, expand=True, controls=[
                ft.Text(entry.title or entry.key, style=text_style(TYPE.card_title), max_lines=2,
                        overflow=ft.TextOverflow.ELLIPSIS, tooltip=entry.title or None),
                *([ft.Text(entry.part_title, style=text_style(TYPE.meta, color=palette.on_surface_variant),
                           max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)] if entry.part_title and not entry.finished else []),
                ft.Text(meta, style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=2,
                        overflow=ft.TextOverflow.ELLIPSIS),
            ]),
            menu,
        ]),
    )


def _site_menu(shell, sites: dict[str, int], site: str, on_pick) -> list[ft.Control]:
    if len(sites) < 2 and not site:
        return []
    palette = palette_for(shell.page)
    total = sum(sites.values())
    choices = [("", f"{tr('All sites', '全部站点', 'すべてのサイト')} {total}"),
               *((key, f"{site_label(key)} {count}") for key, count in sites.items())]
    return [ft.PopupMenuButton(
        tooltip=tr("Show one site", "只看某个站点", "1 つのサイトだけ表示"),
        content=ft.Container(
            padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.SM - 2), border_radius=Radius.CONTROL,
            bgcolor=palette.primary_container if site else None, border=ft.Border.all(1, palette.outline_variant),
            content=ft.Row(tight=True, spacing=Space.XS, controls=[
                ft.Icon(AppIcon.SITE, size=Size.ICON_SM),
                ft.Text(site_label(site) if site else tr("All sites", "全部站点", "すべてのサイト"),
                        style=text_style(TYPE.label)),
                ft.Icon(StateIcon.EXPAND.rest, size=Size.ICON_SM),
            ])),
        items=[ft.PopupMenuItem(content=text, checked=key == site, on_click=lambda _e, key=key: on_pick(key))
               for key, text in choices],
    )]


@ft.component
def PlayedPage():
    shell = use_shell()
    store = shell.play_history
    subscribe(store.state)
    subscribe(shell.audio.now)
    palette = palette_for(shell.page)
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT
    site, set_site = ft.use_state("")
    query, set_query = ft.use_state("")
    limit, set_limit = ft.use_state(PAGE)
    found, set_found = ft.use_state(lambda: {"entries": None, "sites": {}})

    async def load() -> None:
        entries = await store.recent(site=site, query=query, limit=limit + 1)
        sites = await store.sites()
        set_found({"entries": entries, "sites": sites})

    ft.use_effect(lambda: shell.page.run_task(load), [site, query, limit, store.state.revision])

    from ....config import app_config

    entries = found["entries"]
    actions: list[ft.Control] = [
        ft.IconButton(icon=AppIcon.TUNE, tooltip=tr("History settings", "历史设置", "履歴の設定"),
                      on_click=lambda _e: shell.open(routes.route(routes.SETTINGS, "play_history"))),
        ft.IconButton(icon=AppIcon.DELETE, tooltip=tr("Clear", "清空", "消去"), disabled=not entries,
                      on_click=lambda _e: shell.page.run_task(_clear, shell, site)),
    ]
    field = ft.TextField(
        value=query, dense=True, expand=True, prefix_icon=AppIcon.SEARCH, border_radius=Radius.CONTROL,
        hint_text=tr("Search titles, authors, tracks", "搜索标题、作者、音轨", "タイトル・作者・トラックを検索"),
        on_change=lambda e: set_query(e.control.value or ""))
    top: list[ft.Control] = [ft.Row(spacing=Space.SM, controls=[*_site_menu(shell, found["sites"], site, set_site), field])]
    if not app_config.play_history_enabled:
        top.append(ft.Text(tr("Recording is paused in Settings: new plays are not added.",
                              "已在设置中暂停记录：新的播放不会加入历史。",
                              "設定で記録を一時停止中：新しい再生は追加されません。"),
                           style=text_style(TYPE.meta, color=palette.on_surface_variant)))
    body: list[ft.Control] = []
    if entries is None:
        body.append(ft.Container(padding=Space.XL, alignment=ft.Alignment.CENTER, content=ft.ProgressRing()))
    elif not entries:
        body.append(ft.Container(padding=Space.XL, alignment=ft.Alignment.CENTER, content=ft.Column(
            horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=Space.SM, controls=[
                ft.Icon(AppIcon.HISTORY, size=40, color=palette.on_surface_variant),
                ft.Text(tr("Nothing played yet." if not query else "Nothing matches.",
                           "还没有播放记录。" if not query else "没有匹配的记录。",
                           "まだ再生記録がありません。" if not query else "一致する記録がありません。"),
                        text_align=ft.TextAlign.CENTER, color=palette.on_surface_variant),
            ])))
    else:
        now = time.time()
        thumb = THUMB_W * (0.8 if compact else 1)
        group = ""
        for entry in entries[:limit]:
            current = words.day_group(entry.last_played, now)
            if current != group:
                group = current
                body.append(ft.Container(padding=ft.Padding.only(left=Space.SM, top=Space.MD, bottom=Space.XS),
                                         content=ft.Text(words.group_title(group), style=text_style(TYPE.subtitle))))
            body.append(_row(shell, entry, now, thumb))
        if len(entries) > limit:
            body.append(ft.Container(alignment=ft.Alignment.CENTER, padding=Space.MD, content=ft.OutlinedButton(
                content=tr("Show more", "显示更多", "さらに表示"), on_click=lambda _e: set_limit(limit + PAGE))))
    content = ft.Column(expand=True, spacing=Space.SM, controls=[
        *top,
        # The audio bar sits over the page's end.
        ft.ListView(expand=True, spacing=2, controls=body,
                    padding=ft.Padding.only(bottom=Space.XL + (72 if shell.audio.now.work_key else 0))),
    ])
    return PageFrame(title=title_text(), body=content, actions=actions, compact_header=shell.state.layout.is_mobile)
