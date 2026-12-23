"""Search field, paging shortcuts and filters for the active provider."""
from __future__ import annotations

import flet as ft

from ....core import asmr, dlsite, hanime1, providers
from ....i18n import tr
from ....presentation.search import options
from ....presentation.search import post_filter_text
from ... import layout
from ...components.field_clear import clear_suffix
from ...components.media_library_picker import library_button
from ...components.quick_search import quick_search_button
from ...components.filter_sheet import open_filter_sheet
from ...components.cover_size import PerRowMenu
from ...icons import AppIcon, StateIcon
from ...services.dialogs import prompt_text
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import filled_icon_style, palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from .elsewhere import offer
from .filters import HanimeOptions, compact_filters, option_line, size_in_options, sort_controls

# ── query bar ────────────────────────────────────────────────────────────────
#
# One row in the page header carries everything needed while the options are hidden
# (maintainer, 2026-12-05): source, keyword, search, history, the pager (its number jumps
# to a page), videos per row and the "all options" toggle.  The options row (scope, sort,
# filter) shows under it while open.  With the options hidden, scrolling the covers down
# hides the whole header; scrolling back up brings it back.


def _source_in_header(view) -> bool:
    # Leave room for text after the rail, pager, history and cover-size controls.
    return view.width_class != layout.WIDTH_COMPACT and view.body_width() >= 670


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
                controls=[ft.Text(tr("Site search", "站内", "サイト内") if state.source == options.SOURCE_IWARA
                                  and shell.state.layout.nav_mode == layout.NAV_BAR  # the site's name is beside it
                                  else options.source_label(state.source, short=True), style=text_style(TYPE.label)),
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


def _open_link_button(shell, link):
    site = providers.BROWSE_SITES[link.site]
    name = site.label
    label = tr(f"Open on {name}", f"在 {name} 打开", f"{name} で開く")
    return ft.FilledButton(key="open-link", content=label, icon=AppIcon.LINK,
                           on_click=lambda _e: shell.page.run_task(shell.search.submit))


@ft.component
def QueryBar():
    shell = use_shell()
    store = shell.search
    state = store.state
    subscribe(state)
    view = shell.state.layout
    compact = view.width_class == layout.WIDTH_COMPACT
    wide = view.body_width() >= 725
    link = store.link_target()

    async def submit(_e=None) -> None:
        await store.submit()

    hint = options.keyword_placeholder(state.scope)
    if state.source in providers.MEDIA_SERVERS:
        hint = {"authors": tr("Person's name…", "人物名称…", "人物の名前…"),
                "playlists": tr("Series, album or folder name…", "剧集、专辑或文件夹名…", "シリーズ・アルバム・フォルダー名…")}.get(
            state.scope, tr("Title…", "标题…", "タイトル…"))
    elif state.source in providers.AUDIO_WORKS:
        hint = {"authors": tr("Circle or voice actor…", "社团或声优名…", "サークル・声優名…"),
                "tags": options.keyword_placeholder("tags")}.get(
            state.scope, tr("Title, RJ code or link…", "标题、RJ 号或链接…", "タイトル、RJ 番号、リンク…"))
    elif state.scope == "videos" or state.source == hanime1.SOURCE:
        hint = (tr("Keyword or link", "关键词或链接", "キーワード・リンク") if not wide else
                tr("Keyword, creator or link…", "关键词、作者或链接…", "キーワード、作者、リンク…")
                if state.source == hanime1.SOURCE else
                tr("Keyword, title or link…", "关键词、标题或链接…", "キーワード、タイトル、リンク…"))
    if compact and view.content_width < 360 and (state.scope == "videos" or state.source == hanime1.SOURCE):
        hint = tr("Search or link", "关键词或链接", "検索・URL")
    field = ft.TextField(
        key="query-field",
        value=state.keyword,
        hint_text=hint,
        tooltip=options.scope_hint(state.scope, state.source),
        prefix_icon=quick_search_button(shell) if compact else AppIcon.SEARCH if wide else None,
        dense=True,
        expand=True,
        on_change=lambda e: store.set_keyword(e.control.value or ""),
        on_submit=submit,
        suffix=clear_suffix(lambda _e: store.set_keyword("")) if state.keyword else None,
    )
    # By paging state, not visible cards: filters may hide a whole page while more pages follow.
    paged = (not compact and state.searched
             and bool(store.cards or state.has_next or state.current_page > 0))
    if link:
        # On phones the action takes the place of the filters below the field.
        controls = [field] if compact else [field, _open_link_button(shell, link), quick_search_button(shell)]
    elif compact:
        controls = [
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
                                             style=filled_icon_style(shell.page), disabled=state.loading))
        controls = [
            *([_source_menu(shell)] if state.source not in options.OWN_SEARCH and _source_in_header(view) else []),
            field,
            search_button,
            quick_search_button(shell),
            *([_pager(shell)] if paged else []),
            *([] if size_in_options(view) and state.options_open else [PerRowMenu(view.body_width(), key="per-row")]),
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
    if shell.state.layout.width_class == layout.WIDTH_COMPACT and (link := store.link_target()):
        return ft.Row(controls=[_open_link_button(shell, link)])
    if not state.suggestions:
        chip = offer(shell)
        return ft.Row(controls=[chip]) if chip is not None else ft.Container(height=0)
    return ft.Row(
        scroll=ft.ScrollMode.AUTO,
        spacing=Space.SM,
        controls=[
            ft.Chip(label=label, tooltip=tip, leading=ft.Icon(AppIcon.TAG, size=Size.ICON_SM),
                    on_click=lambda _e, key=key: store.apply_suggestion(key))
            for key, label, tip in state.suggestions
        ],
    )


def _works_options(shell) -> ft.Control:
    """ASMR.one and DLsite Play: scope, sort, and "subtitles only" or the kind of work (the content filter
    comes from the site menu)."""
    store = shell.search
    state = store.state
    chips: list[ft.Control] = [
        ft.Chip(label=label, selected=state.scope == key, show_checkmark=False,
                on_select=lambda _e, key=key: store.set_scope(key))
        for label, key in options.scope_items(state.source)
    ]
    if state.source == dlsite.SOURCE and state.scope != "authors":
        from ....core.dlsite import purchases

        bought = purchases.loaded()
        kinds = sorted({work.kind for work in bought.works}, reverse=True) if bought else []
        chips += [ft.Chip(label=options.kind_label(kind), selected=state.genre == kind, show_checkmark=False,
                          on_select=lambda _e, kind=kind: store.set_genre("" if state.genre == kind else kind))
                  for kind in kinds if len(kinds) > 1 or state.genre == kind]
    if state.source == asmr.SOURCE and state.scope != "authors" and not asmr.is_custom():  # (Kikoeru has no such filter)
        chips.append(ft.Chip(
            label=tr("Subtitles only", "仅有字幕", "字幕ありのみ"), selected=state.subtitle,
            leading=ft.Icon(AppIcon.SUBTITLES, size=Size.ICON_SM), show_checkmark=False,
            on_select=lambda _e: store.set_subtitle(not state.subtitle),
        ))
    orders = sort_controls(shell, store.sort_choices(), state.sort, store.set_sort) if state.scope != "authors" else []
    if compact_filters(shell.state.layout):
        return option_line(shell, [*chips, *orders])
    return ft.Column(spacing=Space.XS, controls=[
        ft.Row(spacing=Space.SM, wrap=True, run_spacing=Space.XS, controls=chips),
        *([ft.Row(spacing=Space.XS, wrap=True, run_spacing=Space.XS, controls=orders)] if orders else []),
    ])


def _server_filters(shell) -> None:
    """The grid filters (watched, favorites, genres, tags, studios, years) of the library searched."""
    from ....core import mediaserver
    from ....core.mediaserver import browse
    from ...components.media_filters import open_media_filters

    store = shell.search
    state = store.state
    kind = state.source
    session = shell.media_accounts[kind]
    which = "collections" if state.scope == "playlists" else "videos"
    place = browse.Query(parent_id=state.library, types=browse.SEARCH_SCOPE_TYPES[which])

    async def show() -> None:
        try:
            values = await session.call(browse.filter_values, kind, place)
        except Exception as exc:
            notice(shell.page, "error", tr("Could not read the filters", "无法读取筛选项", "絞り込み項目を読めません"),
                   str(exc) if isinstance(exc, mediaserver.MediaServerError) else "")
            return
        current = state.media_filter if isinstance(state.media_filter, browse.Query) else browse.Query()
        open_media_filters(shell, current, values,
                           lambda query: store.set_media_filter(query if query.filtered() else None))

    shell.page.run_task(show)


def _server_options(shell) -> ft.Control:
    """Jellyfin / Emby: which library, scope, sort and the grid filters (watched, genres, tags…)."""
    from ....core.mediaserver import browse

    store = shell.search
    state = store.state
    condensed = compact_filters(shell.state.layout)
    people = state.scope == "authors"
    chips: list[ft.Control] = [
        ft.Chip(label=label, selected=state.scope == key, show_checkmark=False,
                on_select=lambda _e, key=key: store.set_scope(key))
        for label, key in options.scope_items(state.source)
    ]
    libraries = store.media_libraries()
    # One chip naming the library; the dialog lists them all (a server may hold dozens).
    places: list[ft.Control] = ([library_button(shell, libraries, state.library, store.set_library)]
                                if libraries and not people else [])
    tools: list[ft.Control] = []
    if not people:
        active = isinstance(state.media_filter, browse.Query) and state.media_filter.filtered()
        tools.append(ft.Chip(
            label=tr("Filter", "筛选", "絞り込み"), leading=ft.Icon(AppIcon.FILTER, size=Size.ICON_SM),
            selected=active, show_checkmark=False, on_click=lambda _e: _server_filters(shell)))
        if active:
            tools.append(ft.Chip(label=tr("Clear filters", "清除筛选", "絞り込みを解除"),
                                 on_click=lambda _e: store.set_media_filter(None)))
    orders = sort_controls(shell, store.sort_choices(), state.sort, store.set_sort) if not people else []
    if condensed:
        return option_line(shell, [*places, *chips, *orders, *tools])
    rows: list[ft.Control] = [ft.Row(spacing=Space.SM, wrap=True, run_spacing=Space.XS,
                                     vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                     controls=[*places, *chips, *tools])]
    if orders:
        rows.append(ft.Row(spacing=Space.XS, wrap=True, run_spacing=Space.XS, controls=orders))
    return ft.Column(spacing=Space.XS, controls=rows)


@ft.component
def OptionsRow():
    shell = use_shell()
    store = shell.search
    state = store.state
    subscribe(state)
    media = state.source in providers.MEDIA_SERVERS
    ft.use_effect(lambda: shell.page.run_task(store.load_media_libraries) if media else None,
                  [state.source, shell.media_accounts[state.source].state.epoch if media else 0])
    if state.source == hanime1.SOURCE:
        return HanimeOptions()
    if state.source in providers.AUDIO_WORKS:
        return _works_options(shell)
    if media:
        return _server_options(shell)
    supported = options.supported_scopes(state.source)
    condensed = compact_filters(shell.state.layout)
    chips: list[ft.Control] = [] if _source_in_header(shell.state.layout) else [_source_menu(shell)]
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
    orders = sort_controls(shell, choices, state.sort, store.set_sort)
    if condensed:
        chips.extend(orders)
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
    if condensed:
        return option_line(shell, chips)
    return ft.Column(spacing=Space.XS, controls=[
        ft.Row(spacing=Space.SM, wrap=True, run_spacing=Space.XS, controls=chips),
        ft.Row(spacing=Space.XS, wrap=True, run_spacing=Space.XS, controls=orders),
    ])
