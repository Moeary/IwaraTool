"""``VideoGrid``: the cover grid with selection and load-on-scroll.

Columns and tile size come from ``layout.grid_metrics``; the grid builds only
the visible tiles.  Reaching the last screen calls ``on_end_reached`` once per
length of the list (the caller loads the next page).  So does a list shorter than
the window: it cannot be scrolled.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable

import flet as ft

from ...presentation.media.cards import CardView
from ...presentation.media.cover_quality import prefer_full_covers
from .. import layout
from ..stores.app_state import use_shell
from ..theme import palette_for
from .cover_size import cover_size_available
from .status_badge import BadgeKind
from .video_card import VideoCard, text_height

END_MARGIN = 600  # px before the end that count as "reached"

# Scroll offsets by ``scroll_key``: a grid built again for the same results (back from a video's page)
# returns to where it was instead of the top.  A new search uses a new key and starts at the top.
_OFFSETS: dict[str, float] = {}
_MAX_OFFSETS = 32
RESTORE_DELAY = 0.08  # seconds for the grid's first frame before it can scroll


def remember_offset(key: str, pixels: float) -> None:
    _OFFSETS.pop(key, None)
    _OFFSETS[key] = float(pixels or 0.0)
    while len(_OFFSETS) > _MAX_OFFSETS:
        _OFFSETS.pop(next(iter(_OFFSETS)))


def saved_offset(key: str | None) -> float:
    return _OFFSETS.get(key, 0.0) if key else 0.0

# Cards are memoized: loading the next page builds only the new cards, not every card shown so far
# (P9: thousands of cards took seconds per page).  Callers pass fresh lambdas and menus on every render,
# so the cards get stable stand-ins that call the latest ones.
MemoVideoCard = ft.memo(VideoCard)


class _LatestMenu:
    """Stands in for the caller's current ``VideoMenu`` (same object across renders)."""

    def __init__(self, ref):
        self._ref = ref

    async def actions(self, card, **kwargs):
        return await self._ref.current["menu"].actions(card, **kwargs)

    async def run(self, card, action):
        return await self._ref.current["menu"].run(card, action)

    @property
    def scope(self) -> str:
        return self._ref.current["menu"].scope

    async def play(self, card):
        return await self._ref.current["menu"].play(card)

    async def choose_player(self, card):
        return await self._ref.current["menu"].choose_player(card)


def cover_size_for(shell, scale: float = 1.0, *, wide_touch: bool = False) -> float | None:
    """Read the shared width where the user can adjust it; otherwise use adaptive columns."""
    return shell.state.cover_size * scale if cover_size_available(shell, wide_touch=wide_touch) else None


@ft.component
def VideoGrid(
    cards: list[CardView],
    *,
    selected: frozenset[str] = frozenset(),
    selecting: bool = False,
    badges: dict[str, tuple[BadgeKind, str | None]] | None = None,
    unavailable: frozenset[str] = frozenset(),  # cards the site does not give: marked besides their badge
    on_open: Callable[[CardView], None] | None = None,
    on_toggle: Callable[[CardView], None] | None = None,
    on_end_reached: Callable[[], None] | None = None,
    max_width: float = layout.MAX_WIDTH_GRID,
    menu=None,
    width: float | None = None,
    cover_scale: float = 1.0,  # card_size.PANE_SCALE in a list-detail pane
    wide_touch_cover_size: bool = False,
    on_scroll: Callable[[ft.OnScrollEvent], None] | None = None,  # every scroll report (a collapsing header)
    scroll_key: str | None = None,  # keeps the scroll offset across visits (ScrollKeeper)
):
    shell = use_shell()
    state = shell.state.layout
    # ``width``: the grid sits in a pane narrower than the page body (list-detail).
    body = state.body_width(max_width) if width is None else min(width, state.body_width(max_width))
    metrics = layout.grid_metrics(body, state.width_class, text_height=text_height(),
                                  cover_size=cover_size_for(shell, cover_scale, wide_touch=wide_touch_cover_size))
    asked_at, set_asked_at = ft.use_state(-1)
    badges = badges or {}
    latest = ft.use_ref(None)
    latest.current = {"open": on_open, "toggle": on_toggle, "menu": menu}
    stable = ft.use_ref(None)
    if stable.current is None:
        stable.current = (lambda card: latest.current["open"](card), lambda card: latest.current["toggle"](card),
                          _LatestMenu(latest))
    open_card, toggle_card, menu_card = stable.current
    look = (palette_for(shell.page), shell.state.language, prefer_full_covers())  # rebuild when presentation changes
    grid_ref = ft.use_ref(None)
    mounted = ft.use_ref(False)

    def restore() -> None:
        offset = saved_offset(scroll_key)
        first, mounted.current = not mounted.current, True
        if offset <= 0 and first:
            return  # a fresh grid starts at the top anyway; a new key (another search) jumps back there

        async def jump() -> None:
            await asyncio.sleep(RESTORE_DELAY)
            grid = grid_ref.current
            if grid is None:
                return
            try:
                await grid.scroll_to(offset=offset, duration=0)
            except Exception:  # unmounted meanwhile
                pass

        shell.page.run_task(jump)

    ft.use_effect(restore, [scroll_key])

    def scrolled(e: ft.OnScrollEvent) -> None:
        if scroll_key:
            remember_offset(scroll_key, e.pixels)
        if on_scroll is not None:
            on_scroll(e)
        if on_end_reached is None or asked_at == len(cards):
            return
        if e.max_scroll_extent and e.pixels >= e.max_scroll_extent - END_MARGIN:
            set_asked_at(len(cards))
            on_end_reached()

    short = metrics.content_height(len(cards)) < state.height

    def go_on() -> None:
        if short and on_end_reached is not None and asked_at != len(cards):
            set_asked_at(len(cards))
            on_end_reached()

    ft.use_effect(go_on, [short, len(cards), on_end_reached is not None])

    grid = ft.GridView(
        expand=True,
        runs_count=metrics.columns,
        child_aspect_ratio=metrics.child_aspect_ratio,
        spacing=metrics.gap,
        run_spacing=metrics.gap,
        build_controls_on_demand=True,
        on_scroll=scrolled if on_end_reached or on_scroll or scroll_key else None,
        scroll_interval=100,
        controls=[
            MemoVideoCard(
                card,
                metrics.tile_width,
                shell.page,
                selected=card.key in selected,
                selecting=selecting,
                touch=state.is_touch,
                badge=badges.get(card.key),
                unavailable=card.key in unavailable,
                on_open=open_card if on_open else None,
                on_toggle=toggle_card if on_toggle else None,
                menu=menu_card if menu else None,
                look=look,
                key=card.key,
            )
            for card in cards
        ],
    )
    grid_ref.current = grid
    return grid
