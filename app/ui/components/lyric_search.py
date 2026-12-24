"""Finding a line of the track that plays: the lines with the words in them or in the translation under them, and a tap
plays from there."""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from ...presentation.formatting import _format_duration
from ...presentation.text_search import comparable, places
from ..icons import AppIcon
from ..services.dialogs import dialog_open
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Space
from .audio_lyrics import play_from
from .marked_text import looks, mark, words_in
from .search_rows import search_dialog

MOST = 500  # matches shown
TIME_WIDTH = 52


def find_line_name() -> str:
    return tr("Find a line", "在字幕中查找", "字幕の中を検索")


def open_line_search(shell) -> None:
    if shell.audio.state.lyrics and not dialog_open(shell.page):
        LineSearch(shell).open()


class LineSearch:
    def __init__(self, shell):
        self.shell, self.page = shell, shell.page
        self.palette = palette_for(self.page)
        self.lines = shell.audio.state.lyrics
        self.texts = [[comparable(line.text) for line in self.lines], [comparable(line.under) for line in self.lines]]
        self.shown: list[int] = []  # the lines listed
        quiet = text_style(TYPE.meta, color=self.palette.on_surface_variant)
        self.count = ft.Text(style=quiet)
        self.field = ft.TextField(
            dense=True, autofocus=True, prefix_icon=AppIcon.SEARCH, suffix=self.count,
            hint_text=tr("Words of the line", "输入台词中的字词", "セリフの一部"), text_input_action=ft.TextInputAction.SEARCH,
            on_change=lambda _e: self.look(), on_submit=lambda _e: self.play(0) if self.shown else None)
        self.list = ft.ListView(expand=True, build_controls_on_demand=True)
        self.dialog = search_dialog(
            shell.state.layout, "line-search", ft.Text(find_line_name(), style=text_style(TYPE.section_title_compact)),
            self.field, self.list, lambda _e: self.close(), action=ft.Container())

    def open(self) -> None:
        self.fill()
        self.page.show_dialog(self.dialog)

    def close(self) -> None:
        if self.dialog.open:
            self.dialog.open = False
            self.dialog.update()

    def look(self) -> None:
        self.fill()
        self.dialog.update()

    def fill(self) -> None:
        words = (self.field.value or "").strip()
        found: tuple[dict[int, list[int]], ...] = ({}, {})  # in the lines, in their translations
        for matches, texts in zip(found, self.texts):
            for number, start in places(texts, words, MOST):
                matches.setdefault(number, []).append(start)
        self.shown = sorted({*found[0], *found[1]}) if words else list(range(len(self.lines)))  # (nothing typed: all)
        self.count.value = (str(len(self.shown)) if self.shown else tr("None", "无结果", "なし")) if words else ""
        styles = (ft.TextStyle(size=TYPE.body.size, height=1.45, color=self.palette.on_surface),
                  ft.TextStyle(size=TYPE.meta.size, height=1.45, color=self.palette.on_surface_variant))
        look = looks(self.palette)
        rows = []
        for place, number in enumerate(self.shown):
            line = self.lines[number]
            texts = []
            for said, matches, style in zip((line.text, line.under), found, styles):
                if said:
                    texts.append(words_in(style, None, said))
                    mark(texts[-1], said, matches.get(number, []), len(words), look)
            rows.append(ft.Container(
                border_radius=Radius.CONTROL, padding=ft.Padding.symmetric(horizontal=Space.XS, vertical=Space.SM),
                on_click=lambda _e, place=place: self.play(place), content=ft.Row(spacing=Space.XS, controls=[
                    ft.Container(width=TIME_WIDTH, content=ft.Text(
                        _format_duration(line.start / 1000), style=text_style(TYPE.meta, color=self.palette.primary))),
                    ft.Column(expand=True, spacing=0, tight=True, controls=texts)])))
        self.list.controls = rows

    def play(self, place: int) -> None:
        """Play from a line of the list (nothing happens when another track's lines have taken their place)."""
        number = self.shown[place]
        self.close()
        self.page.run_task(play_from, self.shell.audio, self.lines, number)
