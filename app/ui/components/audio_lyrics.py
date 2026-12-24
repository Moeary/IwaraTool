"""The audio player's subtitle panel: every line of the track in one list that follows it and can be browsed.

Packaged apps draw it with their own control (``lyrics_view``).  What follows is for the clients without
it, a source run and the server's web page.

While the track plays the line spoken glides to the middle.  Scrolling or dragging (finger, mouse,
wheel) picks a line: a pointer and its time show beside the one in the middle, and once the list is
still the track plays from there.  A jump of more than a few lines offers the way back for a moment.

Row heights are worked out here (text width estimated, each row fixed to its height), so any line's
offset is known without asking the client, and only the rows whose highlight changes are drawn again.
"""
from __future__ import annotations

import asyncio
import unicodedata
from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
from itertools import accumulate

import flet as ft

from ...core.asmr.lyrics import Line
from ...i18n import tr
from ...presentation.formatting import _format_duration
from ..icons import AppIcon
from ..stores.app_state import subscribe, use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space

REST = 0.45  # seconds the list is still before the track plays from the line in the middle
UNDO_FOR = 6.0  # seconds the way back is offered after a jump of UNDO_LINES or more
UNDO_LINES = 3
GUTTER = 44  # each side: the pointer and the time of the line picked
GLIDE_MS = 380
# A list the mouse lets go of in motion stops within a line or so, as in ``lyrics_view.dart``: it looks for its
# line this many seconds of its speed further on, at most so many pixels; slower than FLICK the hand had stopped.
CARRY, MOST_CARRY, FLICK, STOP_MS = 0.04, 44.0, 120.0, 240
FIRST_FRAME = 0.08  # a new list needs one frame before it can scroll
CHUNK = 24  # rows drawn again together when the highlight moves
MAX_ROWS = 4  # lines of text one subtitle may take, and its translation under it
UNDER = 0.76  # the size of a translation under its line
ROW_PADDING = Space.SM
LINE_SIZE = 18
WIDEST = 720  # the lines and their gutters on a wide panel
SCROLL_REPORTS_MS = 40


def text_width(text: str, size: float) -> float:
    """About how wide ``text`` is: full-width characters take the font size, others a little over half."""
    return size * sum(1.02 if unicodedata.east_asian_width(char) in "WFA" else 0.6 for char in text)


@lru_cache(maxsize=8)
def row_layout(lines: tuple[Line, ...], width: float, size: float, leading: float) -> tuple[
        tuple[tuple[int, int], ...], tuple[float, ...], tuple[float, ...]]:
    """For each line: how many rows of text it and its translation take, its height, and the offset of its top."""
    room = max(80.0, width)

    def rows_of(text: str, points: float) -> int:
        return max(1, min(MAX_ROWS, int(text_width(text, points) * 1.04 // room) + 1)) if text else 0

    rows = tuple((rows_of(line.text, size) or 1, rows_of(line.under, size * UNDER)) for line in lines)
    heights = tuple(own * leading + under * leading * UNDER + 2 * ROW_PADDING for own, under in rows)
    return rows, heights, tuple(accumulate(heights, initial=0.0))


def line_center(tops: tuple[float, ...], index: int) -> float:
    """The scroll offset that puts line ``index`` in the middle (the list is padded by half its height)."""
    return (tops[index] + tops[index + 1]) / 2


def line_under(tops: tuple[float, ...], pixels: float) -> int:
    """The line in the middle at a scroll offset."""
    return max(0, min(len(tops) - 2, bisect_right(tops, max(0.0, pixels)) - 1))


def stopping_line(tops: tuple[float, ...], pixels: float, speed: float) -> int:
    """The line a list let go of stops on: the one there, or the next the way it was going."""
    line = line_under(tops, pixels + max(-MOST_CARRY, min(MOST_CARRY, speed * CARRY)))
    if abs(speed) < FLICK or (line_center(tops, line) - pixels) * speed >= 0:
        return line
    return max(0, min(len(tops) - 2, line + (1 if speed > 0 else -1)))


@ft.observable
@dataclass
class Browse:
    """Where the listener has scrolled to (``line`` −1: following the track)."""

    line: int = -1
    back: int = -1  # the line spoken before a jump, while the way back is offered


class Follower:
    """Keeps the list on the line spoken; moved by the listener, it plays from the line it is left on."""

    def __init__(self, page):
        self.page = page
        self.browse = Browse()
        self.view: ft.ListView | None = None
        self.tops: tuple[float, ...] = (0.0,)
        self.line = 0  # the line to follow
        self.play = None  # plays from a line (async)
        self.pixels = 0.0
        self._touched = 0  # counts the listener's moves: the last one starts the wait
        self._jumps = 0
        self._held = False  # a mouse button is down on the list
        self._scrolling = False  # a finger moves the list, rests on it or let it run on
        self._grip = 0.0  # where the mouse was last
        self._pending = 0.0  # mouse movement not sent yet
        self._sending = False

    def close(self) -> None:
        """The list is gone (another track or panel): a move still waiting plays from nowhere."""
        self._touched += 1
        self.play = None

    async def _scroll(self, offset: float, duration: int) -> None:
        try:
            await self.view.scroll_to(offset=max(0.0, offset), duration=duration, curve=ft.AnimationCurve.EASE_OUT_CUBIC)
        except Exception:  # the panel closed meanwhile
            pass

    async def follow(self, line: int, *, first: bool = False) -> None:
        """The line spoken changed (or the list is new: ``first`` jumps there without a glide)."""
        self.line = max(0, line)
        if first:
            await asyncio.sleep(FIRST_FRAME)
        if self.browse.line < 0 and self.view is not None and len(self.tops) > 1:
            await self._scroll(line_center(self.tops, min(self.line, len(self.tops) - 2)), 0 if first else GLIDE_MS)

    def on_scroll(self, event: ft.OnScrollEvent) -> None:
        kind = event.event_type
        if kind == ft.ScrollType.USER:
            if event.direction not in (None, ft.ScrollDirection.IDLE):
                self._scrolling = True
                self._moved()
            return
        self.pixels = float(event.pixels or 0.0)
        if self.browse.line < 0:
            return  # the list's own glide: it must never pick a line
        if kind == ft.ScrollType.END:
            # Only now has the finger left (one resting on the list reports nothing): the wait starts here.
            self._scrolling = False
        self._moved()

    def _moved(self) -> None:
        line = line_under(self.tops, self.pixels)
        if line != self.browse.line:
            self.browse.line = line
        if self.browse.back >= 0:
            self.browse.back = -1
        self._wait()

    def _wait(self) -> None:
        self._touched += 1
        self.page.run_task(self._rest, self._touched)

    async def _rest(self, touched: int) -> None:
        await asyncio.sleep(REST)
        if touched != self._touched or self._held or self._scrolling or self.browse.line < 0:
            return
        if self.browse.line == self.line:  # hardly moved: the track goes on as it was
            self.browse.line = -1
            await self.follow(self.line)
        else:
            await self.pick(self.browse.line)

    async def pick(self, line: int, *, undo: bool = True) -> None:
        """Play from a line and follow the track from there."""
        self._touched += 1
        before, self.line = self.line, line
        self._jumps += 1
        self.browse.line = -1
        self.browse.back = before if undo and abs(line - before) >= UNDO_LINES else -1
        if self.browse.back >= 0:
            self.page.run_task(self._drop_undo, self._jumps)
        await self.follow(line)
        if self.play is not None:
            await self.play(line)

    async def _drop_undo(self, jump: int) -> None:
        await asyncio.sleep(UNDO_FOR)
        if jump == self._jumps:
            self.browse.back = -1

    # A mouse does not drag a Flutter list: the panel moves it by hand.

    def drag_start(self, event: ft.DragStartEvent) -> None:
        self._held = True
        self._grip = float(event.global_position.y)
        self._pending = 0.0
        self._moved()

    async def drag(self, event: ft.DragUpdateEvent) -> None:
        # Positions, not the reported steps: throttled reports leave some steps out.
        y = float(event.global_position.y)
        self._pending, self._grip = self._pending + y - self._grip, y
        if self._sending:
            return  # sent together once the last move is done
        self._sending = True
        try:
            while self._pending and self.view is not None:
                moved, self._pending = self._pending, 0.0
                self.pixels = max(0.0, min(self.tops[-1], self.pixels - moved))
                await self.view.scroll_to(offset=self.pixels, duration=0)
                self._moved()
        except Exception:
            pass
        finally:
            self._sending = False

    async def drag_end(self, event: ft.DragEndEvent) -> None:
        self._held = False
        if self.view is not None and len(self.tops) > 1:
            line = stopping_line(self.tops, self.pixels, -float(event.primary_velocity or 0.0))
            self.pixels = line_center(self.tops, line)
            self._moved()
            await self._scroll(self.pixels, STOP_MS)
        self._wait()


@ft.component
def _Rows(lines, start: int, stop: int, rows, heights, active: int, near: int, style, on_pick, look):
    """Some of the lines; drawn again only when the highlight enters or leaves them (memoized)."""
    primary, quiet = look[:2]
    spoken = ft.TextStyle(size=style.size, height=style.height, weight=ft.FontWeight.W_700, color=primary)
    other = ft.TextStyle(size=style.size, height=style.height, color=ft.Colors.with_opacity(0.6, quiet))
    last = ft.TextStyle(size=style.size, height=style.height, color=quiet)  # just spoken, nothing said now
    controls = []

    def words(text: str, most: int, style: ft.TextStyle) -> ft.Control:
        return ft.Text(text, text_align=ft.TextAlign.CENTER, max_lines=most, overflow=ft.TextOverflow.ELLIPSIS, style=style)

    for index in range(start, stop):
        line, (own, under) = lines[index], rows[index]
        look_now = spoken if index == active else last if index == near else other
        content = words(line.text, own, look_now)
        if under:
            content = ft.Column(spacing=0, tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                content, words(line.under, under, look_now.copy(size=style.size * UNDER, weight=ft.FontWeight.W_500))])
        controls.append(ft.Container(
            height=heights[index], alignment=ft.Alignment.CENTER, border_radius=Radius.CONTROL,
            padding=ft.Padding.symmetric(horizontal=Space.SM), on_click=lambda _e, index=index: on_pick(index),
            content=content))
    return ft.Column(spacing=0, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, controls=controls)


_MemoRows = ft.memo(_Rows)


def way_back_label() -> str:
    """The button that takes a jump back ("{}": the time)."""
    return tr("Back to {}", "回到 {}", "{} に戻る")


@ft.component
def _Guide(follower: Follower, lines, height: float, side: float):
    """Beside the line in the middle while browsing, a pointer and its time; after a jump, the way back."""
    shell = use_shell()
    browse = follower.browse
    subscribe(browse)
    palette = palette_for(shell.page)
    if 0 <= browse.back < len(lines) and browse.line < 0:
        back = browse.back
        return ft.Stack(expand=True, controls=[ft.Container(
            left=0, right=0, bottom=Space.SM, alignment=ft.Alignment.CENTER, content=ft.FilledTonalButton(
                content=way_back_label().format(_format_duration(lines[back].start / 1000)), icon=AppIcon.UNDO,
                on_click=lambda _e: shell.page.run_task(follower.pick, back, undo=False)))])
    if not 0 <= browse.line < len(lines):
        return ft.Container(visible=False)
    edge, top = side - GUTTER, height / 2 - Size.ICON_LG / 2
    return ft.TransparentPointer(content=ft.Stack(expand=True, controls=[
        ft.Container(left=edge, width=GUTTER, top=top, height=Size.ICON_LG, alignment=ft.Alignment.CENTER,
                     content=ft.Icon(AppIcon.PLAY, size=Size.ICON_LG, color=palette.primary)),
        ft.Container(right=edge, width=GUTTER, top=top, height=Size.ICON_LG, alignment=ft.Alignment.CENTER,
                     content=ft.Text(_format_duration(lines[browse.line].start / 1000), no_wrap=True,
                                     style=text_style(TYPE.badge, color=palette.primary))),
    ]))


async def play_from(session, lines: tuple[Line, ...], index: int) -> None:
    """Play the track from one of its lines, unless another track's have taken their place (a translation of
    these is no other: it has their times)."""
    if [line.start for line in session.state.lyrics] == [line.start for line in lines]:
        await session.play_at(lines[index].start)


@ft.component
def LyricList(lines: tuple[Line, ...], active: int, near: int, width: float, height: float, look):
    """``active``: the line spoken (−1 between lines); ``near``: the last one begun, which the list stays on."""
    shell = use_shell()
    page = shell.page
    ref = ft.use_ref(None)
    if ref.current is None:
        ref.current = Follower(page)
    follower: Follower = ref.current
    size = LINE_SIZE
    leading = round(size * 1.45, 1)
    side = max(GUTTER, (width - WIDEST) / 2 + GUTTER)
    rows, heights, tops = row_layout(lines, width - 2 * side - 2 * Space.SM, size, leading)
    follower.tops = tops

    follower.play = lambda index: play_from(shell.audio, lines, index)
    ft.use_effect(lambda: follower.close, [])
    pick = ft.use_ref(None)
    if pick.current is None:  # the same function on every render: the rows stay as they are
        pick.current = lambda index: page.run_task(follower.pick, index)
    seen = ft.use_ref(None)

    async def follow() -> None:
        shape = (id(lines), width, height)
        first, seen.current = seen.current != shape, shape
        await follower.follow(near, first=first)

    ft.use_effect(follow, [near, id(lines), width, height])
    text = ft.TextStyle(size=size, height=1.45)
    chunks = [
        _MemoRows(lines, start, min(len(lines), start + CHUNK), rows, heights,
                  active if start <= active < start + CHUNK else -1, near if start <= near < start + CHUNK else -1,
                  text, pick.current, look, key=f"rows:{start}")
        for start in range(0, len(lines), CHUNK)
    ]
    view = ft.ListView(
        expand=True, controls=chunks, build_controls_on_demand=True, spacing=0,
        scroll=ft.ScrollMode.HIDDEN,
        padding=ft.Padding.symmetric(horizontal=side, vertical=height / 2),
        on_scroll=follower.on_scroll, scroll_interval=SCROLL_REPORTS_MS)
    follower.view = view
    # Lines fade out at the top and bottom edge.
    faded = ft.ShaderMask(
        blend_mode=ft.BlendMode.DST_IN,
        shader=ft.LinearGradient(begin=ft.Alignment.TOP_CENTER, end=ft.Alignment.BOTTOM_CENTER,
                                 colors=[ft.Colors.TRANSPARENT, ft.Colors.BLACK, ft.Colors.BLACK, ft.Colors.TRANSPARENT],
                                 stops=[0.0, 0.12, 0.88, 1.0]),
        content=view)
    return ft.Container(height=height, clip_behavior=ft.ClipBehavior.HARD_EDGE, content=ft.Stack(expand=True, controls=[
        # Touches scroll the list itself (the inner recognizer wins); a mouse drag comes here.
        ft.GestureDetector(
            left=0, right=0, top=0, bottom=0, drag_interval=8, content=faded,
            on_vertical_drag_start=follower.drag_start, on_vertical_drag_update=follower.drag,
            on_vertical_drag_end=follower.drag_end),
        ft.Container(left=0, right=0, top=0, bottom=0,
                     content=_Guide(follower, lines, height, side)),
    ]))


MemoLyricList = ft.memo(LyricList)
