"""The floating lyrics: what they show, what is remembered, and when their window is there."""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.core.asmr.lyrics import Line
from app.core.asmr.playback import Track
from app.ui.services import lyrics_window
from app.ui.stores import floating_lyrics
from app.ui.stores.floating_lyrics import FloatingLyrics, LyricView, view_of

_LyricsWindow = lyrics_window.LyricsWindow  # the tests put a fake in its place
LINES = (Line(1000, 2000, "one"), Line(3000, 0, "two"))


class FakeWindow:
    def __init__(self, owner):
        self.owner, self.shown, self.closed = owner, 0, 0
        self.opens = True

    async def open(self):
        return self.opens

    async def close(self):
        self.closed += 1

    def show(self):
        self.shown += 1

    def reset_place(self):
        pass

    kill = Mock()


class FloatingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.saved = {}
        config = SimpleNamespace(get_ui_value=lambda key, default="": self.saved.get(key, default),
                                 set_ui_value=self.saved.__setitem__)
        self.enterContext(patch.object(floating_lyrics, "app_config", config))
        self.enterContext(patch.object(lyrics_window, "LyricsWindow", FakeWindow))
        self.shell = SimpleNamespace(
            page=SimpleNamespace(run_task=lambda fn, *args: asyncio.ensure_future(fn(*args))),
            caps=SimpleNamespace(floating_lyrics=True, desktop=True, mobile=False),
            audio=SimpleNamespace(ref=SimpleNamespace(current=None)))

    def test_it_shows_the_line_spoken_and_the_next_or_the_title(self):
        state = SimpleNamespace(lyrics=LINES, lyric=0, near=0, playing=True, work_title="work")
        audio = SimpleNamespace(state=state, track=Track("k", "track.mp3"))
        self.assertEqual(view_of(audio), LyricView("one", "two", True))
        state.lyric, state.near = -1, 1
        self.assertEqual(view_of(audio), LyricView("", "", True))
        state.lyrics = ()
        self.assertEqual(view_of(audio), LyricView("track", "", True))

    async def test_a_translation_takes_the_row_of_the_next_line(self):
        state = SimpleNamespace(lyrics=(Line(1000, 0, "一", "one"), Line(3000, 0, "……")), lyric=0, near=0, playing=True)
        audio = SimpleNamespace(state=state, track=None)
        lyrics = FloatingLyrics(self.shell)
        self.assertEqual((lyrics.second(view_of(audio)), lyrics.two_rows(view_of(audio))), ("one", True))
        state.lyric = state.near = 1  # one without: its row stays, so the window keeps its height
        self.assertEqual((lyrics.second(view_of(audio)), lyrics.two_rows(view_of(audio))), ("", True))
        lyrics.state.following = True
        self.assertEqual(lyrics.second(LyricView("一", "two", True, "one")), "one")
        self.assertEqual(lyrics.second(LyricView("一", "two", True)), "two")

    async def test_the_window_is_there_while_it_is_on_and_something_plays(self):
        lyrics = FloatingLyrics(self.shell)
        await lyrics.turn_on()
        self.assertIsNone(lyrics._window)
        lyrics.sync(True, LyricView("one"))
        window = lyrics._window
        lyrics.sync(True, LyricView("two"))
        self.assertEqual(window.shown, 1)
        lyrics.sync(False, LyricView())
        await asyncio.sleep(0)
        self.assertEqual((lyrics._window, window.closed), (None, 1))
        self.assertTrue(FloatingLyrics(self.shell).state.on)  # and again at the next start

    async def test_a_window_the_system_closed_turns_it_off(self):
        lyrics = FloatingLyrics(self.shell)
        await lyrics.turn_on()
        lyrics.sync(True, LyricView("one"))
        lyrics.window_gone(lyrics._window)
        await asyncio.sleep(0.01)
        self.assertEqual((lyrics._window, lyrics.state.on), (None, False))

    async def test_look_and_place_are_remembered_and_a_broken_record_is_ignored(self):
        lyrics = FloatingLyrics(self.shell)
        await lyrics.larger()
        await lyrics.next_color()
        await lyrics.lock()
        await lyrics.toggle_next()
        lyrics.window_moved(10, 20)
        await asyncio.sleep(0)
        lyrics.close()
        again = FloatingLyrics(self.shell).state
        self.assertEqual((again.size, again.color, again.locked, again.following, again.place),
                         (floating_lyrics.DEFAULT_SIZE + 1, 1, True, True, (10.0, 20.0)))
        self.saved[floating_lyrics.SAVED] = "[1"
        self.assertEqual(FloatingLyrics(self.shell).state.size, floating_lyrics.DEFAULT_SIZE)

    async def test_android_asks_for_the_permission_first_and_draws_from_the_player(self):
        self.shell.caps = SimpleNamespace(floating_lyrics=True, desktop=False, mobile=True)
        video = SimpleNamespace(floating_lyrics_allowed=AsyncMock(return_value=False))
        self.shell.audio.ref.current = video
        lyrics = FloatingLyrics(self.shell)
        with patch("app.ui.services.notify.notice") as notice:
            await lyrics.turn_on()
        notice.assert_called_once()
        self.assertEqual((lyrics.state.on, lyrics.overlay(LyricView("one"))), (False, ""))
        video.floating_lyrics_allowed.return_value = True
        await lyrics.turn_on()
        drawn = json.loads(lyrics.overlay(LyricView("一", "two")))
        self.assertEqual((drawn["text"], drawn["next"], drawn["locked"]), ("一", "", False))
        await lyrics.toggle_next()
        self.assertEqual(json.loads(lyrics.overlay(LyricView("一", "two")))["next"], "two")

    def test_the_window_has_room_for_the_next_line_only_when_it_shows(self):
        lyrics = FloatingLyrics(self.shell)
        window = _LyricsWindow(lyrics)
        window._make_controls()
        window.page = SimpleNamespace(window=SimpleNamespace(), update=lambda: None)
        lyrics.view = LyricView("one", "two")
        window.show()
        alone = window.page.window.height
        self.assertFalse(window.second.visible)
        lyrics.state.following = True
        window.show()
        self.assertTrue(window.second.visible)
        self.assertGreater(window.page.window.height, alone)

    def test_a_long_line_shrinks_to_two_rows(self):
        self.assertEqual(lyrics_window.fitting("short", 46), 46)
        self.assertLess(lyrics_window.fitting("a long line of words " * 6, 46), 46)
        self.assertLess(lyrics_window.fitting("a line of words " * 6, 28, 1), 28)  # the second row is one


@unittest.skipIf(sys.platform == "win32", "a job object there")
class ClientLifeTests(unittest.TestCase):
    """The client ends with the app, also when the app is killed."""

    CODE = ("import sys; from pathlib import Path; from app.ui.services.lyrics_window import start_client; "
            "p, _ = start_client(Path('/bin/sleep'), '321.5'); print(p.pid, flush=True); sys.stdin.read()")

    def children(self, parent: int) -> list[int]:
        listing = subprocess.run(["ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True).stdout
        return [int(row.split()[0]) for row in listing.splitlines()
                if int(row.split()[1]) == parent and "/bin/sleep 321.5" in row]

    def alive(self, pid: int) -> bool:
        return bool(subprocess.run(["ps", "-o", "pid=", "-p", str(pid)], capture_output=True, text=True).stdout.strip())

    def test_a_killed_app_takes_its_client_along(self):
        root = Path(__file__).resolve().parents[3]
        app = subprocess.Popen([sys.executable, "-c", self.CODE], cwd=root, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, text=True)
        self.addCleanup(app.stdout.close)
        self.addCleanup(app.stdin.close)
        watcher = int(app.stdout.readline())
        until = time.monotonic() + 5
        while not (client := self.children(watcher)) and time.monotonic() < until:
            time.sleep(0.05)
        self.assertEqual(len(client), 1)
        app.kill()
        app.wait()
        until = time.monotonic() + 8
        while self.alive(client[0]) and time.monotonic() < until:
            time.sleep(0.1)
        self.assertFalse(self.alive(client[0]))


if __name__ == "__main__":
    unittest.main()
