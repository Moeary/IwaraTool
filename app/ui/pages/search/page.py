"""Search: source, keyword, scope and sort over one cover grid.

Phones read the next page when the grid reaches its end; wider windows page
with buttons.  Selecting cards shows the action bar with "Add to downloads".
"""
from __future__ import annotations

import flet as ft

from ....core import hanime1
from ....core.hanime1.catalog import Refinements
from ....core.models import TaskStatus
from ....i18n import tr
from ....presentation.media.cards import KIND_AUTHOR, KIND_IMAGE, KIND_PLAYLIST, CardView
from ....presentation.search import options
from ....presentation.search.hanime import genre_label
from ....presentation.search import post_filter_text
from ....presentation.search.download_status import SearchDownloadStatus
from ....presentation.search.history_entries import search_history_label
from ... import layout, routes
from ...components.download_sheet import open_download_sheet
from ...components.field_clear import clear_suffix
from ...components.filter_sheet import open_filter_sheet
from ...components.cover_size import PerRowMenu
from ...components.page_frame import PageFrame
from ...components.scroll_collapse import use_scroll_collapse
from ...components.status_badge import BadgeKind
from ...components.video_actions import VideoMenu
from ...components.video_grid import VideoGrid
from ...icons import AppIcon, StateIcon
from ...services.dialogs import prompt_text
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from .categories import picker, selected_filters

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


# ── query bar ────────────────────────────────────────────────────────────────
#
# One row in the page header carries everything needed while the options are hidden
# (maintainer, 2026-12-05): source, keyword, search, history, the pager (its number jumps
# to a page), videos per row and the "all options" toggle.  The options row (scope, sort,
# filter) shows under it while open.  With the options hidden, scrolling the covers down
# hides the whole header; scrolling back up brings it back.


def _source_menu(shell) -> ft.Control:
    store = shell.search
    state = store.state
    oreno_ok = options.oreno3d_available()
    sources = [options.SOURCE_IWARA, options.SOURCE_ORENO3D]
    return ft.PopupMenuButton(
        tooltip=options.source_tooltip(),
        content=ft.Container(
            padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.SM),
            border_radius=Radius.CONTROL,
            bgcolor=palette_for(shell.page).field,
            content=ft.Row(
                tight=True,
                spacing=Space.XS,
                controls=[ft.Text(options.source_label(state.source, short=True), style=text_style(TYPE.label)),
                          ft.Icon(StateIcon.EXPAND.rest, size=Size.ICON)],
            ),
        ),
        items=[
            ft.PopupMenuItem(
                content=options.source_label(key),
                checked=state.source == key,
                disabled=key == options.SOURCE_ORENO3D and not oreno_ok,
                on_click=lambda _e, key=key: store.set_source(key),
            )
            for key in sources
        ],
    )


async def _ask_page(shell) -> None:
    store = shell.search
    state = store.state
    last = state.last_page + 1 if state.last_page is not None else None
    label = tr(f"Page (1–{last})", f"页码（1–{last}）", f"ページ（1–{last}）") if last else tr("Page", "页码", "ページ")
    text = await prompt_text(shell.page, tr("Go to page", "跳转到页", "ページへ移動"), label,
                             confirm_label=tr("Go", "跳转", "移動"), value=str(state.current_page + 1))
    if text is None:
        return
    try:
        number = int(text.strip())
    except ValueError:
        notice(shell.page, "warning", tr("Enter a page number", "请输入页码", "ページ番号を入力してください"))
        return
    if number != state.current_page + 1:
        await store.jump_to_page(number)


def _pager(shell) -> ft.Control:
    store = shell.search
    state = store.state
    page_number = state.current_page + 1
    last = f"/{state.last_page + 1}" if state.last_page is not None else ""
    return ft.Row(
        tight=True,
        spacing=0,
        controls=[
            ft.IconButton(icon=AppIcon.CHEVRON_LEFT, tooltip=tr("Previous page", "上一页", "前のページ"),
                          disabled=state.loading or state.current_page <= 0,
                          on_click=lambda _e: shell.page.run_task(store.previous_page)),
            ft.TextButton(content=ft.Text(f"{page_number}{last}", style=text_style(TYPE.label)),
                          tooltip=tr("Go to page…", "跳转到页…", "ページへ移動…"), disabled=state.loading,
                          style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=Space.SM)),
                          on_click=lambda _e: shell.page.run_task(_ask_page, shell)),
            ft.IconButton(icon=AppIcon.CHEVRON_RIGHT, tooltip=tr("Next page", "下一页", "次のページ"),
                          disabled=state.loading or not state.has_next,
                          on_click=lambda _e: shell.page.run_task(store.next_page)),
        ],
    )


def _history_menu(shell) -> ft.Control:
    store = shell.search
    history = store.recent()
    items = [
        ft.PopupMenuItem(content=search_history_label(entry), icon=AppIcon.HISTORY,
                         on_click=lambda _e, entry=entry: store.apply_history(entry))
        for entry in history[:12]
    ] or [ft.PopupMenuItem(content=tr("No recent searches", "还没有搜索记录", "検索履歴はありません"), disabled=True)]
    return ft.PopupMenuButton(icon=AppIcon.HISTORY, tooltip=tr("Recent searches", "搜索记录", "検索履歴"), items=items)


def _options_toggle(shell) -> ft.Control:
    store = shell.search
    open_ = store.state.options_open
    return ft.IconButton(
        icon=AppIcon.FILTER, selected=open_, selected_icon=AppIcon.FILTER,
        style=ft.ButtonStyle(bgcolor={ft.ControlState.SELECTED: palette_for(shell.page).primary_container}),
        tooltip=(tr("Hide search options", "收起搜索选项", "検索条件を閉じる") if open_
                 else tr("Show all search options (scope, sort, filter)", "显示完整搜索选项（范围、排序、筛选）",
                         "すべての検索条件を表示（範囲・並べ替え・絞り込み）")),
        on_click=lambda _e: store.set_options_open(not open_),
    )


@ft.component
def QueryBar():
    shell = use_shell()
    store = shell.search
    state = store.state
    subscribe(state)
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT

    async def submit(_e=None) -> None:
        await store.search()

    field = ft.TextField(
        value=state.keyword,
        hint_text=(tr("Keyword, creator or link…", "关键词、作者或链接…", "キーワード、作者、リンク…")
                   if state.source == hanime1.SOURCE else options.keyword_placeholder(state.scope)),
        tooltip=options.scope_hint(state.scope, state.source),
        prefix_icon=_history_menu(shell) if compact and state.source == hanime1.SOURCE else AppIcon.SEARCH,
        dense=True,
        expand=True,
        on_change=lambda e: store.set_keyword(e.control.value or ""),
        on_submit=submit,
        suffix=clear_suffix(lambda _e: store.set_keyword("")) if state.keyword else None,
    )
    # By paging state, not visible cards: filters may hide a whole page while more pages follow.
    paged = (not compact and state.searched
             and bool(store.cards or state.has_next or state.current_page > 0))
    wide = shell.state.layout.width_class not in (layout.WIDTH_COMPACT, layout.WIDTH_MEDIUM)
    if compact:
        # Keep the Hanime1 history shortcut in the field so its filter row fits on phones.
        controls: list[ft.Control] = [
            field,
            ft.IconButton(icon=AppIcon.SEARCH, tooltip=tr("Search", "搜索", "検索"), on_click=submit,
                          disabled=state.loading),
            _options_toggle(shell),
        ]
    else:
        # Tablets (medium width) keep the field wide: the search button shows only its icon.
        search_button = (ft.FilledButton(content=tr("Search", "搜索", "検索"), icon=AppIcon.SEARCH, on_click=submit,
                                         disabled=state.loading) if wide else
                         ft.FilledIconButton(icon=AppIcon.SEARCH, tooltip=tr("Search", "搜索", "検索"), on_click=submit,
                                             disabled=state.loading))
        controls = [
            *([_source_menu(shell)] if state.source != hanime1.SOURCE else []),
            field,
            search_button,
            _history_menu(shell),
            *([_pager(shell)] if paged else []),
            PerRowMenu(shell.state.layout.body_width(layout.MAX_WIDTH_GRID), key="per-row"),
            _options_toggle(shell),
        ]
    # Always the same Row: swapping the root control rebuilt the field and dropped the focus.
    return ft.Row(spacing=Space.SM, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=controls)


@ft.component
def Suggestions():
    shell = use_shell()
    store = shell.search
    state = store.state
    subscribe(state)
    if not state.suggestions:
        return ft.Container(height=0)
    return ft.Row(
        scroll=ft.ScrollMode.AUTO,
        spacing=Space.SM,
        controls=[
            ft.Chip(label=label, tooltip=tip, leading=ft.Icon(AppIcon.TAG, size=Size.ICON_SM),
                    on_click=lambda _e, key=key: store.apply_suggestion(key))
            for key, label, tip in state.suggestions
        ],
    )


@ft.component
def OptionsRow():
    shell = use_shell()
    store = shell.search
    state = store.state
    subscribe(state)
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT
    supported = options.supported_scopes(state.source)
    if state.source == hanime1.SOURCE:
        def refine(_e):
            shell.open(routes.route(routes.CATEGORIES, "search"))

        def apply(*, genre=state.genre, sort=state.sort, filters=state.hanime):
            keyword = "" if hanime1.key_from_url(state.keyword) else state.keyword
            store.browse_hanime(keyword=keyword, genre=genre, sort=sort, filters=filters)

        choices = [(key, label) for label, key in store.sort_choices()]
        count = len(state.hanime.tags) + bool(state.hanime.duration) + bool(state.hanime.date)
        label = tr("Filters & tags", "筛选与标签", "条件とタグ") if not compact else tr("Filters", "筛选", "絞込")
        button = ft.Chip(label=f"{label} · {count}" if count else label, selected=bool(count), show_checkmark=False,
                         leading=ft.Icon(AppIcon.TAG, size=Size.ICON_SM), on_click=refine)
        genre = picker(shell, tr("Category", "分类", "カテゴリー"), state.genre,
                       [(g, genre_label(g)) for g in ("", *hanime1.GENRES)], lambda g: apply(genre=g))
        sort = picker(shell, tr("Sort", "排序", "並べ替え"), state.sort, choices, lambda s: apply(sort=s),
                      icon=None if compact else AppIcon.SORT)
        controls = [button, genre, sort] if compact else [genre, sort, button]
        conditions = selected_filters(state.hanime, lambda filters: apply(filters=filters))
        clear = ft.IconButton(
            icon=AppIcon.FILTER_OFF,
            tooltip=tr("Clear filters and keep the keyword and order", "清除筛选，保留关键词和排序",
                       "キーワードと並び順を残して条件をクリア"),
            on_click=lambda _e: apply(genre="", filters=Refinements()),
        )
        if conditions:
            return ft.Column(spacing=Space.XS, controls=[
                ft.Row(scroll=ft.ScrollMode.AUTO, spacing=Space.SM, controls=controls),
                ft.Row(spacing=Space.XS, controls=[
                    ft.Row(expand=True, scroll=ft.ScrollMode.AUTO, spacing=Space.SM, controls=conditions), clear,
                ]),
            ])
        if state.genre:
            controls.append(clear)
        return ft.Row(scroll=ft.ScrollMode.AUTO, spacing=Space.SM, controls=controls)
    chips: list[ft.Control] = [_source_menu(shell), _history_menu(shell)] if compact else []
    chips += [
        ft.Chip(
            label=label,
            selected=state.scope == key,
            show_checkmark=False,
            on_select=lambda _e, key=key: store.set_scope(key),
        )
        for label, key in options.scope_items()
        if key in supported
    ]
    choices = store.sort_choices()
    current = next((label for label, key in choices if key == state.sort), choices[0][0])
    chips.append(
        ft.PopupMenuButton(
            tooltip=tr("Sort", "排序", "並べ替え"),
            content=ft.Container(
                padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.SM - 2),
                border_radius=Radius.CHIP,
                border=ft.Border.all(1, palette_for(shell.page).outline_variant),
                content=ft.Row(tight=True, spacing=Space.XS, controls=[
                    ft.Icon(AppIcon.SORT, size=Size.ICON_SM),
                    ft.Text(current, style=text_style(TYPE.label)),
                ]),
            ),
            items=[
                ft.PopupMenuItem(content=label, checked=key == state.sort, on_click=lambda _e, key=key: store.set_sort(key))
                for label, key in choices
            ],
        )
    )
    post_filter = state.post_filter
    chips.append(
        ft.Chip(
            label=post_filter_text.button_text(post_filter),
            leading=ft.Icon(AppIcon.FILTER, size=Size.ICON_SM),
            selected=post_filter.is_active(),
            show_checkmark=False,
            tooltip=post_filter_text.button_tooltip(),
            disabled=store.grid_only(),
            on_click=lambda _e: open_filter_sheet(shell, store.state.post_filter, store.set_post_filter),
        )
    )
    return ft.Row(spacing=Space.SM, scroll=ft.ScrollMode.AUTO, vertical_alignment=ft.CrossAxisAlignment.CENTER,
                  controls=chips)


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


@ft.component
def SearchPage(destination: str, path: str):
    shell = use_shell()
    state = shell.search.state
    subscribe(state)

    def first_visit() -> None:
        if not shell.search.state.searched and not shell.search.state.loading:
            shell.search.auto_search()  # opening the page shows results, as the classic page does

    ft.use_effect(first_visit, [])
    # Options hidden: the header leaves while the covers scroll down and returns on the way up.
    collapsed, on_scroll = use_scroll_collapse(reveal_on_scroll_up=True, enabled=not state.options_open)
    body = ft.Column(
        expand=True,
        spacing=Space.SM,
        controls=[
            Suggestions(key="suggestions"),
            *([OptionsRow(key="options")] if state.options_open else []),
            StatusLine(key="status"),
            *([SelectionBar(key="selection")] if state.selecting else []),
            Results(on_scroll, key="results"),
        ],
    )
    return PageFrame(title=routes.label(routes.SEARCH), body=body, title_content=QueryBar(key="query"),
                     compact_header=True, hide_header=collapsed)
