"""Finding words in the preview of a script or a subtitle file."""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.core.asmr.models import TEXT, Node
from app.presentation.text_search import comparable, places
from app.ui.pages.detail import asmr_find, asmr_text
from app.ui.pages.detail.asmr_text import TextViewer

SCRIPT = "\n".join(f"line {n}" + (" 雨の音 Needle" if n in (3, 150, 300) else "") for n in range(400))
NODES = (Node(TEXT, "01.lrc", (), "1"), Node(TEXT, "script.txt", (), "2"), Node(TEXT, "other.txt", (), "3"))
FILES = {"1": "\n".join(f"[00:{n:02d}.00]line {n}{' あめ' if n % 10 == 5 else ''}" for n in range(60)).encode(),
         "2": SCRIPT.encode(), "3": "nothing\nneedle, needle".encode()}


class PlacesTests(unittest.TestCase):
    def test_case_width_and_kana_make_no_difference_and_places_stay_those_of_the_text(self):
        text = "ＡＢＣのカナ… ｶﾅ ß"
        self.assertEqual(len(comparable(text)), len(text))
        self.assertEqual(places([comparable(text)], "abc", 9), [(0, 0)])
        self.assertEqual(places([comparable(text)], "かな", 9), [(0, 4), (0, 8)])
        self.assertEqual(places(["aaa a", "", "a"], " AA ", 9), [(0, 0)])
        self.assertEqual(places(["aaa", "a"], "a", 3), [(0, 0), (0, 1), (0, 2)])
        self.assertEqual(places(["aaa"], "  ", 9), [])


class FindTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(asmr_text, "fetch", side_effect=lambda _w, node, *_a: FILES[node.file_id]))
        self.enterContext(patch.multiple(TextViewer, size=16, centered=None))
        self.enterContext(patch.multiple(asmr_find, PAUSE=0, FRAME=0))
        self.scrolled = self.enterContext(patch.object(ft.ListView, "scroll_to", new_callable=AsyncMock))
        self.focused = self.enterContext(patch.object(ft.TextField, "focus", new_callable=AsyncMock))
        self.tasks: list[asyncio.Task] = []
        page = SimpleNamespace(width=360, height=800, show_dialog=Mock(), pop_dialog=Mock(),
                               theme_mode=ft.ThemeMode.LIGHT, platform_brightness=ft.Brightness.LIGHT,
                               run_task=lambda fn, *args: self.tasks.append(asyncio.ensure_future(fn(*args))))
        audio = SimpleNamespace(manager=None, active=False, now=SimpleNamespace(track_key=""), track=None)
        self.shell = SimpleNamespace(page=page, key_capture=None, audio=audio, caps=SimpleNamespace(desktop=True))

    async def open(self, index: int, words: str = "") -> TextViewer:
        viewer = TextViewer(self.shell, None, 7, NODES, NODES, index)
        viewer.open()
        await self.settle()
        if words:
            self.shell.key_capture("Ctrl+F")
            await self.type(viewer, words)
        return viewer

    async def type(self, viewer, words: str) -> None:
        viewer.find.field.value = words
        viewer.find.field.on_change(None)
        await self.settle()

    async def settle(self) -> None:
        while self.tasks:  # (one may give the page another)
            await self.tasks.pop()

    def marks(self, viewer) -> list[tuple[int, str, bool]]:
        """Row, words and whether it is the current one, for every match marked in the window."""
        accent = asmr_find.palette_for(self.shell.page).primary
        return [(number, span.text, span.style.bgcolor == accent) for number, row in enumerate(viewer.rows)
                for control in (getattr(row, "first", None), row.words) if control is not None
                for span in control.spans or [] if span.style is not None]

    def whole(self, viewer) -> str:
        """The script as the window shows it."""
        parts = []
        for row in viewer.rows:
            for control in (row.first, row.words):
                if control.visible is not False:
                    parts.append((control.value or "") + "".join(span.text for span in control.spans or []))
        return "\n".join(parts)

    async def test_every_match_is_marked_and_the_arrows_go_round_through_them(self):
        viewer = await self.open(1, "ＮＥＥＤＬＥ")
        self.assertEqual([(text, now) for _row, text, now in self.marks(viewer)],
                         [("Needle", True), ("Needle", False), ("Needle", False)])
        self.assertEqual(viewer.find.count.value, "1/3")
        self.assertEqual(viewer.list.cache_extent, asmr_find.EVERY_ROW)  # every row can be scrolled to
        for expected in ("2/3", "3/3", "1/3"):
            viewer.find.ahead.on_click(None)
            self.assertEqual(viewer.find.count.value, expected)
            self.assertEqual(self.whole(viewer), SCRIPT)
        viewer.find.back.on_click(None)
        await self.settle()
        self.assertEqual([now for _row, _text, now in self.marks(viewer)], [False, False, True])

    async def test_the_part_above_the_match_is_what_the_list_scrolls_to(self):
        viewer = await self.open(1, "needle")
        viewer.find.step(1)
        await self.settle()
        row = viewer.rows[viewer.find.place[0]]
        self.assertEqual(self.scrolled.await_args.kwargs, {"scroll_key": row.words.key.value, "duration": 0})
        after = (row.words.value or "") + "".join(span.text for span in row.words.spans)
        self.assertTrue(after.startswith("line 148\nline 149\nline 150 雨の音 Needle"))
        self.assertTrue(row.first.visible)
        viewer.find.step(1)
        self.assertFalse(row.first.visible)  # whole again

    async def test_a_match_far_into_a_long_line_scrolls_on_to_its_row(self):
        text = "あ" * 400 + "雨" + "あ" * 400
        with patch.dict(FILES, {"3": text.encode()}):
            viewer = await self.open(2, "雨")
        key, further = viewer.rows[0].way(400)
        self.assertEqual(key, "part-0")
        self.assertGreater(further, 15 * 16 * asmr_text.LEADING)
        self.assertEqual(self.scrolled.await_args.kwargs, {"delta": further, "duration": 0})

    async def test_subtitle_lines_keep_their_times_and_the_list_shows_what_was_said_before(self):
        viewer = await self.open(0, "アメ")
        self.assertEqual([row for row, _text, _now in self.marks(viewer)], [5, 15, 25, 35, 45, 55])
        self.assertEqual(self.scrolled.await_args.kwargs["scroll_key"], "line-3")
        viewer.find.close()
        self.assertEqual(self.marks(viewer), [])
        self.assertEqual(viewer.rows[5].words.value, "line 5 あめ")
        self.assertIsNone(viewer.list.cache_extent)
        self.assertTrue(viewer.tools.visible)

    async def test_more_letters_go_on_from_the_match_and_another_file_begins_anew(self):
        viewer = await self.open(1, "line")
        for _ in range(3):
            viewer.find.step(1)
        self.assertEqual(viewer.find.place, (0, SCRIPT.index("line 3 ")))
        await self.type(viewer, "line 3")
        self.assertEqual(viewer.find.count.value.partition("/")[0], "1")
        self.assertEqual(viewer.find.place, (0, SCRIPT.index("line 3 ")))
        type(viewer).size = 18
        viewer.draw()  # larger text: the words are found again where they were
        await self.settle()
        self.assertEqual(viewer.find.place, (0, SCRIPT.index("line 3 ")))
        await self.type(viewer, "needle")
        viewer.find.typing = False
        self.shell.key_capture("Right")
        await self.settle()
        self.assertEqual((viewer.title.value, viewer.find.count.value), ("other.txt", "1/2"))

    async def test_the_keys_belong_to_the_words_while_they_are_typed(self):
        viewer = await self.open(1, "needle")
        viewer.find.field.on_focus(None)
        self.shell.key_capture("Right")
        self.assertEqual(viewer.index, 1)
        self.shell.key_capture("F3")
        self.assertEqual(viewer.find.count.value, "2/3")
        self.shell.key_capture("Ctrl+Shift+G")
        self.assertEqual(viewer.find.count.value, "1/3")
        viewer.find.field.on_blur(None)
        self.shell.key_capture("Left")
        self.assertEqual(viewer.index, 0)

    async def test_enter_looks_at_once_and_then_leads_on(self):
        viewer = await self.open(1, "needle")
        self.focused.reset_mock()
        viewer.find.field.value = "雨"
        viewer.find.field.on_submit(None)
        await self.settle()
        self.assertEqual((viewer.find.count.value, viewer.find.words), ("2/3", "雨"))  # (on from the place it was at)
        viewer.find.field.on_submit(None)
        await self.settle()
        self.assertEqual(viewer.find.count.value, "3/3")
        self.assertEqual(self.focused.await_count, 2)
        self.shell.caps.desktop = False  # a phone: its keyboard goes away
        viewer.find.field.on_submit(None)
        await self.settle()
        self.assertEqual(self.focused.await_count, 2)

    async def test_nothing_found_says_so_and_a_letter_in_every_line_is_capped(self):
        viewer = await self.open(1, "xyz")
        self.assertTrue(viewer.find.count.value)
        self.assertTrue(viewer.find.ahead.disabled)
        viewer.find.step(1)
        with patch.object(asmr_find, "MOST", 100):
            await self.type(viewer, "l")
        self.assertEqual(viewer.find.count.value, "1/100+")
        await self.type(viewer, "")
        self.assertEqual((viewer.find.count.value, self.marks(viewer)), ("", []))


if __name__ == "__main__":
    unittest.main()
