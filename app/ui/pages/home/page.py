"""Home: rows of covers, each with its own tabs, age and refresh.

Phones get a horizontal shelf per row (a third card peeks out to show it
scrolls); wider windows show two rows of the cover grid.  "More ›" opens the
row in Search, or for the account feed a full grid at ``/home/<row>/<tab>``.
"""
from __future__ import annotations

import flet as ft

from ....core import hanime1, providers
from ....core.home.feed import MODE_AUTHOR
from ....i18n import tr
from ....presentation.home import hanime as hanime_layout
from ....presentation.home import section_feed as rules
from ....presentation.media.cards import CardView
from ... import layout, routes
from ...components.download_badges import card_badges
from ...components.download_sheet import open_download_sheet
from ...components.feed_grid import FeedGrid
from ...components.cover_size import CoverSizeSlider
from ...components.page_frame import PageFrame
from ...components.selection_bar import SelectionBar
from ...components.video_actions import VideoMenu
from ...components.video_card import VideoCard, text_height
from ...components.video_grid import cover_size_for
from ...icons import AppIcon, StateIcon
from ...stores.app_state import subscribe, use_shell
from ...stores.home import RowControls
from ...stores.works_home import UNPLAYED
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from ..collection import centered
from .continue_row import continue_row, use_continue

SCOPE = "home"
SHELF_CARD = 168  # dp, phones (7.1)


def open_card(shell, card: CardView, videos: dict | None = None) -> None:
    shell.details.remember((videos or {}).get(card.key))
    kind = "image" if card.kind == "image" else "video"
    shell.open(routes.route(routes.DETAIL, kind, card.cover_key))


def show_more(shell, row: RowControls) -> None:
    tab = row.feed.tab
    if getattr(shell.state, "media_server", ""):
        from .media import show_more as media_more

        media_more(shell, row)
        return
    if site := getattr(shell.state, "works", ""):
        params = dict(tab.params)
        shell.open_search(lambda: shell.search.browse_works(
            site, sort=params.get("sort", ""), subtitle=bool(params.get("subtitle"))), options_open=True)
        return
    if shell.state.hanime:
        if tab.needs_login:
            updates = shell.hanime_feeds["updates"]
            if updates.key[2:] not in ((), ("",)) or updates.state.query:
                updates.clear()
            shell.open(routes.route(routes.SUBSCRIPTIONS))
        else:
            shell.open_search(lambda: shell.search.browse_hanime(
                keyword=tab.value, genre=dict(tab.params)["genre"], sort=tab.sort), options_open=True)
        return
    if not tab.opens_in_search:
        shell.open(routes.route(routes.HOME, row.section.id, tab.id))
        return
    if tab.mode == MODE_AUTHOR:
        shell.open(routes.route(routes.AUTHOR, tab.value))
        return
    shell.open_search(lambda: shell.search.apply_history({"source": "iwara", **tab.search_request()}))


def _shown(shell, row: RowControls):
    view = shell.state.layout
    if view.width_class == layout.WIDTH_COMPACT:
        return row.state.cards
    metrics = layout.grid_metrics(view.body_width(), view.width_class, text_height=text_height(),
                                  cover_size=cover_size_for(shell))
    return row.state.cards[: metrics.columns * row.store.preview_lines]


def _queueable(shell, row: RowControls) -> list:
    if row.state.selected:
        return row.queueable()
    shown = {card.history_id for card in _shown(shell, row)}
    return [video for video in row.queueable() if video.video_id in shown]


def queue_row(shell, row: RowControls) -> None:
    videos = _queueable(shell, row)
    if not videos:
        return

    site, selected = shell.state.browse_site, row.state.selected

    async def confirmed(rule_id: str) -> None:
        if site != shell.state.browse_site or selected != row.state.selected:
            return
        result = await shell.downloads.stage_videos(videos, rule_id=rule_id, label=row.section.title)
        if (result.get("staged") or result.get("direct")) and selected == row.state.selected:
            row.clear_selection()

    open_download_sheet(
        shell,
        scope=SCOPE,
        title=rules.queue_text(len(row.state.selected), len(videos)),
        summary=row.section.title,
        on_confirm=confirmed,
    )


# ── one row ──────────────────────────────────────────────────────────────────


def _title(row: RowControls, compact: bool) -> str:
    title = row.section.title
    if compact and row.feed.tab.needs_login and title == hanime_layout.mode_label(hanime_layout.UPDATES):
        return tr("Following", "订阅更新", "購読の新着")
    return title


def _header(shell, row: RowControls, compact: bool) -> ft.Control:
    state = row.state
    palette = palette_for(shell.page)
    tabs = row.section.tabs
    fold = ft.Container(
        content=ft.Row(tight=True, spacing=Space.XS, controls=[
            ft.Text(_title(row, compact), style=text_style(TYPE.section_title_compact if compact else TYPE.section_title),
                    max_lines=1, overflow=ft.TextOverflow.ELLIPSIS, expand=True, expand_loose=True),
            ft.Icon(StateIcon.EXPAND.rest if state.collapsed else StateIcon.EXPAND.active, size=Size.ICON,
                    color=palette.on_surface_variant),
        ]),
        padding=ft.Padding.symmetric(vertical=Space.XS),
        border_radius=Radius.CONTROL,
        ink=True,
        tooltip=rules.fold_tooltip(state.collapsed),
        on_click=lambda _e: row.toggle_fold(),
    )
    menu_items = [
        ft.PopupMenuItem(content=rules.refresh_tooltip(False), icon=AppIcon.REFRESH,
                         on_click=lambda _e: shell.page.run_task(row.reload, True)),
    ]
    if (row.feed.tab.kind == "video" and shell.caps.downloads and not state.selected
            and shell.state.provider not in providers.ONLINE_ONLY):
        count = len(_queueable(shell, row))
        menu_items.insert(0, ft.PopupMenuItem(content=rules.queue_text(len(state.selected), count), icon=AppIcon.DOWNLOAD,
                                              disabled=count == 0, on_click=lambda _e: queue_row(shell, row)))
    trailing: list[ft.Control] = []
    if state.busy:
        trailing.append(ft.ProgressRing(width=Size.ICON_SM, height=Size.ICON_SM, stroke_width=2))
    elif state.age and not compact:
        trailing.append(ft.Text(state.age, style=text_style(TYPE.meta, color=palette.on_surface_variant),
                                tooltip=state.age_tooltip or None))
    if state.pending:
        trailing.append(ft.TextButton(content=rules.new_posts_text(), on_click=lambda _e: row.apply_pending()))
    trailing.append(ft.PopupMenuButton(icon=AppIcon.MORE, tooltip=tr("More", "更多", "その他"), items=menu_items))
    if row.section.id != UNPLAYED:  # (Search cannot ask the play history)
        trailing.append(ft.TextButton(key=f"more-{row.section.id}", content=(
            tr("More ›", "查看更多 ›", "もっと見る ›") if compact or shell.state.media_server else row.feed.more_text()),
            on_click=lambda _e: show_more(shell, row)))
    rows: list[ft.Control] = [ft.Row(
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=Space.XS,
        controls=[ft.Container(expand=True, content=fold), *trailing],
    )]
    if len(tabs) > 1 and not state.collapsed:
        rows.append(ft.Row(scroll=ft.ScrollMode.AUTO, spacing=Space.SM, controls=[
            ft.Chip(label=tab.label, selected=tab.id == state.tab_id, show_checkmark=False,
                    on_select=lambda _e, tab_id=tab.id: row.select_tab(tab_id))
            for tab in tabs
        ]))
    if state.selected:
        rows.append(SelectionBar(row, SCOPE, on_download=lambda: queue_row(shell, row),
                                 can_download=bool(row.queueable()), on_select_all=lambda: row.select_shown(_shown(shell, row))))
    return ft.Column(spacing=Space.XS, controls=rows)


def _message(shell, row: RowControls) -> ft.Control:
    state = row.state
    palette = palette_for(shell.page)
    controls: list[ft.Control] = [ft.Text(state.message, style=text_style(TYPE.body, color=palette.on_surface_variant))]
    if state.retry:
        controls.append(ft.OutlinedButton(content=rules.retry_text(), icon=AppIcon.REFRESH,
                                          on_click=lambda _e: shell.page.run_task(row.reload, True)))
    if state.loading:
        controls.insert(0, ft.ProgressRing(width=Size.ICON_LG, height=Size.ICON_LG))
    return ft.Container(padding=ft.Padding.symmetric(vertical=Space.LG), content=ft.Row(
        wrap=True, spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=controls))


def _sign_in(shell) -> None:
    if shell.state.media_server:
        from ...components.media_server_account import open_login

        open_login(shell, shell.state.media_server)
    else:
        shell.open_account()


@ft.component
def HomeRowView(row: RowControls):
    shell = use_shell()
    state = row.state
    subscribe(state)
    subscribe(shell.tasks.index)
    view = shell.state.layout
    compact = view.width_class == layout.WIDTH_COMPACT
    if state.login_required and not state.collapsed:
        label = rules.login_button_text()
        return ft.Row(spacing=Space.SM, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Text(_title(row, compact), style=text_style(TYPE.section_title_compact), expand=True,
                    max_lines=1, overflow=ft.TextOverflow.ELLIPSIS, tooltip=state.message),
            ft.TextButton(content=tr("Sign in", "登录", "ログイン") if compact else label, icon=AppIcon.LOGIN,
                          tooltip=label, on_click=lambda _e: _sign_in(shell)),
        ])
    header = _header(shell, row, compact)
    if state.collapsed:
        return header
    if not state.cards:
        return ft.Column(spacing=Space.SM, controls=[header, _message(shell, row)])

    media = bool(shell.state.media_server)
    badges = {} if media else card_badges(shell, state.cards, row.statuses)
    if media:
        from ...stores.media_home import CONTINUE, section_kind
        from .media import card_menu

        menu = card_menu(shell, resume=section_kind(row.section) == CONTINUE,
                         on_change=lambda: shell.page.run_task(row.reload, True))
    else:
        menu = VideoMenu(shell, scope=SCOPE, item_for=lambda c: row.videos.get(c.key), on_select=row.toggle)

    def card(item: CardView, width: float) -> ft.Control:
        return VideoCard(item, width, shell.page, selected=item.key in state.selected, selecting=bool(state.selected),
                         touch=view.is_touch, on_open=lambda c: open_card(shell, c, row.videos), on_toggle=row.toggle,
                         menu=menu, badge=badges.get(item.key), key=item.key)

    if compact:
        height = SHELF_CARD * 9 / 16 + text_height()
        body: ft.Control = ft.ListView(
            horizontal=True,
            height=height,
            spacing=Space.MD,
            build_controls_on_demand=True,
            controls=[card(item, SHELF_CARD) for item in state.cards],
        )
    else:
        metrics = layout.grid_metrics(view.body_width(), view.width_class, text_height=text_height(),
                                      cover_size=cover_size_for(shell))
        shown = _shown(shell, row)
        body = ft.Column(spacing=metrics.gap, controls=[
            ft.Row(spacing=metrics.gap, vertical_alignment=ft.CrossAxisAlignment.START,
                   controls=[card(item, metrics.tile_width) for item in shown[start:start + metrics.columns]])
            for start in range(0, len(shown), metrics.columns)
        ])
    return ft.Column(spacing=Space.SM, controls=[header, body])


# ── the page ─────────────────────────────────────────────────────────────────


@ft.component
def HomeFeed(provider: str):
    # The site comes in as an argument: a feed still queued to redraw after the site changed
    # must not read the new site and call another set of hooks than it mounted with.
    shell = use_shell()
    store = shell.homes[provider]
    media_server = provider if provider in providers.MEDIA_SERVERS else ""
    subscribe(shell.hanime_account.state)
    login_epoch = shell.hanime_account.state.epoch if provider == hanime1.SOURCE else 0
    if media_server or provider == providers.DLSITE:
        session = shell.site_session(provider)
        subscribe(session.state)
        login_epoch = session.state.epoch
    if media_server:
        subscribe(store.view)

    def first_show() -> None:
        store.refresh_ages()
        store.run(store.reload_all)

    ft.use_effect(first_show, [shell.state.home_revision, login_epoch])
    resumable = use_continue(shell, provider)
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT
    customize_text = tr("Customize Home", "自定义首页", "ホームをカスタマイズ")
    customizable = provider not in providers.AUDIO_WORKS  # (the rows of the audio works' sites are fixed)

    def customize(_e) -> None:
        shell.open(routes.route(routes.SETTINGS, "rows", provider))

    menu = ft.PopupMenuButton(
        icon=AppIcon.MORE,
        tooltip=tr("More", "更多", "その他"),
        items=[
            *([ft.PopupMenuItem(content=customize_text, icon=AppIcon.TUNE, on_click=customize)]
              if compact and customizable else []),
            ft.PopupMenuItem(content=tr("Refresh all", "全部刷新", "すべて更新"), icon=AppIcon.REFRESH,
                             on_click=lambda _e: shell.page.run_task(store.reload_all, True)),
            ft.PopupMenuItem(content=tr("Fold all", "全部折叠", "すべて折りたたむ"), icon=StateIcon.EXPAND.active,
                             on_click=lambda _e: store.fold_all(True)),
            ft.PopupMenuItem(content=tr("Unfold all", "全部展开", "すべて展開"), icon=StateIcon.EXPAND.rest,
                             on_click=lambda _e: store.fold_all(False)),
        ],
    )
    if media_server and not shell.media_accounts[media_server].signed_in:
        from .media import SignInPrompt

        return PageFrame(title=routes.label(routes.HOME), body=SignInPrompt(media_server))
    if provider == providers.DLSITE and not shell.dlsite_account.signed_in:
        from ...components.dlsite_account import SignInPrompt as PlayPrompt

        return PageFrame(title=routes.label(routes.HOME), body=PlayPrompt())
    body = ft.ListView(
        expand=True,
        spacing=Space.XL if not compact else Space.LG,
        padding=ft.Padding.only(bottom=Space.XL),
        # A rebuilt row is another object: a new key, so its view follows the new row's state.
        controls=[*([continue_row(shell, provider, resumable)] if resumable else []),
                  *[HomeRowView(row, key=f"{row.section.id}:{store.revision}" if media_server else row.section.id)
                    for row in store.visible_rows()]],
    )
    actions = [CoverSizeSlider(), *([ft.IconButton(icon=AppIcon.TUNE, tooltip=customize_text, key="customize-home",
                                                   on_click=customize)] if customizable and not compact else []), menu]
    return PageFrame(title=routes.label(routes.HOME), body=body, actions=actions)


def no_such_row() -> ft.Control:
    """An address kept from before the row was taken off the home page (a bookmark of the NAS page, a restart)."""
    return PageFrame(title=routes.label(routes.HOME), body=centered(AppIcon.EMPTY, tr(
        "This row is no longer on the home page.", "首页已没有这个栏目。", "この欄はもうホームにありません。")))


@ft.component
def HomeBrowse(section_id: str, tab_id: str):
    """A row in full (the account feed has no Search equivalent): the grid, page after page."""

    shell = use_shell()
    row = shell.home.row(section_id)
    if row is None:
        return no_such_row()
    return PageFrame(title=row.section.title, body=FeedGrid(row.section, tab_id, row.feed.rating, SCOPE),
                     actions=[CoverSizeSlider()])


@ft.component
def HomePage(destination: str, path: str):
    route = routes.parse(path)
    shell = use_shell()
    if shell.state.media_server and len(route.parts) >= 2:
        from .media import ShelfPage

        return ShelfPage(route.parts[0], route.parts[1], key=f"{shell.state.media_server}:{path}")
    if shell.state.provider == providers.IWARA and len(route.parts) >= 2:
        return HomeBrowse(route.parts[0], route.parts[1])
    return HomeFeed(shell.state.provider, key=shell.state.provider)
