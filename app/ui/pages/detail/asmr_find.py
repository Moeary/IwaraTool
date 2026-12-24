"""Finding words in the preview of a script or a subtitle file.

The bar takes the place of the tools: every match is marked and the current one brought into view.  A row can
only be scrolled to once it is built, so the list builds all of its rows while the bar is open.
"""
from __future__ import annotations

import asyncio

import flet as ft

from ....core.asmr.lyrics import Line
from ....i18n import tr
from ....presentation.formatting import _format_duration
from ....presentation.text_search import comparable, places
from ...components.audio_lyrics import text_width
from ...components.marked_text import looks, mark, words_in
from ...icons import AppIcon
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Space

MOST = 1000  # matches marked at once: a single letter has thousands in a long script
PAUSE = 0.15  # seconds without typing before it searches
FRAME = 0.06  # a new list needs one frame before it can scroll
EVERY_ROW = 10_000_000  # pixels around the window in which rows are built
ABOVE = 2  # lines that stay in view above the one found
TIME_WIDTH = 44


class LineRow:
    """A subtitle line with its time; ``play``: what a tap does."""

    def __init__(self, index: int, line: Line, style: ft.TextStyle, when: ft.TextStyle, align, play):
        self.index, self.text = index, line.text
        self.words = words_in(style, align, line.text, expand=True)
        self.control = ft.Container(
            key=ft.ScrollKey(f"line-{index}"), border_radius=Radius.CONTROL, on_click=play,
            padding=ft.Padding.symmetric(horizontal=Space.XS, vertical=Space.SM),
            content=ft.Row(spacing=Space.XS, controls=[
                ft.Container(width=TIME_WIDTH, content=ft.Text(_format_duration(line.start / 1000), style=when)),
                self.words,
                *([] if align == ft.TextAlign.START else [ft.Container(width=TIME_WIDTH)]),  # the middle stays the middle
            ]))

    def mark(self, starts: list[int], length: int, current: int, look) -> None:
        mark(self.words, self.text, starts, length, look, current)

    def way(self, _start: int) -> tuple[str, float]:
        """What to scroll to for a match in it, and how many pixels further."""
        return f"line-{max(0, self.index - ABOVE)}", 0.0


class TextRow:
    """Some lines of a script, drawn together.  The part from just above the current match on is a text of its
    own: that part can be scrolled to."""

    def __init__(self, index: int, text: str, style: ft.TextStyle, align, width: float):
        self.index, self.text = index, text
        self.size, self.room = style.size, max(1.0, width - 2 * Space.SM)
        self.leading = style.size * style.height
        self.first = words_in(style, align, visible=False)
        self.words = words_in(style, align, text, key=ft.ScrollKey(f"part-{index}"))
        self.control = ft.Container(alignment=ft.Alignment.TOP_CENTER, content=ft.Container(
            width=width, padding=ft.Padding.symmetric(horizontal=Space.SM), content=ft.Column(
                spacing=0, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, controls=[self.first, self.words])))

    def _rows(self, text: str) -> int:
        """How many rows of the window a line takes, about."""
        return int(text_width(text, self.size) // self.room) + 1

    def _parting(self, start: int) -> int:
        """Where the text from just above a match begins."""
        line = self.text.rfind("\n", 0, start) + 1
        above = 0
        while line:
            before = self.text.rfind("\n", 0, line - 1) + 1
            above += self._rows(self.text[before:line - 1])
            if above > ABOVE:
                break
            line = before
        return line

    def mark(self, starts: list[int], length: int, current: int, look) -> None:
        cut = self._parting(current) if current >= 0 else 0
        self.first.visible = cut > 0
        mark(self.first, self.text[:max(0, cut - 1)], [at for at in starts if at < cut], length, look)
        mark(self.words, self.text[cut:], [at - cut for at in starts if at >= cut], length, look, current - cut)

    def way(self, start: int) -> tuple[str, float]:
        cut = self._parting(start)
        rows = sum(self._rows(line) for line in self.text[cut:start].split("\n")) - 1
        return f"part-{self.index}", max(0, rows - ABOVE) * self.leading


class FindBar:
    """``viewer`` has the ``rows`` on screen and the ``list`` they are in."""

    def __init__(self, viewer):
        self.viewer, self.page = viewer, viewer.page
        self.on = self.typing = False
        self.found: list[tuple[int, int]] = []
        self.at = 0  # which of them is the current one
        self.place = (0, 0)  # where that is: a longer word, or the same rows drawn anew, go on from there
        self.words = ""  # what was looked for last
        self._texts: list[str] | None = None  # the rows as they are compared
        self._asked = 0
        self.count = ft.Text(style=text_style(TYPE.meta, color=palette_for(self.page).on_surface_variant))
        self.field = ft.TextField(
            dense=True, expand=True, hint_text=tr("Find in this file", "在文件中查找", "ファイル内を検索"),
            text_input_action=ft.TextInputAction.SEARCH, suffix=self.count,
            on_change=lambda _e: self.look_soon(PAUSE), on_submit=lambda _e: self.page.run_task(self.entered),
            on_focus=lambda _e: setattr(self, "typing", True), on_blur=lambda _e: setattr(self, "typing", False))
        self.back = ft.IconButton(icon=AppIcon.UP, tooltip=tr("Previous match", "上一处", "前の一致"), disabled=True,
                                  on_click=lambda _e: self.step(-1))
        self.ahead = ft.IconButton(icon=AppIcon.DOWN, tooltip=tr("Next match (Enter)", "下一处（Enter）", "次の一致（Enter）"),
                                   disabled=True, on_click=lambda _e: self.step(1))
        self.control = ft.Row(visible=False, spacing=0, controls=[
            self.field, self.back, self.ahead,
            ft.IconButton(icon=AppIcon.CLOSE, tooltip=tr("Close search", "关闭查找", "検索を閉じる"), on_click=lambda _e: self.close())])

    # ── the bar ──────────────────────────────────────────────────────────────

    def toggle(self) -> None:
        self.close() if self.on else self.open()

    def open(self) -> None:
        text = self.field.value or ""
        self.field.selection = ft.TextSelection(0, len(text.encode("utf-16-le")) // 2)  # typing replaces it
        if not self.on:
            self.on = self.control.visible = True
            self.viewer.tools.visible = False
            self.drawn()
        self.viewer.refresh()
        self.page.run_task(self._focus)

    def close(self) -> None:
        self.on = self.typing = self.control.visible = False
        self.viewer.tools.visible = True
        self._asked += 1
        self._mark([])
        if self.viewer.list is not None:
            self.viewer.list.cache_extent = None
        self.viewer.refresh()

    async def _focus(self) -> None:
        await asyncio.sleep(FRAME)
        try:
            await self.field.focus()
        except Exception:  # closed meanwhile
            pass

    def key(self, chord: str) -> bool:
        """Whether the key was the bar's."""
        if chord == "Ctrl+F":
            self.open()
        elif not self.on:
            return False
        elif step := {"F3": 1, "Ctrl+G": 1, "Shift+F3": -1, "Ctrl+Shift+G": -1}.get(chord):
            self.step(step)
        else:
            return self.typing  # the arrows move in the words
        return True

    async def entered(self) -> None:
        if (self.field.value or "").strip() == self.words:
            self.step(1)
        else:
            self.look_soon(0)
        if self.viewer.shell.caps.desktop:  # (a phone puts its keyboard away: there is little to see beside it)
            await self._focus()

    # ── finding ──────────────────────────────────────────────────────────────

    def drawn(self) -> None:
        """The viewer has other rows (another file, size or encoding): nothing is marked in them yet."""
        self.found, self._texts, self.count.value = [], None, ""
        if self.on and self.viewer.list is not None:
            self.viewer.list.cache_extent = EVERY_ROW
            self.look_soon()

    def look_soon(self, pause: float = FRAME) -> None:
        self._asked += 1
        self.page.run_task(self._look, self._asked, pause)

    async def _look(self, asked: int, pause: float) -> None:
        await asyncio.sleep(pause)
        if asked != self._asked or not self.on:
            return
        if self._texts is None:
            self._texts = [comparable(row.text) for row in self.viewer.rows]
        self.words = (self.field.value or "").strip()
        found = places(self._texts, self.words, MOST)
        changed = self._mark(found, next((i for i, item in enumerate(found) if item >= self.place), 0))
        self.viewer.refresh_only([self.control, *changed] if len(changed) < 30 else [self.viewer.dialog])
        await self._reach()

    def step(self, step: int) -> None:
        if self.found:
            changed = self._mark(self.found, (self.at + step) % len(self.found))
            self.viewer.refresh_only([self.control, *changed])
            self.page.run_task(self._reach)

    def _mark(self, found: list[tuple[int, int]], at: int = 0) -> list[ft.Control]:
        """Color these matches and take the color off the ones before; the rows that changed."""
        rows = self.viewer.rows
        if found is self.found:  # another of them is the current one
            touched = {self.found[self.at][0], found[at][0]}
        else:
            touched = {number for number, _start in self.found} | {number for number, _start in found}
        self.found, self.at = found, at
        number, start = found[at] if found else (-1, -1)
        if found:
            self.place = number, start
        look = looks(palette_for(self.page))
        starts: dict[int, list[int]] = {touch: [] for touch in touched}
        for row, place in found:
            if row in starts:
                starts[row].append(place)
        for row, marks in starts.items():
            rows[row].mark(marks, len(self.words), start if row == number else -1, look)
        more = "+" if len(found) >= MOST else ""
        self.count.value = (f"{at + 1}/{len(found)}{more}" if found else
                            tr("None", "无结果", "なし") if self.words and self.on else "")
        self.back.disabled = self.ahead.disabled = not found
        return [rows[row].control for row in starts]

    async def _reach(self) -> None:
        """Bring the current match into view, a little below the top."""
        if not self.found or self.viewer.list is None:
            return
        number, start = self.found[self.at]
        key, further = self.viewer.rows[number].way(start)
        await asyncio.sleep(FRAME)
        try:
            await self.viewer.list.scroll_to(scroll_key=key, duration=0)
            if further:
                await self.viewer.list.scroll_to(delta=further, duration=0)
        except Exception:  # closed meanwhile
            pass
