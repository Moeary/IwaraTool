"""A ``FeedSection`` tab as a full grid, page after page (Home "More ›", the author page).

Pages come from ``core.home.loading.load_feed_page`` off the loop; scrolling
near the end asks for the next one.  Cards can be selected and queued through
the ``DownloadSheet``.
"""
from __future__ import annotations

import asyncio

import flet as ft

from ...core import site as sites
from ...core.home.feed import BROWSE_PAGE_LIMIT, FeedSection
from ...core.home.loading import load_feed_page
from ...core.search.personal import CollectionError, CollectionPage
from ...i18n import tr
from ...presentation.home import section_feed as rules
from ...presentation.media.cards import CardView
from .. import routes
from ..icons import AppIcon
from ..stores.app_state import subscribe, use_shell
from ..stores.collection import CollectionStore
from ..theme import text_style
from ..tokens import TYPE, Space
from .download_badges import card_badges
from .download_sheet import open_download_sheet
from .selection_bar import SelectionBar
from .video_actions import VideoMenu
from .video_grid import VideoGrid


def open_post(shell, card: CardView, videos: dict) -> None:
    shell.details.remember(videos.get(card.key), card.cover_key)
    kind = "image" if card.kind == "image" else "video"
    shell.open(routes.route(routes.DETAIL, kind, card.cover_key))


@ft.component
def FeedGrid(section: FeedSection, tab_id: str, rating: str, scope: str, on_scroll=None):
    shell = use_shell()
    store, _ = ft.use_state(lambda: CollectionStore(shell, shell.home.manager))
    state = store.state
    subscribe(state)
    subscribe(shell.tasks.index)
    tab = section.tab(tab_id)
    site = shell.state.site
    key = (section.id, tab.id, tab.value, rating, site)

    async def fetch(page: int) -> CollectionPage:
        with sites.site_scope(site):
            result = await asyncio.to_thread(
                load_feed_page, shell.home.manager, tab.kind, tab.request_params(rating), page, BROWSE_PAGE_LIMIT,
                mode=tab.mode, value=tab.value, rating=rating,
            )
        if result.error:
            raise CollectionError(tr("Could not load posts.", "作品加载失败。", "作品を読み込めませんでした。"))
        return CollectionPage(result.items, page + 1 if result.has_more else None)

    def mount():
        shell.page.run_task(store.visit, key, fetch)
        return store.clear

    def refresh_marks():
        if store.key == key and state.loaded:
            shell.page.run_task(store.refresh_statuses)

    ft.use_effect(mount, list(key))
    ft.use_effect(refresh_marks, [shell.state.download_marks_revision])

    def more(_e=None):
        shell.page.run_task(store.load, state.loaded)

    if store.key != key or not store.cards and state.loading:
        return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())

    selected = state.selected
    candidates = [v for k, v in store.items.items() if not selected or k in selected]
    ids = set(rules.queueable_ids(candidates))
    chosen = [v for v in candidates if v.video_id in ids]

    def queue() -> None:
        if not chosen:
            return

        async def confirmed(rule_id: str) -> None:
            if store.key != key or selected != state.selected:
                return
            result = await shell.downloads.stage_videos(chosen, rule_id=rule_id, label=section.title)
            if (result.get("staged") or result.get("direct")) and selected == state.selected:
                store.clear_selection()

        open_download_sheet(shell, scope=scope, title=rules.queue_text(len(selected), len(chosen)), summary=section.title,
                            on_confirm=confirmed)

    bar: list[ft.Control] = []
    if tab.kind == "video" and store.cards:
        count = len(chosen)
        if state.selected:
            bar.append(SelectionBar(store, scope, on_download=queue, can_download=bool(count)))
        elif shell.caps.downloads:
            bar.append(ft.Row(controls=[ft.FilledTonalButton(
                content=rules.queue_text(0, count), icon=AppIcon.DOWNLOAD, disabled=count == 0, on_click=lambda _e: queue())]))
    if state.error:
        bar.append(ft.Row(controls=[
            ft.Text(state.error, style=text_style(TYPE.body), expand=True),
            ft.TextButton(content=rules.retry_text(), icon=AppIcon.REFRESH, on_click=more),
        ]))
    if not store.cards:
        empty = (ft.TextButton(content=tr("Load more", "加载更多", "もっと見る"), on_click=more)
                 if store.next_page is not None else ft.Text(rules.empty_text(), style=text_style(TYPE.body)))
        return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=bar[0] if bar else empty)
    grid = VideoGrid(
        store.cards, selected=state.selected, selecting=state.selecting,
        badges=card_badges(shell, store.cards, store.statuses),
        on_open=lambda c: open_post(shell, c, store.items), on_toggle=store.toggle,
        menu=VideoMenu(shell, scope=scope, item_for=lambda c: store.items.get(c.key), on_select=store.toggle),
        on_end_reached=more if store.next_page is not None and not state.error and not state.loading else None,
        on_scroll=on_scroll, scroll_key=store.scroll_key,
    )
    return ft.Column(expand=True, spacing=Space.SM, controls=[*bar, grid])
