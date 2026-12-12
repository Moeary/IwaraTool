"""Cards, download badges and selection for search and personal lists."""
from __future__ import annotations

import flet as ft

from ....core import hanime1
from ....core.models import TaskStatus
from ....i18n import tr
from ....presentation.media.cards import KIND_AUTHOR, KIND_IMAGE, KIND_PLAYLIST, CardView
from ....presentation.search import options
from ....presentation.search.download_status import SearchDownloadStatus
from ... import layout, routes
from ...components.download_sheet import open_download_sheet
from ...components.status_badge import BadgeKind
from ...components.video_actions import VideoMenu
from ...components.video_grid import VideoGrid
from ...icons import AppIcon
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space

SCOPE = "search"

_STATUS_BADGES = {
    SearchDownloadStatus.DOWNLOADED: BadgeKind.DOWNLOADED,
    SearchDownloadStatus.MOVED: BadgeKind.MOVED,
    SearchDownloadStatus.REMOTE: BadgeKind.REMOTE,
}
_QUEUED = {TaskStatus.QUEUED_META, TaskStatus.QUEUED_DOWNLOAD, TaskStatus.RESOLVING}


def card_badges(shell, cards: list[CardView], statuses: dict) -> dict[str, tuple[BadgeKind, str | None]]:
    """Download state per card: the queue first (downloading / queued), then the library."""

    tasks = {item.task.video_id: item.task for item in shell.tasks.items.values()}
    badges: dict[str, tuple[BadgeKind, str | None]] = {}
    for card in cards:
        if not card.history_id:
            continue
        task = tasks.get(card.history_id)
        if task is not None and task.status == TaskStatus.DOWNLOADING:
            badges[card.key] = (BadgeKind.DOWNLOADING, None)
        elif task is not None and task.status in _QUEUED:
            badges[card.key] = (BadgeKind.QUEUED, None)
        elif statuses.get(card.history_id) in _STATUS_BADGES:
            badges[card.key] = (_STATUS_BADGES[statuses[card.history_id]], None)
    return badges


# ── results ──────────────────────────────────────────────────────────────────


@ft.component
def StatusLine():
    """Failures and slow steps only; result counts were dropped to leave room for the covers."""
    shell = use_shell()
    store = shell.search
    state = store.state
    subscribe(state)
    text = store.notice_text()
    busy = state.loading and bool(store.cards)  # paging: the old page stays until the new one arrives
    if not text and not busy:
        return ft.Container(height=0)
    palette = palette_for(shell.page)
    controls: list[ft.Control] = []
    if busy:
        controls.append(ft.ProgressBar())
    if text:
        controls.append(ft.Text(text, style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS, selectable=True))
    return ft.Column(spacing=Space.XS, controls=controls)


@ft.component
def SelectionBar(home: bool = False, collection=None, scope: str = ""):
    shell = use_shell()
    store = collection or (shell.hanime_home if home else shell.search)
    state = store.state
    subscribe(state)
    if not state.selecting:
        return ft.Container(height=0)
    count = len(state.selected)
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT

    async def queue() -> None:
        values = store.selected_values()

        async def confirmed(rule_id: str) -> None:
            outcome = await shell.downloads.stage_search_selection(values, rule_id=rule_id)
            if outcome.get("staged") or outcome.get("direct"):
                store.clear_selection()

        open_download_sheet(
            shell,
            scope=scope or ("home" if home else SCOPE),
            title=tr(f"Download {count} selected", f"下载选中的 {count} 项", f"選択した {count} 件をダウンロード"),
            summary=tr("They are checked first and wait on the Downloads page for your confirmation.",
                       "会先检查一遍，然后在下载页等待确认。",
                       "先に確認し、ダウンロードページで確定を待ちます。"),
            on_confirm=confirmed,
        )

    palette = palette_for(shell.page)
    return ft.Container(
        bgcolor=palette.primary_container,
        border_radius=Radius.CONTROL,
        padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=Space.XS),
        content=ft.Row(
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.IconButton(icon=AppIcon.CLOSE, tooltip=tr("Clear selection", "取消选择", "選択を解除"),
                              on_click=lambda _e: store.clear_selection()),
                ft.Text(tr(f"{count} selected", f"已选 {count} 项", f"{count} 件選択"), style=text_style(TYPE.label),
                        expand=True),
                ft.IconButton(icon=AppIcon.SELECT_ALL, tooltip=tr("Select all", "全选", "すべて選択"),
                              on_click=lambda _e: store.select_all()),
                *([ft.FilledButton(
                    content=tr(f"Download ({count})", f"加入下载（{count}）", f"ダウンロード（{count}）") if not compact
                    else tr(f"Download {count}", f"下载 {count}", f"保存 {count}"),
                    icon=AppIcon.DOWNLOAD,
                    on_click=lambda _e: shell.page.run_task(queue),
                )] if shell.caps.downloads else []),
            ],
        ),
    )


def _empty(icon, text: str, action: ft.Control | None = None) -> ft.Control:
    return ft.Container(
        expand=True,
        alignment=ft.Alignment.CENTER,
        content=ft.Column(
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[ft.Icon(icon, size=Size.AVATAR), ft.Text(text, style=text_style(TYPE.body), text_align=ft.TextAlign.CENTER),
                      *([action] if action else [])],
        ),
    )


@ft.component
def Results(on_scroll=None, home: bool = False):
    shell = use_shell()
    store = shell.hanime_home if home else shell.search
    state = store.state
    subscribe(state)
    subscribe(shell.tasks.index)  # queue badges follow tasks coming and going
    def edit_filters():
        return ft.OutlinedButton(content=tr("Categories & tags", "分类与标签", "カテゴリーとタグ"), icon=AppIcon.TAG,
                                 on_click=lambda _e: shell.open(routes.route(routes.CATEGORIES, "home" if home else "search")))

    if not store.cards and state.loading:
        return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
    if not state.searched:
        if state.source == hanime1.SOURCE:
            return _empty(AppIcon.SEARCH, options.scope_hint(state.scope, state.source), edit_filters())
        return _empty(AppIcon.SEARCH, tr("Search Iwara or Oreno3D, or leave the box empty to browse the latest videos.",
                                         "搜索 Iwara 或 Oreno3D；留空直接搜索可浏览最新视频。",
                                         "Iwara または Oreno3D を検索します。空欄なら最新の動画を表示します。"))
    if not store.cards:
        if store.notice_text():
            return _empty(AppIcon.REFRESH, tr("Could not load results", "未能载入结果", "読み込めませんでした"),
                          ft.OutlinedButton(content=tr("Retry", "重试", "再試行"),
                                            on_click=lambda _e: shell.page.run_task(store.search, record=False)))
        return _empty(AppIcon.EMPTY, tr("Nothing found", "没有找到结果", "見つかりませんでした"),
                      edit_filters() if state.source == hanime1.SOURCE else None)

    def open_card(card: CardView) -> None:
        item = store.items.get(card.key)
        if card.kind == KIND_AUTHOR:
            shell.open(routes.route(routes.AUTHOR, getattr(item, "username", "") or card.cover_key))
        elif card.kind == KIND_PLAYLIST:
            store.set_scope("playlists")
            store.set_keyword(getattr(item, "source_url", "") or card.cover_key)
            shell.page.run_task(store.search)
        elif card.history_id:
            shell.details.remember(item, card.history_id)
            kind = "image" if card.kind == KIND_IMAGE else "video"
            shell.open(routes.route(routes.DETAIL, kind, card.history_id))
        else:
            notice(shell.page, "info", tr("Finding this video on Iwara…", "正在 Iwara 上查找这个视频…",
                                          "Iwara で動画を探しています…"))
            if getattr(item, "source_kind", "") == "oreno3d":
                shell.page.run_task(resolve_and_open, item)

    async def resolve_and_open(item) -> None:
        """Oreno3D results that resolve on demand: find the Iwara video, then open it."""
        history_id, error = await store.resolve_one(item)
        if history_id:
            shell.details.remember(item, history_id)
            shell.open(routes.route(routes.DETAIL, "video", history_id))
        else:
            notice(shell.page, "warning", tr("Not found on Iwara", "未在 Iwara 上找到", "Iwara で見つかりません"),
                   error)

    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT

    def end_reached() -> None:
        shell.page.run_task(store.load_more)

    grid = VideoGrid(
        store.cards,
        selected=state.selected,
        selecting=state.selecting,
        badges=card_badges(shell, store.cards, store.statuses),
        on_open=open_card,
        on_toggle=store.toggle,
        on_end_reached=end_reached if (home or compact) and state.has_next else None,
        menu=VideoMenu(shell, scope="home" if home else SCOPE, item_for=lambda c: store.items.get(c.key),
                       on_select=store.toggle),
        wide_touch_cover_size=True,
        on_scroll=on_scroll,
        scroll_key=store.scroll_key,  # back from a video's page: where it was, not the top
    )
    if compact and state.loading:
        return ft.Column(expand=True, spacing=Space.SM, controls=[
            grid, ft.Row([ft.ProgressRing(width=Size.ICON_LG, height=Size.ICON_LG)], alignment=ft.MainAxisAlignment.CENTER)
        ])
    return grid
