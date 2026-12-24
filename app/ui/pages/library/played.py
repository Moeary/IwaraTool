"""``/library/played``: what was played on this device (``core/play_history.py``), newest first.

Grouped by day; one site at a time or all; a search over titles, authors and tracks. A row opens
the item's page (a work: its page, with "Continue" at the track it stopped); its menu removes it.
Nothing here is sent anywhere, and Settings can pause the history or clear it.
"""
from __future__ import annotations

import time

import flet as ft

from ....core.play_history import Entry, Session
from ....i18n import tr
from ....presentation import play_history as words
from ....presentation.history import library_text
from ... import layout, routes
from ...components.cover import Cover
from ...components.page_frame import PageFrame
from ...icons import AppIcon, StateIcon
from ...services.dialogs import confirm
from ...services.notify import notice
from ...services.save_file import export_csv
from ...stores.app_state import subscribe, use_shell
from ...stores.play_history import site_label
from ...stores.provenance import open_step
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from .play_stats import StatsView

PLAYED_PART = "played"  # /library/played
ITEMS, TIMELINE, STATS = "items", "timeline", "stats"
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


def _trail(shell, trail) -> ft.Control | None:
    """"From: Search “rain” › City Lights › Season 1", each step opening its page (or search) again."""
    if not trail:
        return None
    palette = palette_for(shell.page)
    steps: list[ft.Control] = []
    for index, (path, label) in enumerate(trail):
        if index:
            steps.append(ft.Text("›", style=text_style(TYPE.meta, color=palette.on_surface_variant)))
        steps.append(ft.Container(
            border_radius=Radius.CHIP, padding=ft.Padding.symmetric(horizontal=2),
            tooltip=tr("Go back there", "回到这里", "ここへ戻る"),
            on_click=lambda _e, path=path: open_step(shell, path),
            content=ft.Text(label, style=text_style(TYPE.meta, color=palette.primary), max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS)))
    # The icon beside the steps, not among them: a long first step would leave it alone on a line.
    return ft.Row(spacing=Space.XXS, vertical_alignment=ft.CrossAxisAlignment.START, controls=[
        ft.Container(padding=ft.Padding.only(top=1), content=ft.Icon(
            AppIcon.ROUTE, size=14, color=palette.on_surface_variant)),
        ft.Row(expand=True, spacing=Space.XS, wrap=True, run_spacing=0, controls=steps,
               vertical_alignment=ft.CrossAxisAlignment.CENTER),
    ])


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
                *[line for line in (_trail(shell, entry.trail),) if line is not None],
            ]),
            menu,
        ]),
    )


def _session_row(shell, session: Session, thumb: float, compact: bool) -> ft.Control:
    """One play in the timeline: when (in a column of its own where there is room), what, how long, and the way to it."""
    palette = palette_for(shell.page)
    when = words.span_text(session.started, session.ended)
    meta = "  ·  ".join(part for part in (
        when if compact else "", session.author, site_label(session.site),
        tr(f"played {words.amount_text(session.listened_ms)}", f"看了 {words.amount_text(session.listened_ms)}",
           f"{words.amount_text(session.listened_ms)} 再生") if session.listened_ms else "") if part)
    return ft.Container(
        key=f"session:{session.id}",
        padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=Space.XS),
        border_radius=Radius.CONTROL,
        on_click=lambda _e: shell.open(routes.route(routes.DETAIL, "video", session.key)),
        content=ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.START, controls=[
            *([] if compact else [ft.Container(width=104, padding=ft.Padding.only(top=2), content=ft.Text(
                when, style=text_style(TYPE.label, color=palette.on_surface_variant)))]),
            ft.Container(border_radius=Radius.CHIP, clip_behavior=ft.ClipBehavior.ANTI_ALIAS, content=Cover(
                "video", session.key, session.cover, thumb, icon=AppIcon.VIDEO)),
            ft.Column(spacing=2, expand=True, controls=[
                ft.Text(session.title or session.key, style=text_style(TYPE.card_title), max_lines=2,
                        overflow=ft.TextOverflow.ELLIPSIS),
                *([ft.Text(session.part_title, style=text_style(TYPE.meta, color=palette.on_surface_variant),
                           max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)] if session.part_title else []),
                ft.Text(meta, style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=2,
                        overflow=ft.TextOverflow.ELLIPSIS),
                *[line for line in (_trail(shell, session.trail),) if line is not None],
            ]),
        ]),
    )


def _day_header(shell, title: str, sessions: list[Session]) -> ft.Control:
    """"Today · 1 h 20 min — Iwara 40 min · ASMR.one 40 min"."""
    palette = palette_for(shell.page)
    by_site: dict[str, int] = {}
    for session in sessions:
        by_site[session.site] = by_site.get(session.site, 0) + session.listened_ms
    total = sum(by_site.values())
    parts = "  ·  ".join(f"{site_label(site)} {words.amount_text(ms)}"
                         for site, ms in sorted(by_site.items(), key=lambda pair: -pair[1]) if ms)
    return ft.Container(padding=ft.Padding.only(left=Space.SM, top=Space.MD, bottom=Space.XS), content=ft.Column(
        spacing=0, controls=[
            ft.Row(spacing=Space.SM, controls=[
                ft.Text(title, style=text_style(TYPE.subtitle)),
                *([ft.Text(words.amount_text(total), style=text_style(TYPE.label, color=palette.primary))]
                  if total else []),
            ]),
            *([ft.Text(parts, style=text_style(TYPE.meta, color=palette.on_surface_variant))]
              if len(by_site) > 1 and parts else []),
        ]))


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
def PlayedPage(start: str = ""):
    """``start``: "timeline" / "stats" opens on that view (/library/played/timeline)."""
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
    mode, set_mode = ft.use_state(start if start in (TIMELINE, STATS) else ITEMS)  # a row per item, each play, or sums

    async def load() -> None:
        if mode == TIMELINE:
            entries = await store.sessions(site=site, query=query, limit=limit + 1)
        else:
            entries = await store.recent(site=site, query=query, limit=limit + 1)
        sites = await store.sites()
        set_found({"entries": entries, "sites": sites, "mode": mode})

    ft.use_effect(lambda: shell.page.run_task(load), [site, query, limit, mode, store.state.revision])

    from ....config import app_config

    entries = found["entries"]

    def export() -> None:
        """What is listed, all of it (the statistics: the plays they add up, which no search narrows)."""
        plays, words_wanted = mode != ITEMS, "" if mode == STATS else query
        shell.page.run_task(export_csv, shell, lambda path: store.export(path, plays=plays, site=site, query=words_wanted),
                            "play_history.csv")

    whole = [
        (library_text.export_csv_text(), AppIcon.EXPORT, not (found["sites"] if mode == STATS else entries), export),
        (tr("Clear", "清空", "消去"), AppIcon.DELETE, not entries, lambda: shell.page.run_task(_clear, shell, site))]
    settings = ft.IconButton(icon=AppIcon.TUNE, tooltip=tr("History settings", "历史设置", "履歴の設定"),
                             on_click=lambda _e: shell.open(routes.route(routes.SETTINGS, "play_history")))
    actions: list[ft.Control] = [settings, ft.PopupMenuButton(
        icon=AppIcon.MORE, tooltip=tr("More", "更多", "その他"), items=[
            ft.PopupMenuItem(content=text, icon=icon, disabled=off, on_click=lambda _e, run=run: run())
            for text, icon, off, run in whole])] if compact else [settings, *[
                ft.IconButton(icon=icon, tooltip=text, disabled=off, on_click=lambda _e, run=run: run())
                for text, icon, off, run in whole]]
    field = ft.TextField(
        value=query, dense=True, expand=True, prefix_icon=AppIcon.SEARCH,
        hint_text=tr("Search titles, authors, tracks", "搜索标题、作者、音轨", "タイトル・作者・トラックを検索"),
        on_change=lambda e: set_query(e.control.value or ""))
    modes = ft.Row(tight=True, spacing=Space.XS, controls=[
        ft.Chip(label=text, selected=mode == key, show_checkmark=False, on_select=lambda _e, key=key: set_mode(key))
        for key, text in ((ITEMS, tr("By item", "按内容", "項目ごと")), (TIMELINE, tr("Timeline", "时间线", "タイムライン")),
                          (STATS, tr("Statistics", "统计", "統計")))])
    picks, search = [modes, *_site_menu(shell, found["sites"], site, set_site)], [field] if mode != STATS else []
    # A row that wraps cannot hold a field that takes the rest of it: on a phone the field has its own.
    top: list[ft.Control] = [
        ft.Row(spacing=Space.SM, wrap=True, run_spacing=Space.SM, controls=picks), *([ft.Row(controls=search)] if search else []),
    ] if compact else [ft.Row(spacing=Space.SM, controls=[*picks, *search])]
    if not app_config.play_history_enabled:
        top.append(ft.Text(tr("Recording is paused in Settings: new plays are not added.",
                              "已在设置中暂停记录：新的播放不会加入历史。",
                              "設定で記録を一時停止中：新しい再生は追加されません。"),
                           style=text_style(TYPE.meta, color=palette.on_surface_variant)))
    body: list[ft.Control] = []
    if mode == STATS:
        def show_author(name: str) -> None:
            set_query(name)
            set_mode(ITEMS)

        body.append(StatsView(site, shell.state.layout.body_width() - Space.SM, store.state.revision, show_author))
    elif entries is None:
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
    elif found.get("mode") == TIMELINE:
        now = time.time()
        thumb = THUMB_W * (0.6 if compact else 0.75)
        days: dict[str, list[Session]] = {}
        for entry in entries[:limit]:
            days.setdefault(words.day_key(entry.started), []).append(entry)
        for day in days.values():
            body.append(_day_header(shell, words.date_title(day[0].started, now), day))
            body += [_session_row(shell, entry, thumb, compact) for entry in day]
        if len(entries) > limit:
            body.append(ft.Container(alignment=ft.Alignment.CENTER, padding=Space.MD, content=ft.OutlinedButton(
                content=tr("Show more", "显示更多", "さらに表示"), on_click=lambda _e: set_limit(limit + PAGE))))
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
