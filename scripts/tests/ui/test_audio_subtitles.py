"""The subtitle file a track shows: matched, chosen from the work, or taken from the device; and its timing."""
from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.core.asmr.lyrics import Line, decode, parse_any, shifted
from app.core.asmr.models import AUDIO, TEXT, Node
from app.core.asmr.playback import queue
from app.core.asmr.subtitle_choices import SubtitleChoice, SubtitleChoices
from app.core.play_history import PlayHistory
from app.ui.services import pickers
from app.ui.stores.audio import AudioSession

NODES = (Node(AUDIO, "01.mp3", (), "1", stream_url="x"), Node(TEXT, "01.lrc", (), "2", download_url="x"),
         Node(AUDIO, "02.mp3", (), "3", stream_url="x"), Node(TEXT, "other.srt", ("字幕",), "4", download_url="x"))
FILES = {"2": [Line(1000, 0, "matched")], "4": [Line(2000, 3000, "other")]}


class LineTests(unittest.TestCase):
    def test_lines_move_and_those_before_the_track_go(self):
        lines = (Line(1000, 2000, "a"), Line(3000, 0, "b"), Line(5000, 6000, "c"))
        self.assertEqual(shifted(lines, 500)[0], Line(1500, 2500, "a"))
        self.assertEqual(shifted(lines, -3500), (Line(0, 0, "b"), Line(1500, 2500, "c")))
        self.assertIs(shifted(lines, 0), lines)

    def test_a_file_picked_by_hand_is_read_whatever_its_name_says(self):
        self.assertEqual(parse_any("[00:01.00]hi", "txt")[0].text, "hi")
        self.assertEqual(parse_any("1\n00:00:01,000 --> 00:00:02,000\nhi\n", "lrc")[0].end, 2000)
        self.assertEqual(parse_any("just words", "txt"), [])

    def test_an_encoding_chosen_by_hand_wins(self):
        self.assertEqual(decode("歌詞".encode("big5"), "big5"), "歌詞")
        self.assertEqual(decode("\ufeffhi".encode(), "utf-8"), "hi")


class SubtitleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.history = PlayHistory(str(Path(folder.name) / "history.db"))
        self.enterContext(patch("app.core.asmr.playback.subtitle_lines", side_effect=lambda _w, node, _p: FILES[node.file_id]))
        self.enterContext(patch("app.core.playback.video_player.downloaded_target", return_value=""))
        self.session = self.start()

    def start(self):
        shell = SimpleNamespace(page=Mock(), play_history=SimpleNamespace(core=self.history))
        session = AudioSession(shell, None)
        session._nodes = NODES
        session.state.tracks = tuple(queue(7, NODES)[0])
        return session

    async def show(self, session, index=0):
        session.state.index = index
        session._reset_subtitles()
        await session._load_lyrics(index, session.track)
        return [line.text for line in session.state.lyrics]

    async def test_another_file_of_the_work_and_its_timing_are_kept_for_the_track(self):
        self.assertEqual(await self.show(self.session), ["matched"])
        await self.session.choose_subtitle(NODES[3])
        await self.session.shift_subtitle(-500)
        self.assertEqual((self.session.state.lyrics[0].start, self.session.state.subtitle_from), (1500, "work"))
        later = self.start()  # the app was closed meanwhile
        self.assertEqual(await self.show(later), ["other"])
        self.assertEqual((later.state.lyrics[0].start, later.state.shift), (1500, -500))
        await later.choose_subtitle(None)
        self.assertEqual((later.state.subtitle, later.state.shift), ("01.lrc", 0))
        self.assertEqual(SubtitleChoices(self.history).get(later.track.key), SubtitleChoice())

    async def test_a_track_without_a_match_can_take_one(self):
        self.assertEqual(await self.show(self.session, 1), [])
        self.assertEqual((self.session.state.lyrics_state, self.session.has_subtitle), ("none", False))
        await self.session.choose_subtitle(NODES[3])
        self.assertTrue(self.session.has_subtitle)

    async def test_a_file_of_the_device_counts_for_its_track_until_the_app_closes(self):
        await self.show(self.session)
        self.assertFalse(self.session.use_subtitle_file("a.txt", b"no times"))
        self.assertEqual(self.session.state.subtitle, "01.lrc")
        self.assertTrue(self.session.use_subtitle_file("mine.lrc", b"[00:09.00]mine"))
        await self.session.shift_subtitle(1000)
        self.assertEqual(await self.show(self.session, 1), [])
        self.assertEqual(await self.show(self.session, 0), ["mine"])
        self.assertEqual(self.session.state.lyrics[0].start, 10_000)
        self.assertEqual(await self.show(self.start()), ["matched"])

    async def test_a_file_still_loading_does_not_replace_a_newer_choice(self):
        gate = asyncio.Event()

        async def slow(_track, node):
            await gate.wait()
            return FILES[node.file_id]

        with patch.object(self.session, "_lines_of", slow):
            loading = asyncio.ensure_future(self.show(self.session))
            await asyncio.sleep(0.05)
            self.session.use_subtitle_file("mine.lrc", b"[00:09.00]mine")
            gate.set()
            await loading
        self.assertEqual(self.session.state.subtitle, "mine.lrc")


class PickTests(unittest.IsolatedAsyncioTestCase):
    async def pick(self, file, *, mobile=False, web=False):
        picker = SimpleNamespace(pick_files=AsyncMock(return_value=[file] if file else []))
        with patch.object(pickers.ft, "FilePicker", return_value=picker):
            found = await pickers.pick_file_data("t", ["lrc"], 10, mobile=mobile, page=SimpleNamespace(web=web))
        return found, picker.pick_files.call_args.kwargs

    async def test_the_desktop_reads_the_path_and_others_get_the_contents(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "a.lrc")
            path.write_bytes(b"12345")
            found, asked = await self.pick(SimpleNamespace(name="a.lrc", size=5, path=str(path), bytes=None))
        self.assertEqual((found, asked["with_data"]), (("a.lrc", b"12345"), False))
        found, asked = await self.pick(SimpleNamespace(name="a.lrc", size=5, path=None, bytes=b"12345"), mobile=True)
        self.assertEqual((found[1], asked["with_data"], asked["allowed_extensions"]), (b"12345", True, None))
        self.assertIsNone((await self.pick(None))[0])
        with self.assertRaises(ValueError):
            await self.pick(SimpleNamespace(name="a.lrc", size=11, path=None, bytes=b""), web=True)

    async def test_a_browser_that_opens_no_dialog_is_said_so(self):
        picker = SimpleNamespace(pick_files=AsyncMock(side_effect=RuntimeError("only while handling a click")))
        with patch.object(pickers.ft, "FilePicker", return_value=picker), patch.object(pickers, "logger"):
            with self.assertRaises(ValueError):  # shown as a notice
                await pickers.pick_file_data("t", ["lrc"], 10, mobile=False, page=SimpleNamespace(web=True))
            with self.assertRaises(RuntimeError):
                await pickers.pick_file_data("t", ["lrc"], 10, mobile=False, page=SimpleNamespace(web=False))


if __name__ == "__main__":
    unittest.main()
