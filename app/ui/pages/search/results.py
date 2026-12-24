"""Search result cards, their actions and status messages."""
from __future__ import annotations

from functools import partial

import flet as ft

from ....core import dlsite, mediaserver, providers
from ....i18n import tr
from ....presentation.media.cards import KIND_AUTHOR, KIND_IMAGE, KIND_PLAYLIST, CardView
from ....presentation.search import options
from ... import layout, routes
from ...components.dlsite_account import SignInPrompt as PlaySignIn
from ...components.download_badges import card_badges
from ...components.media_items import SignInPrompt as ServerSignIn, card_menu
from ...components.video_actions import VideoMenu
from ...components.video_grid import VideoGrid
from ...icons import AppIcon
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Size, Space
from .elsewhere import elsewhere

SCOPE = "search"

# ── results ──────────────────────────────────────────────────────────────────


@ft.component
def StatusLine():
    """Failures and slow steps only; result counts were dropped to leave room for the covers."""
    shell = use_shell()
    store = shell.search
    state = store.state
    subscribe(state)
    text = store.notice_text()
    if state.searched and not state.loading and (not store.cards or store.missed and _compact(shell)):
        text = ""  # the page says it where the results are missing
    busy = state.loading and bool(store.cards)  # paging: the old page stays until the new one arrives
    if not text and not busy:
        return ft.Container(height=0)
    controls: list[ft.Control] = []
    if busy:
        controls.append(ft.ProgressBar())
    if text:
        controls.append(_missed(shell) if store.missed else _status(shell, text))
    return ft.Column(spacing=Space.XS, controls=controls)


def _compact(shell) -> bool:
    """Scrolling on brings more results, rather than the pager."""
    return shell.state.layout.width_class == layout.WIDTH_COMPACT


def _status(shell, text: str, **kwargs) -> ft.Text:
    return ft.Text(text, style=text_style(TYPE.meta, color=palette_for(shell.page).on_surface_variant), max_lines=2,
                   overflow=ft.TextOverflow.ELLIPSIS, selectable=True, **kwargs)


def _missed(shell) -> ft.Row:
    """A further page did not come: why, and the way to ask for it again."""
    store = shell.search
    return ft.Row(controls=[
        _status(shell, store.notice_text(), expand=True),
        ft.TextButton(content=tr("Retry", "重试", "再試行"), icon=AppIcon.REFRESH,
                      on_click=lambda _e: shell.page.run_task(store.retry)),
    ])


def _nothing_new(shell) -> ft.Row:
    return ft.Row(controls=[
        _status(shell, tr("Nothing on the next pages fits.", "后面几页没有符合条件的结果。", "次の数ページに条件に合う結果はありません。"),
                expand=True),
        ft.TextButton(content=_go_on_text(), icon=AppIcon.SEARCH, on_click=lambda _e: _go_on(shell)),
    ])


def _go_on_text() -> str:
    return tr("Look further", "继续找", "さらに探す")


def _go_on(shell) -> None:
    shell.page.run_task(shell.search.load_more if _compact(shell) else shell.search.next_with_results)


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
def Results(on_scroll=None):
    shell = use_shell()
    store = shell.search
    state = store.state
    subscribe(state)
    subscribe(shell.tasks.index)  # queue badges follow tasks coming and going
    subscribe(shell.dlsite_account.state)

    if state.source == dlsite.SOURCE and not shell.dlsite_account.signed_in:
        return PlaySignIn()  # only an account's purchases are there to be found
    if state.source in mediaserver.KINDS and not shell.state.server_names.get(state.source):
        return ServerSignIn(state.source, key=state.source)
    if not store.cards and state.loading:
        return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
    if not state.searched:
        if state.source in options.OWN_SEARCH or state.scope != "videos":
            return _empty(AppIcon.SEARCH, options.scope_hint(state.scope, state.source))
        return _empty(AppIcon.SEARCH, tr("Search Iwara or Oreno3D, or leave the box empty to browse the latest videos.",
                                         "搜索 Iwara 或 Oreno3D；留空直接搜索可浏览最新视频。",
                                         "Iwara または Oreno3D を検索します。空欄なら最新の動画を表示します。"))
    if not store.cards:
        if store.notice_text():
            again = store.retry if store.missed else partial(store.search, record=False)
            return _empty(AppIcon.REFRESH, store.notice_text(),
                          ft.OutlinedButton(content=tr("Retry", "重试", "再試行"), on_click=lambda _e: shell.page.run_task(again)))
        if state.has_next:  # a filter or the rating left nothing of what was read so far
            return _empty(AppIcon.SEARCH, tr("Nothing on the pages looked at so far fits.", "看过的几页里没有符合条件的结果。",
                                             "これまでのページに条件に合う結果はありません。"),
                          ft.OutlinedButton(content=_go_on_text(), on_click=lambda _e: _go_on(shell)))
        return _empty(AppIcon.EMPTY, tr("Nothing found", "没有找到结果", "見つかりませんでした"), elsewhere(shell))

    def open_card(card: CardView) -> None:
        item = store.items.get(card.key)
        if mediaserver.kind_of(card.cover_key):  # a Jellyfin / Emby item, person or collection: its own page
            shell.open(routes.route(routes.DETAIL, "video", card.cover_key))
        elif card.kind == KIND_AUTHOR and state.source in providers.AUDIO_WORKS:
            shell.open_search(lambda: store.search_for(
                state.source, str(getattr(item, "raw", {}).get("keyword") or card.title)))
        elif card.kind == KIND_AUTHOR:
            shell.open(routes.route(routes.AUTHOR, getattr(item, "username", "") or card.cover_key))
        elif card.kind == KIND_PLAYLIST:
            shell.open_search(lambda: store.search_for(
                options.SOURCE_IWARA, getattr(item, "source_url", "") or card.cover_key, "playlists"))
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
        result = await store.resolve_one(item)
        if result is None or shell.state.path != routes.route(routes.SEARCH):
            return
        history_id, error = result
        if history_id:
            shell.details.remember(item, history_id)
            shell.open(routes.route(routes.DETAIL, "video", history_id))
        else:
            notice(shell.page, "warning", tr("Not found on Iwara", "未在 Iwara 上找到", "Iwara で見つかりません"),
                   error)

    compact = _compact(shell)

    def end_reached() -> None:
        shell.page.run_task(store.load_more)

    grid = VideoGrid(
        store.cards,
        selected=state.selected,
        selecting=state.selecting,
        badges=card_badges(shell, store.cards, store.statuses),
        on_open=open_card,
        on_toggle=store.toggle,
        on_end_reached=end_reached if compact and state.has_next else None,
        # A Jellyfin / Emby result plays, opens and links through the server's own menu.
        menu=(card_menu(shell, SCOPE) if state.source in mediaserver.KINDS
              else VideoMenu(shell, scope=SCOPE, item_for=lambda c: store.items.get(c.key), on_select=store.toggle)),
        wide_touch_cover_size=True,
        on_scroll=on_scroll,
        scroll_key=store.scroll_key,  # back from a video's page: where it was, not the top
    )
    if compact and (state.loading or store.missed or store.nothing_new):  # below the last result, where one waits for more
        ring = ft.Row([ft.ProgressRing(width=Size.ICON_LG, height=Size.ICON_LG)], alignment=ft.MainAxisAlignment.CENTER)
        return ft.Column(expand=True, spacing=Space.SM, controls=[
            grid, ring if state.loading else _missed(shell) if store.missed else _nothing_new(shell)])
    return grid
