"""Finding a line of the track that plays."""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.core.asmr.lyrics import Line
from app.ui.components import audio_panels, lyric_search
from app.ui.components.lyric_search import LineSearch, open_line_search
from app.ui.layout import LayoutState

LINES = (Line(1000, 0, "雨が降る"), Line(2000, 0, "おやすみ"), Line(3000, 0, "アメ、雨、あめ"))


class LineSearchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.page = SimpleNamespace(theme_mode=ft.ThemeMode.LIGHT, platform_brightness=ft.Brightness.LIGHT,
                                    show_dialog=Mock(), run_task=lambda fn, *args: asyncio.ensure_future(fn(*args)))
        self.state = SimpleNamespace(lyrics=LINES)
        self.audio = SimpleNamespace(state=self.state, play_at=AsyncMock())
        self.shell = SimpleNamespace(page=self.page, audio=self.audio, state=SimpleNamespace(layout=LayoutState(411, 800)))
        self.enterContext(patch.object(ft.AlertDialog, "update"))
        self.search = LineSearch(self.shell)
        self.search.open()
        self.search.dialog.open = True

    def look(self, words: str) -> list[str]:
        self.search.field.value = words
        self.search.field.on_change(None)
        return [self.search.lines[number].text for number in self.search.shown]

    async def test_it_lists_the_track_then_the_lines_with_the_words(self):
        self.assertEqual(len(self.search.list.controls), 3)
        self.assertEqual(self.look("雨"), ["雨が降る", "アメ、雨、あめ"])
        self.assertEqual(self.search.count.value, "2")
        self.assertEqual(self.look("あめ"), ["アメ、雨、あめ"])  # once, with both places marked
        text = self.search.list.controls[0].content.controls[1].controls[0]
        self.assertEqual([span.text for span in text.spans if span.style], ["アメ", "あめ"])
        self.assertEqual(self.look("none"), [])
        self.assertTrue(self.search.count.value)
        self.search.field.on_submit(None)  # nothing to play

    async def test_a_translation_under_its_line_counts_as_well(self):
        self.state.lyrics = (Line(1000, 0, "雨が降る", "It rains"), Line(2000, 0, "Rain", ""), LINES[1])
        self.search = LineSearch(self.shell)
        self.search.dialog.open = True
        self.assertEqual(self.look("rain"), ["雨が降る", "Rain"])
        line, translation = self.search.list.controls[0].content.controls[1].controls
        self.assertEqual(([bool(text.spans) for text in (line, translation)], line.value), ([False, True], "雨が降る"))
        self.assertEqual(len(self.search.list.controls[1].content.controls[1].controls), 1)  # one without

    async def test_a_tap_plays_from_the_line_and_closes(self):
        self.look("雨")
        self.search.list.controls[1].on_click(None)
        await asyncio.sleep(0)
        self.audio.play_at.assert_awaited_once_with(3000)
        self.assertFalse(self.search.dialog.open)

    async def test_enter_plays_the_first_but_not_in_another_track(self):
        self.look("おやすみ")
        self.state.lyrics = (Line(0, 0, "another track"),)
        self.search.field.on_submit(None)
        await asyncio.sleep(0)
        self.audio.play_at.assert_not_awaited()

    def test_there_is_nothing_to_find_without_lines(self):
        self.page.show_dialog.reset_mock()
        self.state.lyrics = ()
        open_line_search(self.shell)
        self.page.show_dialog.assert_not_called()

    def test_the_subtitle_panel_leads_to_it(self):
        self.shell.caps = None
        with patch.object(audio_panels, "_lines", return_value=ft.Container()), \
                patch.object(audio_panels, "TranslationButton"), \
                patch.object(audio_panels, "open_line_search") as opened:
            find = audio_panels.lyrics_panel(self.shell, 400, 300).controls[1].controls[-2]
            find.on_click(None)
        opened.assert_called_once_with(self.shell)
        self.assertEqual(find.tooltip, lyric_search.find_line_name())


if __name__ == "__main__":
    unittest.main()
