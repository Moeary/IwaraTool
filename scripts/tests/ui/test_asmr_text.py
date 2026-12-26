"""The preview of a script or a subtitle file: what it shows, and what a tap on a line does."""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.core.asmr.models import AUDIO, IMAGE, OTHER, TEXT, Node
from app.ui.pages.detail import asmr_preview, asmr_text
from app.ui.pages.detail.asmr_text import CHUNK, TextViewer, chunks, track_of

NODES = (Node(AUDIO, "01.wav", ("WAV",), "1"), Node(AUDIO, "01.mp3", ("MP3",), "2"),
         Node(TEXT, "01.lrc", ("MP3",), "3"), Node(TEXT, "read me.txt", (), "4"), Node(IMAGE, "a.jpg", (), "5"),
         Node(OTHER, "book.pdf", (), "6"), Node(OTHER, "extra.zip", (), "7"))
FILES = {"3": "[00:01.00]一\n[00:02.50]二".encode(), "4": "はじめに\r\n本文".encode("shift_jis")}


def texts(control) -> list[str]:
    """Every text shown in it, in order."""
    if control.visible is False:
        return []
    found = [control.value] if isinstance(control, ft.Text) else []
    for child in [getattr(control, "content", None), *(getattr(control, "controls", None) or [])]:
        if isinstance(child, ft.Control):
            found += texts(child)
    return found


class TextTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(asmr_text, "fetch", side_effect=lambda _w, node, *_a: FILES.get(node.file_id, b"")))
        self.enterContext(patch.object(asmr_text, "notice"))
        self.enterContext(patch.multiple(TextViewer, size=16, centered=None))
        page = SimpleNamespace(width=360, height=800, show_dialog=Mock(), pop_dialog=Mock(),
                               theme_mode=ft.ThemeMode.LIGHT, platform_brightness=ft.Brightness.LIGHT,
                               run_task=lambda fn, *args: asyncio.ensure_future(fn(*args)))
        self.audio = SimpleNamespace(manager=None, active=False, now=SimpleNamespace(track_key=""), track=None,
                                     state=SimpleNamespace(work_key="asmr-7", subtitle_id=""), play_from=AsyncMock(),
                                     choose_subtitle=AsyncMock(), show_lines=Mock())
        self.shell = SimpleNamespace(page=page, key_capture=None, audio=self.audio,
                                     caps=SimpleNamespace(desktop=True, native=True))
        self.work = SimpleNamespace(work_id=7, key="asmr-7")

    async def view(self, index=0):
        viewer = TextViewer(self.shell, self.work, 7, NODES, NODES[2:4], index)
        viewer.open()
        await self.loaded(viewer)
        return viewer

    async def loaded(self, viewer):
        """Until the file is there, however slow the machine (or a collection of garbage in the middle) is."""
        async with asyncio.timeout(5):
            while isinstance(viewer.stage.content, ft.ProgressRing):
                await asyncio.sleep(0.005)

    async def test_subtitles_show_their_lines_and_a_tap_plays_the_track_from_there(self):
        viewer = await self.view()
        self.assertEqual(texts(viewer.stage), ["0:01", "一", "0:02", "二"])
        viewer.stage.content.controls[1].on_click(None)
        await asyncio.sleep(0)
        self.audio.play_from.assert_awaited_once_with(self.work, NODES, "asmr-7-2", 2500)
        viewer.raw = True
        viewer.draw()
        self.assertEqual(texts(viewer.stage), ["[00:01.00]一\n[00:02.50]二"])

    async def test_the_arrows_lead_through_the_files_and_a_garbled_one_can_be_read_another_way(self):
        viewer = await self.view()
        self.shell.key_capture("Right", "Arrow Right")
        await self.loaded(viewer)
        self.assertEqual((viewer.title.value, texts(viewer.stage)), ("read me.txt", ["はじめに\n本文"]))
        self.assertTrue(viewer.ahead.disabled)
        viewer.encoding = "utf-16"
        viewer.draw()
        self.assertNotIn("本文", texts(viewer.stage)[0])

    async def test_a_file_that_comes_empty_says_so(self):
        with patch.object(asmr_text, "fetch", return_value=b""):
            viewer = await self.view(1)
        self.assertEqual(texts(viewer.stage), [asmr_text.too_large_text()])

    async def test_a_subtitle_file_can_be_shown_with_the_work_that_plays(self):
        self.assertFalse((await self.view()).use.visible)
        self.audio.active = True
        viewer = await self.view()
        self.assertTrue(viewer.use.visible)
        await viewer.use_it()
        self.audio.choose_subtitle.assert_awaited_once_with(NODES[2])
        self.assertFalse((await self.view(1)).use.visible)  # a script has no times

    def test_a_shared_subtitle_plays_the_track_playing_or_the_one_beside_it(self):
        self.assertEqual(track_of(NODES, NODES[2], "asmr-7-1", 7).file_id, "1")
        self.assertEqual(track_of(NODES, NODES[2]).file_id, "2")  # else the one in its folder
        self.assertIsNone(track_of(NODES, NODES[3]))

    def test_a_long_script_is_drawn_in_pieces_that_keep_every_line(self):
        text = "\n".join(f"line {n}" for n in range(2000))
        parts = chunks(text)
        self.assertEqual("\n".join(parts), text)
        self.assertLess(max(map(len, parts)), CHUNK + 20)

    def test_a_tap_always_answers(self):
        with patch.object(asmr_preview, "notice") as notice, patch.object(asmr_preview, "preview_file") as preview, \
                patch.object(self.shell.page, "run_task") as run:
            for node in NODES[3:]:
                asmr_preview.look_at(self.shell, self.work, 7, node, NODES)
            self.assertEqual((preview.call_count, run.call_count, notice.call_count), (2, 1, 1))
            self.shell.caps.native = False  # a browser: the PDF would open on the server
            asmr_preview.look_at(self.shell, self.work, 7, NODES[5], NODES)
            self.assertEqual((run.call_count, notice.call_count), (1, 2))


class PdfTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_a_real_pdf_is_handed_to_the_computers_program(self):
        shell = SimpleNamespace(page=None, audio=SimpleNamespace(manager=None))
        with patch.object(asmr_preview, "notice"), \
                patch("app.core.playback.video_player.downloaded_target", return_value=""), \
                patch("app.core.playback.video_player.open_with_system") as opened:
            with patch.object(asmr_preview, "fetch", return_value=b"MZ"):
                await asmr_preview.open_pdf(shell, 7, NODES[5])
            opened.assert_not_called()
            with patch.object(asmr_preview, "fetch", return_value=b"%PDF-1.7"):
                await asmr_preview.open_pdf(shell, 7, NODES[5])
            path = opened.call_args.args[0]
        self.assertTrue(path.endswith("7-6.pdf"))
        import shutil
        from pathlib import Path

        shutil.rmtree(Path(path).parent)


if __name__ == "__main__":
    unittest.main()
