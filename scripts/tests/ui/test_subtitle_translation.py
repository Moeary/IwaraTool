"""Translating the subtitles that play: the API key, the run and what it leaves behind.  Nothing here is sent anywhere."""
from __future__ import annotations

import asyncio
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.core.asmr.lyrics import Line
from app.core.asmr.models import AUDIO, TEXT, Node
from app.core.asmr.playback import queue
from app.core.play_history import PlayHistory
from app.core.translation import MODELS, TranslationError, claude, lines
from app.core.translation.store import SubtitleTranslations
from app.i18n import pinned_language
from app.ui.platform.capabilities import Capabilities
from app.ui.stores import audio_translation, claude_key
from app.ui.stores.audio import AudioSession
from app.ui.stores.claude_key import ClaudeKey

NODES = tuple(node for n in (1, 2, 3, 4) for node in (
    Node(AUDIO, f"0{n}.mp3", (), str(n), stream_url="x"), Node(TEXT, f"0{n}.lrc", (), f"{n}0", download_url="x")))
FILES = {"10": [Line(1000 * i, 0, f"one {i}") for i in range(30)], "20": [Line(1000, 0, "two"), Line(2000, 0, "♪")],
         "30": [Line(1000, 0, "three")], "40": [Line(9000, 0, "two"), Line(9500, 0, "♪")]}  # (the same words as 20)


class Vault:
    def __init__(self):
        self.kept: dict[str, str] = {}

    async def get(self, key, **_options):
        return self.kept.get(key)

    async def set(self, key, value, **_options):
        self.kept[key] = value

    async def remove(self, key, **_options):
        self.kept.pop(key, None)


class Case(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(pinned_language("en"))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.values: dict = {}
        config = SimpleNamespace(
            app_data_dir=folder.name, history_db_path=str(Path(folder.name) / "server.db"),
            get_ui_value=lambda key, default="": self.values.get(key, default), set_ui_value=self.values.__setitem__,
            get_ui_flag=lambda key: bool(self.values.get(key)))
        self.vault, self.notices = Vault(), []
        self.history = PlayHistory(str(Path(folder.name) / "history.db"))
        for patched in (patch.object(claude_key, "app_config", config), patch.object(audio_translation, "app_config", config),
                        patch.object(claude_key, "_storage", lambda: self.vault),
                        patch.object(claude_key, "notice", lambda _page, kind, *_text: self.notices.append(kind)),
                        patch("app.ui.services.notify.notice", lambda _page, kind, title, *_more: self.notices.append(title)),
                        patch.object(claude, "check_key"), patch.object(claude, "connected", self.connected),
                        patch.object(claude, "translate", self.translate)):
            patched.start()
            self.addCleanup(patched.stop)
        self.asked: list[list[int]] = []
        self.keys: list[str] = []
        self.reasons: list = []  # how the next requests end: a stop reason or an error
        self.tasks: list[asyncio.Task] = []  # what the page was given to do

    async def asyncTearDown(self):
        await self.settled()  # Windows deletes no database that is being read

    async def settled(self) -> None:
        """Until the look-ups of a translation are through."""
        while self.tasks:
            await self.tasks.pop()

    @contextmanager
    def connected(self, key):
        self.keys.append(key)
        yield None

    def translate(self, _client, model, language, texts, batch, _done, answer, usage, _token) -> str:
        self.asked.append(list(batch))
        end = self.reasons.pop(0) if self.reasons else "end_turn"
        if isinstance(end, Exception):
            raise end
        if end == "end_turn":
            answer.found.update({index: f"{language.key}:{texts[index]}" for index in batch})
            usage.add(model, 1000, 1000)
        return end

    def shell(self, host="native", url=""):
        page = SimpleNamespace(run_task=lambda fn, *args: self.tasks.append(asyncio.ensure_future(fn(*args))),
                               web=host != "native", url=url)
        return SimpleNamespace(page=page, caps=Capabilities("macos", host), loop=asyncio.get_running_loop(),
                               play_history=SimpleNamespace(core=self.history))


class KeyTests(Case):
    async def test_a_key_counts_once_anthropic_takes_it(self):
        key = ClaudeKey(self.shell())
        claude.check_key.side_effect = TranslationError("no", claude.KEY)
        for text in ("", "two words", "schlüssel"):
            self.assertFalse(await key.enter(text, keep=True))
        claude.check_key.assert_not_called()
        self.assertFalse(await key.enter("sk-1", keep=True))
        self.assertEqual((key.state.error, key.ready, self.vault.kept, self.values), ("no", False, {}, {}))
        with self.assertRaises(TranslationError):
            await key.value()
        claude.check_key.side_effect = None
        self.assertTrue(await key.enter("  sk-2 ", keep=True))
        self.assertEqual((await key.value(), key.state.error, list(self.vault.kept.values())), ("sk-2", "", ["sk-2"]))
        self.assertEqual(self.values, {claude_key.KEPT: True})  # only that there is one

        later = ClaudeKey(self.shell())  # the next start: read when it is needed
        self.assertTrue(later.ready and not later.state.entered)
        self.assertEqual(await later.value(), "sk-2")
        self.assertTrue(await later.enter("sk-3", keep=False))  # another, for now: the one kept goes
        self.assertEqual((self.vault.kept, self.values[claude_key.KEPT], later.ready), ({}, False, True))
        self.assertFalse(ClaudeKey(self.shell()).ready)

    async def test_a_dialog_closed_during_the_check_changes_nothing(self):
        key = ClaudeKey(self.shell())
        await key.enter("sk-1", keep=True)
        self.assertFalse(await key.enter("sk-2", keep=True, still=lambda: False))
        self.assertEqual((await key.value(), list(self.vault.kept.values())), ("sk-1", ["sk-1"]))

    async def test_one_that_is_gone_from_the_storage_is_asked_for_again(self):
        key = ClaudeKey(self.shell())
        await key.enter("sk-1", keep=True)
        self.vault.kept.clear()
        later = ClaudeKey(self.shell())
        with self.assertRaises(TranslationError) as raised:
            await later.value()
        self.assertEqual((raised.exception.kind, later.ready, self.values[claude_key.KEPT]), (claude.KEY, False, False))

    async def test_without_a_storage_it_lasts_until_the_window_closes(self):
        self.vault.set = AsyncMock(side_effect=OSError)
        key = ClaudeKey(self.shell())
        self.assertTrue(await key.enter("sk-1", keep=True))
        self.assertEqual((key.ready, key.state.kept, self.notices), (True, False, ["warning"]))
        await key.forget("refused")
        self.assertEqual((key.ready, key.state.error), (False, "refused"))

    async def test_a_browser_window_needs_a_safe_way_and_keeps_none(self):
        for host, url, offered in (("server", "http://192.168.1.2:8550/", False), ("server", "https://nas.example/", True),
                                   ("server", "http://localhost:8550/", True), ("browser", "https://page.example/", False)):
            self.assertEqual(ClaudeKey(self.shell(host, url)).offered, offered, (host, url))
        key = ClaudeKey(self.shell("server", "https://nas.example/"))
        self.assertTrue(await key.enter("sk-1", keep=True))
        self.assertEqual((key.ready, self.vault.kept, self.values), (True, {}, {}))
        self.assertFalse(ClaudeKey(self.shell("server", "https://nas.example/")).ready)  # another window has none


class RunTests(Case):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        for patched in (patch("app.core.asmr.playback.subtitle_lines", side_effect=lambda _w, node, _p: FILES[node.file_id]),
                        patch("app.core.playback.video_player.downloaded_target", return_value="")):
            patched.start()
            self.addCleanup(patched.stop)
        self.session = await self.start()
        self.translation.set_language("en")
        await self.translation.key.enter("sk-1", keep=False)

    async def start(self, host="native", index=0) -> AudioSession:
        self.session = session = AudioSession(self.shell(host, "https://nas.example/"), None)
        session._nodes = NODES
        session.state.tracks = tuple(queue(7, NODES)[0])
        self.translation = session.translation
        await self.go(index)
        return session

    async def go(self, index: int) -> list[str]:
        """Play a track; what its lines say."""
        self.session.state.index = index
        self.session._reset_subtitles()
        await self.session._load_lyrics(self.session.track)
        await self.settled()
        return self.texts()

    def texts(self) -> list[str]:
        return [line.text for line in self.session.state.lyrics]

    async def run_it(self) -> None:
        await self.translation.start()
        await asyncio.sleep(0)

    async def test_the_lines_change_and_come_back_the_next_time(self):
        state = self.translation.state
        self.session.state.position = 5_500
        await self.translation.count()
        self.assertEqual((state.ahead, state.subtitles, state.words), (30, 1, 30))
        await self.run_it()
        self.assertEqual(self.asked, [list(range(5, 29)), [29], list(range(5))])  # from the line spoken on
        self.assertEqual(self.texts()[0], "en:one 0")
        self.assertEqual((state.done, state.total, state.found, state.failed, state.made_by),
                         (30, 30, 30, False, MODELS[0].id))
        self.assertAlmostEqual(state.dollars, 3 * 0.024)
        self.assertEqual(self.notices, [state.report])
        self.translation.set_view(lines.BOTH)
        self.assertEqual((self.session.state.lyrics[0].text, self.session.state.lyrics[0].under), ("one 0", "en:one 0"))
        self.translation.set_view(lines.ORIGINAL)
        self.assertEqual(self.session.state.lyrics[0], FILES["10"][0])

        await self.start()  # the app was closed meanwhile: the view and the language are remembered
        self.assertEqual((self.translation.state.view, self.translation.language.key), (lines.ORIGINAL, "en"))
        self.translation.set_view(lines.TRANSLATED)
        self.assertEqual(self.texts()[0], "en:one 0")
        await self.translation.count()
        self.assertEqual((self.translation.state.ahead, self.translation.state.dollars_ahead), (0, 0))
        self.asked.clear()
        self.translation.set_language("ja")
        self.assertEqual(self.texts()[0], "one 0")  # none in this one yet
        self.translation.set_language("en")
        await self.settled()
        self.assertEqual((self.texts()[0], self.asked), ("en:one 0", []))
        self.assertEqual(await self.translation.kept(), 1)
        await self.translation.drop()
        self.assertEqual((self.texts()[0], self.translation.state.found, await self.translation.kept()), ("one 0", 0, 0))

    async def test_a_run_right_after_the_track_changed_sends_only_what_is_missing(self):
        await self.run_it()
        self.asked.clear()
        self.session.state.index = 1
        self.session._reset_subtitles()
        await self.session._load_lyrics(self.session.track)
        self.session.state.index = 0
        self.session._reset_subtitles()
        await self.session._load_lyrics(self.session.track)
        self.assertEqual(self.translation._found, {})  # not looked up yet
        await self.run_it()
        self.assertEqual(self.asked, [])

    async def test_every_track_the_next_ones_first_and_the_same_words_once(self):
        await self.go(2)
        self.translation.set_whole(True)
        await self.translation.count()
        self.assertEqual((self.translation.state.subtitles, self.translation.state.ahead), (3, 32))
        await self.run_it()
        self.assertEqual(self.asked[:2], [[0], [0]])  # 03, 04 (02 has the same words), then 01
        self.assertEqual(sum(map(len, self.asked)), 32)
        for index, first in enumerate(("en:one 0", "en:two", "en:three", "en:two")):
            self.assertEqual((await self.go(index))[0], first)

    async def test_what_is_answered_for_another_track_does_not_show_with_this_one(self):
        begun, gate = threading.Event(), threading.Event()
        real = self.translate

        def slow(*args):
            begun.set()
            gate.wait(5)
            return real(*args)

        with patch.object(claude, "translate", slow):
            running = asyncio.ensure_future(self.run_it())
            await asyncio.to_thread(begun.wait, 5)
            await self.go(1)
            gate.set()
            await running
        self.assertEqual((self.texts(), self.translation.state.found), (["two", "♪"], 0))
        self.assertEqual((await self.go(0))[0], "en:one 0")

    async def test_a_stop_keeps_what_came_and_the_rest_can_follow(self):
        token = {}

        def stopping(*args):
            if len(self.asked) == 1:
                self.translation.stop()
                token["stopping"] = self.translation.state.stopping
                return claude.STOPPED
            return self.translate(*args)

        with patch.object(claude, "translate", stopping):
            await self.run_it()
        state = self.translation.state
        self.assertTrue(token["stopping"])
        self.assertEqual((state.running, state.stopping, state.failed, state.done), (False, False, False, 24))
        self.assertIn("Stopped", state.report)
        self.assertEqual((self.texts()[0], self.texts()[29]), ("en:one 0", "one 29"))
        await self.run_it()
        self.assertEqual((self.asked[-1], self.texts()[29]), (list(range(24, 30)), "en:one 29"))
        await self.go(1)
        self.assertEqual(state.report, "")  # it was about the other lines

    async def test_after_two_refusals_nothing_more_is_sent(self):
        self.reasons = [claude.REFUSED, claude.REFUSED]
        self.translation.set_whole(True)
        await self.run_it()
        self.assertEqual((len(self.asked), self.translation.state.failed, self.texts()[0]), (2, True, "one 0"))
        self.assertIn("declined", self.translation.state.report)

    async def test_a_key_no_longer_taken_is_forgotten_and_the_reason_shown(self):
        self.reasons = [TranslationError("no longer valid", claude.KEY)]
        await self.run_it()
        key, state = self.translation.key, self.translation.state
        self.assertEqual((key.ready, key.state.error, state.report, state.failed), (False, "no longer valid",
                                                                                    "no longer valid", True))
        await self.run_it()  # without one: nothing is sent
        self.assertEqual((len(self.asked), self.keys), (1, ["sk-1"]))

    async def test_a_window_that_closes_says_nothing_more(self):
        def closing(*_args):
            self.translation.close()
            return claude.STOPPED

        with patch.object(claude, "translate", closing):
            await self.run_it()
        self.assertEqual((self.notices, self.translation.state.report), ([], ""))

    async def test_a_browser_window_leaves_its_translations_on_the_server(self):
        await self.start("server")
        await self.translation.key.enter("sk-1", keep=False)
        await self.run_it()
        self.assertEqual(SubtitleTranslations(self.history).count(), 0)  # (the window's own history ends with it)
        await self.start("server")  # another window
        self.assertEqual(self.texts()[0], "en:one 0")
        await self.translation.clear()
        self.assertEqual((self.texts()[0], await self.translation.kept()), ("one 0", 0))


if __name__ == "__main__":
    unittest.main()
