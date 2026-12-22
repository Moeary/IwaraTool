"""The audio player's subtitle panel: every line of the track in one list that follows it and can be browsed.

Packaged apps draw it with their own control (``lyrics_view``).  What follows is for the clients without
it, a source run and the server's web page.

While the track plays the line spoken glides to the middle.  Scrolling or dragging (finger, mouse,
wheel, scrollbar) stops that and shows a guide across the middle: when the line under it is spoken,
how far into the track that is, and a button that plays from there.  A few seconds after the last
move, or with "Back to now", the list follows the track again.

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

RESUME_AFTER = 4.0  # seconds without scrolling before the list follows the track again
GLIDE_MS = 380
SETTLE = 0.12  # seconds past a glide in which its last scroll reports still arrive
FIRST_FRAME = 0.08  # a new list needs one frame before it can scroll
CHUNK = 24  # rows drawn again together when the highlight moves
MAX_ROWS = 4  # lines of text one subtitle may take
ROW_PADDING = Space.SM
SCROLL_REPORTS_MS = 40


def _text_width(text: str, size: float) -> float:
    """About how wide ``text`` is: full-width characters take the font size, others a little over half."""
    return size * sum(1.02 if unicodedata.east_asian_width(char) in "WFA" else 0.6 for char in text)


@lru_cache(maxsize=8)
def row_layout(lines: tuple[Line, ...], width: float, size: float, leading: float) -> tuple[
        tuple[int, ...], tuple[float, ...], tuple[float, ...]]:
    """For each line: how many rows of text it takes, its height, and the offset of its top."""
    room = max(80.0, width)
    rows = tuple(max(1, min(MAX_ROWS, int(_text_width(line.text, size) * 1.04 // room) + 1)) for line in lines)
    heights = tuple(count * leading + 2 * ROW_PADDING for count in rows)
    return rows, heights, tuple(accumulate(heights, initial=0.0))


def line_center(tops: tuple[float, ...], index: int) -> float:
    """The scroll offset that puts line ``index`` in the middle (the list is padded by half its height)."""
    return (tops[index] + tops[index + 1]) / 2


def line_under(tops: tuple[float, ...], pixels: float) -> int:
    """The line in the middle at a scroll offset."""
    return max(0, min(len(tops) - 2, bisect_right(tops, max(0.0, pixels)) - 1))


@ft.observable
@dataclass
class Browse:
    """Where the listener has scrolled to (``line`` −1: following the track)."""

    line: int = -1


class Follower:
    """Keeps the list on the line spoken unless the listener is looking around in it."""

    def __init__(self, page):
        self.page = page
        self.browse = Browse()
        self.view: ft.ListView | None = None
        self.tops: tuple[float, ...] = (0.0,)
        self.line = 0  # the line to follow
        self.pixels = 0.0
        self._gliding_until = 0.0
        self._touched = 0  # counts the listener's moves: the last one starts the wait
        self._held = False  # a mouse button is down on the list
        self._scrolling = False  # a finger moves the list, rests on it or let it run on
        self._grip = 0.0  # where the mouse was last
        self._pending = 0.0  # mouse movement not sent yet
        self._sending = False

    @staticmethod
    def _now() -> float:
        return asyncio.get_running_loop().time()

    async def _scroll(self, offset: float, duration: int) -> None:
        self._gliding_until = self._now() + duration / 1000 + SETTLE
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
        if kind == ft.ScrollType.END and self._scrolling:
            # Only now has the finger left (one resting on the list reports nothing): the wait starts here.
            self._scrolling = False
            self._moved()
            return
        if self.browse.line < 0 and (self._now() < self._gliding_until or kind != ft.ScrollType.UPDATE):
            return  # the list's own glide
        self._moved()

    def _moved(self) -> None:
        line = line_under(self.tops, self.pixels)
        if line != self.browse.line:
            self.browse.line = line
        self._wait()

    def _wait(self) -> None:
        self._touched += 1
        self.page.run_task(self._resume_later, self._touched)

    async def _resume_later(self, touched: int) -> None:
        await asyncio.sleep(RESUME_AFTER)
        if touched == self._touched and not self._held and not self._scrolling:
            await self.resume()

    async def resume(self) -> None:
        """Back to the line spoken."""
        self._touched += 1
        self.browse.line = -1
        await self.follow(self.line)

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
        speed = float(event.primary_velocity or 0.0)
        if abs(speed) > 250 and self.view is not None:  # a flick runs on a little
            self.pixels = max(0.0, min(self.tops[-1], self.pixels - speed * 0.22))
            try:
                await self.view.scroll_to(offset=self.pixels, duration=450, curve=ft.AnimationCurve.EASE_OUT_CUBIC)
            except Exception:
                pass
        self._wait()


@ft.component
def _Rows(lines, start: int, stop: int, rows, heights, active: int, near: int, style, on_pick, look):
    """Some of the lines; drawn again only when the highlight enters or leaves them (memoized)."""
    primary, quiet = look[:2]
    spoken = ft.TextStyle(size=style.size, height=style.height, weight=ft.FontWeight.W_700, color=primary)
    other = ft.TextStyle(size=style.size, height=style.height, color=ft.Colors.with_opacity(0.72, quiet))
    last = ft.TextStyle(size=style.size, height=style.height, color=quiet)  # just spoken, nothing said now
    controls = []
    for index in range(start, stop):
        on = index == active
        controls.append(ft.Container(
            height=heights[index], alignment=ft.Alignment.CENTER, border_radius=Radius.CONTROL,
            padding=ft.Padding.symmetric(horizontal=Space.SM), on_click=lambda _e, index=index: on_pick(index),
            content=ft.Text(lines[index].text, text_align=ft.TextAlign.CENTER, max_lines=rows[index],
                            overflow=ft.TextOverflow.ELLIPSIS, style=spoken if on else last if index == near else other)))
    return ft.Column(spacing=0, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, controls=controls)


_MemoRows = ft.memo(_Rows)


@ft.component
def _Guide(follower: Follower, lines, duration: int, width: float, height: float, on_pick):
    """The line across the middle while browsing: its time, how far in, and play from there."""
    shell = use_shell()
    browse = follower.browse
    subscribe(browse)
    palette = palette_for(shell.page)
    line = browse.line
    if not 0 <= line < len(lines):
        return ft.Container(visible=False)
    start = lines[line].start
    where = _format_duration(start / 1000)
    if duration > 0:
        where += f" / {_format_duration(duration / 1000)} · {min(100, round(start * 100 / duration))}%"
    rule = ft.Container(height=1, expand=True, bgcolor=ft.Colors.with_opacity(0.35, palette.primary))
    chip = ft.Container(
        padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=2), border_radius=Radius.BADGE,
        bgcolor=palette.primary_container,
        content=ft.Text(where, style=text_style(TYPE.badge, color=palette.on_primary_container)))
    button = Size.ICON_LG + Space.SM
    bar = ft.Row(spacing=Space.XS, height=button, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
        ft.IconButton(icon=AppIcon.PLAY, icon_color=palette.on_primary_container, bgcolor=palette.primary_container,
                      icon_size=Size.ICON, width=button, height=button, style=ft.ButtonStyle(padding=0),
                      tooltip=tr("Play from this line", "从这一句播放", "この行から再生"),
                      on_click=lambda _e: on_pick(line)),
        rule,
    ])
    back = ft.FilledTonalButton(
        content=tr("Back to now", "回到当前", "再生位置へ"), icon=AppIcon.NOW_PLAYING, height=32,
        on_click=lambda _e: shell.page.run_task(follower.resume))
    # Between the button and the top of the text: the line itself stays readable.
    return ft.Stack(expand=True, controls=[
        ft.Container(left=0, width=button + 28, top=(height - button) / 2, content=bar),
        ft.Container(right=0, width=28, top=height / 2, content=ft.Row(controls=[rule])),
        # On a phone the lines reach the edge: the time goes below them.
        ft.Container(right=Space.XS, top=height / 2 - 30, content=chip) if width >= 520 else
        ft.Container(left=Space.XS, bottom=Space.SM, content=chip),
        ft.Container(right=Space.XS, bottom=Space.XS, content=back),
    ])


@ft.component
def LyricList(lines: tuple[Line, ...], active: int, near: int, duration: int, width: float, height: float, large: bool,
              look):
    """``active``: the line spoken (−1 between lines); ``near``: the last one begun, which the list stays on."""
    shell = use_shell()
    page = shell.page
    ref = ft.use_ref(None)
    if ref.current is None:
        ref.current = Follower(page)
    follower: Follower = ref.current
    style = TYPE.section_title_compact if large else TYPE.subtitle
    size, leading = style.size, round(style.size * 1.45, 1)
    gutter = 44  # each side: the guide's button and the end of its line
    rows, heights, tops = row_layout(lines, width - 2 * gutter - 2 * Space.SM, size, leading)
    follower.tops = tops

    async def play_from(index: int) -> None:
        await shell.audio.seek_to(lines[index].start)
        await follower.resume()

    latest = ft.use_ref(None)
    latest.current = play_from
    pick = ft.use_ref(None)
    if pick.current is None:  # the same function on every render: the rows stay as they are
        pick.current = lambda index: page.run_task(latest.current, index)
    seen = ft.use_ref(None)

    async def follow() -> None:
        shape = (id(lines), width, height, large)
        first, seen.current = seen.current != shape, shape
        await follower.follow(near, first=first)

    ft.use_effect(follow, [near, id(lines), width, height, large])
    text = ft.TextStyle(size=size, height=1.45)
    chunks = [
        _MemoRows(lines, start, min(len(lines), start + CHUNK), rows, heights,
                  active if start <= active < start + CHUNK else -1, near if start <= near < start + CHUNK else -1,
                  text, pick.current, look, key=f"rows:{start}")
        for start in range(0, len(lines), CHUNK)
    ]
    view = ft.ListView(
        expand=True, controls=chunks, build_controls_on_demand=True, spacing=0,
        padding=ft.Padding.symmetric(horizontal=gutter, vertical=height / 2),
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
                     content=_Guide(follower, lines, duration, width, height, pick.current)),
    ]))


MemoLyricList = ft.memo(LyricList)
