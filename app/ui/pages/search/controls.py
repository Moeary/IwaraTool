"""Search field, paging shortcuts and filters for the active provider."""
from __future__ import annotations

import flet as ft

from ....core import hanime1
from ....core.hanime1.catalog import Refinements
from ....i18n import tr
from ....presentation.search import options
from ....presentation.search.hanime import genre_label
from ....presentation.search import post_filter_text
from ....presentation.search.history_entries import search_history_label
from ... import layout, routes
from ...components.field_clear import clear_suffix
from ...components.filter_sheet import open_filter_sheet
from ...components.cover_size import PerRowMenu
from ...icons import AppIcon, StateIcon
from ...services.dialogs import prompt_text
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from .categories import picker, selected_filters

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
