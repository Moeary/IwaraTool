"""A script or a subtitle file of a work, to read: text in a column in the middle, subtitles line by line
with their times (a tap plays the track from there)."""
from __future__ import annotations

import asyncio

import flet as ft

from ....core.asmr import tree as asmr_tree
from ....core.asmr.lyrics import ENCODINGS, Line, decode, parse
from ....core.asmr.models import Node, files
from ....i18n import tr
from ....logging_setup import get_logger
from ...components.audio_lyrics import text_width
from ...icons import AppIcon
from ...services.notify import notice
from ...theme import palette_for, text_style
from ...tokens import TYPE, Space
from .asmr_find import FindBar, LineRow, TextRow
from .asmr_preview_frame import Preview, failed_text, fetch, message, too_large_text

logger = get_logger(__name__)

TEXT_LIMIT = 2 * 1024 * 1024
TEXT_SHOWN = 200_000  # characters: a longer script is cut (the download has it whole)
CHUNK = 1500  # characters drawn together: a long script is built as it is scrolled
SIZES = (12, 14, 16, 18, 21, 24)
LEADING = 1.7
TOOLS_HEIGHT = 48
ENCODING_NAMES = {"utf-8": "UTF-8", "shift_jis": "Shift-JIS", "gb18030": "GBK / GB18030", "big5": "Big5",
                  "utf-16": "UTF-16"}


def chunks(text: str) -> list[str]:
    """The text in pieces of whole lines, each about ``CHUNK`` characters."""
    found, held, size = [], [], 0
    for line in text.split("\n"):
        held.append(line)
        size += len(line) + 1
        if size >= CHUNK:
            found.append("\n".join(held))
            held, size = [], 0
    return [*found, "\n".join(held)] if held else found


def track_of(nodes: tuple[Node, ...], subtitle: Node, playing: str = "", work_id: int = 0) -> Node | None:
    """The track a subtitle file belongs to: among several (MP3 and WAV) the one
    playing, else the one beside it."""
    tracks = [node for node in files(nodes) if node.is_audio
              and (match := asmr_tree.subtitle_for(nodes, node)) is not None and match.file_id == subtitle.file_id]
    return min(tracks, default=None, key=lambda node: (
        node.key(work_id) != playing, node.folder != subtitle.folder))


class TextViewer(Preview):
    WIDEST = 720  # a wider line is hard to read
    # How the last file was read: the next one opens the same way.
    size = 16
    centered: bool | None = None  # None: subtitles centered, a script as a block in the middle

    def __init__(self, shell, work, work_id: int, nodes: tuple[Node, ...], shown: tuple[Node, ...], index: int):
        self.work, self.nodes = work, nodes
        self.data = b""
        self.encoding = ""
        self.raw = False  # a subtitle file as it is written
        self._load_number = 0
        self.tools = ft.Row(spacing=0, alignment=ft.MainAxisAlignment.CENTER)
        self.back = ft.IconButton(icon=AppIcon.CHEVRON_LEFT, tooltip=tr("Previous file (←)", "上一个文件（←）", "前のファイル（←）"),
                                  on_click=lambda _e: self.step(-1))
        self.ahead = ft.IconButton(icon=AppIcon.CHEVRON_RIGHT, tooltip=tr("Next file (→)", "下一个文件（→）", "次のファイル（→）"),
                                   on_click=lambda _e: self.step(1))
        super().__init__(shell, work_id, shown, index)
        self.stage = ft.Container(expand=True, alignment=ft.Alignment.CENTER)
        self.rows: list[LineRow | TextRow] = []
        self.list: ft.ListView | None = None
        self.find = FindBar(self)
        self.finding = ft.IconButton(icon=AppIcon.SEARCH, tooltip=tr("Find in this file", "在文件中查找", "ファイル内を検索"),
                                     on_click=lambda _e: self.find.toggle())
        self.title.expand = True
        self.dialog.title = ft.Row(controls=[self.title, self.finding])
        self.body.content = ft.Column(spacing=0, horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                                      controls=[self.tools, self.find.control, self.stage])

    def foot(self) -> list[ft.Control]:
        count, close = super().foot()
        self.use = ft.TextButton(content=tr("Show while playing", "用作当前字幕", "再生中の字幕に使う"),
                                 icon=AppIcon.SUBTITLES, visible=False, on_click=lambda _e: self.page.run_task(self.use_it))
        if len(self.shown) < 2:
            return [ft.Container(expand=True), self.use, close]
        count.expand = None
        return [self.back, count, self.ahead, ft.Container(expand=True), self.use, close]

    @property
    def node(self) -> Node:
        return self.shown[self.index]

    # ── loading ──────────────────────────────────────────────────────────────

    def show(self, index: int) -> None:
        super().show(index)
        self.back.disabled, self.ahead.disabled = index <= 0, index >= len(self.shown) - 1
        self.data, self.encoding, self.raw = b"", "", False
        self.tools.controls = []
        self.use.visible = self.usable()
        self.stage.content = ft.ProgressRing()
        self.rows, self.list = [], None
        self.find.place = (0, 0)
        self._ready()
        self._load_number += 1
        self.page.run_task(self._load, self._load_number, self.node)

    async def _load(self, number: int, node: Node) -> None:
        problem = ""
        try:
            data = await asyncio.to_thread(fetch, self.work_id, node, self.shell.audio.manager, TEXT_LIMIT)
        except Exception as exc:
            logger.debug("Preview did not load", exc_info=True)
            data, problem = b"", failed_text(exc)
        if number != self._load_number:
            return  # another file was opened meanwhile
        if data:
            self.data = data
            self.draw()
        else:
            self.stage.content = message(self.page, problem or too_large_text(node.key(self.work_id)))
            self.refresh()

    # ── drawing ──────────────────────────────────────────────────────────────

    def draw(self) -> None:
        text = decode(self.data, self.encoding).replace("\r\n", "\n").replace("\r", "\n")
        lines = parse(text, self.node.ext) if self.node.is_subtitle and not self.raw else []
        self.tools.controls = self._tools(bool(lines))
        self.rows, self.list = [], None  # (``_column`` has the new ones)
        self.stage.content = self._timed(lines) if lines else self._text(text)
        self._ready()

    def _ready(self) -> None:
        self.finding.disabled = not self.rows
        self.find.drawn()
        self.refresh()

    def _text(self, text: str) -> ft.Control:
        if not text.strip():
            return message(self.page, tr("This file is empty.", "这个文件是空的。", "このファイルは空です。"))
        if len(text) > TEXT_SHOWN:
            text = text[:TEXT_SHOWN] + "\n…"
        # Short lines make a narrow block, which sits in the middle; long ones fill the column.
        longest = max(text_width(line, self.size) for line in text.split("\n"))
        width = self.width if self.centered else min(self.width, longest * 1.06 + 2 * Space.SM)
        style = ft.TextStyle(size=self.size, height=LEADING, color=palette_for(self.page).on_surface)
        align = ft.TextAlign.CENTER if self.centered else ft.TextAlign.START
        rows = [TextRow(index, part, style, align, width) for index, part in enumerate(chunks(text))]
        room = max(1.0, width - 2 * Space.SM)
        height = sum(int(text_width(line, self.size) // room) + 1 for line in text.split("\n")) * self.size * LEADING
        return ft.SelectionArea(content=self._column(rows, height))

    def _timed(self, lines: list[Line]) -> ft.Control:
        palette = palette_for(self.page)
        track = self.track()
        align = ft.TextAlign.START if self.centered is False else ft.TextAlign.CENTER
        style = ft.TextStyle(size=self.size, height=1.45, color=palette.on_surface)
        when = text_style(TYPE.meta, color=palette.primary if track else palette.on_surface_variant)
        rows = [LineRow(index, line, style, when, align, (
            lambda _e, line=line: self.page.run_task(self.play, line)) if track else None)
            for index, line in enumerate(lines)]
        return self._column(rows, len(lines) * 3 * self.size * 1.45)

    def _column(self, rows: list[LineRow] | list[TextRow], height: float) -> ft.Control:
        """The rows from the top, scrolling; in the middle when there are few (``height``: about what they take)."""
        above = max(Space.SM, (self.height - TOOLS_HEIGHT - height) / 2 - Space.LG)
        self.rows = rows
        self.list = ft.ListView(expand=True, controls=[row.control for row in rows], build_controls_on_demand=True,
                                padding=ft.Padding.only(top=above, bottom=Space.SM))
        return self.list

    def _tools(self, timed: bool) -> list[ft.Control]:
        centered = timed if self.centered is None else self.centered
        at = SIZES.index(self.size) if self.size in SIZES else 2

        def resize(step: int) -> None:
            type(self).size = SIZES[at + step]
            self.draw()

        def align(_e) -> None:
            type(self).centered = not centered
            self.draw()

        def written(_e) -> None:
            self.raw = not self.raw
            self.draw()

        def read_as(encoding: str) -> None:
            self.encoding = encoding
            self.draw()

        return [
            ft.IconButton(icon=AppIcon.TEXT_SMALLER, tooltip=tr("Smaller text", "缩小文字", "文字を小さく"),
                          disabled=at == 0, on_click=lambda _e: resize(-1)),
            ft.IconButton(icon=AppIcon.TEXT_LARGER, tooltip=tr("Larger text", "放大文字", "文字を大きく"),
                          disabled=at == len(SIZES) - 1, on_click=lambda _e: resize(1)),
            ft.IconButton(icon=AppIcon.ALIGN_LEFT if centered else AppIcon.ALIGN_CENTER, on_click=align,
                          tooltip=tr("Align left", "靠左显示", "左揃え") if centered else tr("Center", "居中显示", "中央揃え")),
            *([ft.IconButton(icon=AppIcon.TEXT, selected=self.raw, on_click=written,
                             tooltip=tr("Line by line", "按句显示", "行ごとに表示") if self.raw else
                             tr("As written in the file", "查看原文", "ファイルの原文"))] if self.node.is_subtitle else []),
            ft.PopupMenuButton(icon=AppIcon.ENCODING, tooltip=tr("Garbled? Choose the encoding", "乱码时更换编码",
                                                                      "文字化けのときは文字コードを変更"),
                               items=[ft.PopupMenuItem(content=name, checked=self.encoding == value,
                                                       on_click=lambda _e, value=value: read_as(value))
                                      for value, name in (("", tr("Automatic", "自动识别", "自動")),
                                                          *((item, ENCODING_NAMES[item]) for item in ENCODINGS))]),
            ft.IconButton(icon=AppIcon.COPY, tooltip=tr("Copy all", "复制全文", "すべてコピー"),
                          on_click=lambda _e: self.page.run_task(self.copy)),
        ]

    async def copy(self) -> None:
        await ft.Clipboard().set(decode(self.data, self.encoding))
        notice(self.page, "success", tr("Copied", "已复制", "コピーしました"), duration_ms=1500)

    def key(self, chord: str, key: str = "") -> None:
        if not self.find.key(chord):
            super().key(chord, key)

    # ── with the player ──────────────────────────────────────────────────────

    def track(self) -> Node | None:
        return track_of(self.nodes, self.node, self.shell.audio.now.track_key, self.work_id) if self.work else None

    async def play(self, line: Line) -> None:
        track = self.track()
        if track is not None:
            await self.shell.audio.play_from(self.work, self.nodes, track.key(self.work_id), line.start)

    def usable(self) -> bool:
        """This work plays: its track can show this subtitle file instead of its own."""
        audio = self.shell.audio
        return (self.node.is_subtitle and audio.active and self.work is not None
                and audio.state.work_key == self.work.key and audio.state.subtitle_id != self.node.file_id)

    async def use_it(self) -> None:
        audio, node = self.shell.audio, self.node
        await audio.choose_subtitle(node)
        audio.show_lines()
        self.use.visible = False
        self.refresh()
        notice(self.page, "success", tr("Shown with the track playing", "已用作当前音轨的字幕", "再生中のトラックに表示します"),
               audio.track.name if audio.track else "", duration_ms=2500)
