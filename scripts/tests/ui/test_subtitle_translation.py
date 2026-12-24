"""Translating the subtitles that play: the service, the run and what it leaves behind.  Nothing here is sent anywhere."""
from __future__ import annotations

import asyncio
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.core.asmr.lyrics import Line
from app.core.asmr.models import AUDIO, TEXT, Node
from app.core.asmr.playback import queue
from app.core.openai_api import OPENAI, Service, ServiceError
from app.core.play_history import PlayHistory
from app.core.translation import language, lines, run
from app.core.translation.store import SubtitleTranslations
from app.i18n import pinned_language
from app.ui.platform.capabilities import Capabilities
from app.ui.stores import ai_service, audio_translation
from app.ui.stores.ai_service import ADDRESS, KEPT, KEYLESS, MODEL, AiService
from app.ui.stores.audio import AudioSession

NODES = tuple(node for n in (1, 2, 3, 4) for node in (
    Node(AUDIO, f"0{n}.mp3", (), str(n), stream_url="x"), Node(TEXT, f"0{n}.lrc", (), f"{n}0", download_url="x")))
FILES = {"10": [Line(1000 * i, 0, f"one {i}") for i in range(30)], "20": [Line(1000, 0, "two"), Line(2000, 0, "♪")],
         "30": [Line(1000, 0, "three")], "40": [Line(9000, 0, "two"), Line(9500, 0, "♪")]}  # (the same words as 20)
HOME = "http://home:1234/v1"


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
        self.check = Mock()
        for patched in (patch.object(ai_service, "app_config", config), patch.object(audio_translation, "app_config", config),
                        patch.object(ai_service, "_storage", lambda: self.vault),
                        patch.object(ai_service, "notice", lambda _page, kind, *_text: self.notices.append(kind)),
                        patch("app.ui.services.notify.notice", lambda _page, kind, title, *_more: self.notices.append(title)),
                        patch.object(run, "check", self.check), patch.object(run.openai_api, "ask", self.answer)):
            patched.start()
            self.addCleanup(patched.stop)
        self.asked: list[list[int]] = []
        self.services: list[Service] = []
        self.replies: list = []  # to the next requests: an error, or what the model says instead of translating
        self.tasks: list[asyncio.Task] = []  # what the page was given to do

    async def asyncTearDown(self):
        await self.settled()  # Windows deletes no database that is being read

    async def settled(self) -> None:
        """Until the look-ups of a translation are through."""
        while self.tasks:
            await self.tasks.pop()

    def answer(self, service, _model, instructions, text, _tool) -> tuple[list[dict], str]:
        rows = [row.split("|", 1) for row in text.partition("<lines>\n")[2].partition("\n</lines>")[0].split("\n")]
        self.asked.append([int(number) - 1 for number, _text in rows])
        self.services.append(service)
        reply = self.replies.pop(0) if self.replies else None
        if isinstance(reply, Exception):
            raise reply
        if reply is not None:
            return [], reply
        into = next(key for key in ("en", "ja") if f"into {language(key).english}." in instructions)
        return [{"lines": [{"number": number, "text": f"{into}:{said}"} for number, said in rows]}], ""

    def shell(self, host="native", url=""):
        page = SimpleNamespace(run_task=lambda fn, *args: self.tasks.append(asyncio.ensure_future(fn(*args))),
                               web=host != "native", url=url)
        return SimpleNamespace(page=page, caps=Capabilities("macos", host), loop=asyncio.get_running_loop(),
                               play_history=SimpleNamespace(core=self.history))


class ServiceTests(Case):
    async def test_a_service_counts_once_its_model_translates(self):
        ai = AiService(self.shell())
        self.assertFalse(ai.ready or ai.has_key)
        for address, key in (("api.openai.com", "sk-1"), (OPENAI, "two words"), (OPENAI, "schlüssel")):
            with self.assertRaises(ServiceError):
                await ai.use(address, key, "small", keep=True)
        self.check.assert_not_called()
        self.check.side_effect = ServiceError("no")
        with self.assertRaises(ServiceError):
            await ai.use(OPENAI, "sk-1", "small", keep=True)
        self.assertEqual((ai.ready, self.vault.kept, self.values), (False, {}, {}))
        with self.assertRaises(ServiceError):
            await ai.service()
        self.check.side_effect = None
        self.assertTrue(await ai.use("https://api.openai.com", "  sk-2 ", "small", keep=True))
        self.assertEqual((await ai.service(), list(self.vault.kept.values())), (Service(OPENAI, "sk-2"), [f"{OPENAI}\nsk-2"]))
        self.assertEqual(self.values, {ADDRESS: OPENAI, MODEL: "small", KEYLESS: False, KEPT: True})  # (and no key)

        later = AiService(self.shell())  # the next start: the key is read when it is needed
        self.assertTrue(later.ready and not later.state.entered)
        self.assertTrue(await later.use(OPENAI, "", "large", keep=True))  # another model: with the key there is
        self.assertEqual((self.check.call_args.args, later.state.model), ((Service(OPENAI, "sk-2"), "large"), "large"))
        self.assertTrue(await later.use(OPENAI, "sk-3", "large", keep=False))  # another key, for now: the one kept goes
        self.assertEqual((self.vault.kept, self.values[KEPT], later.ready), ({}, False, True))
        self.assertFalse(AiService(self.shell()).ready)

    async def test_the_key_goes_to_no_other_address(self):
        ai = AiService(self.shell())
        await ai.use(OPENAI, "sk-1", "small", keep=True)
        with patch.object(ai_service.openai_api, "models", side_effect=lambda service: [service.key]):
            self.assertEqual(await ai.models(OPENAI, ""), ["sk-1"])
            self.assertEqual(await ai.models("https://other.example/v1", ""), [""])
        self.values[ADDRESS] = "https://other.example/v1"  # a settings file from somewhere else
        later = AiService(self.shell())
        with self.assertRaises(ServiceError):
            await later.service()
        self.assertFalse(later.ready)

    async def test_a_service_at_home_needs_no_key(self):
        ai = AiService(self.shell())
        await ai.use(OPENAI, "sk-1", "small", keep=True)
        self.assertTrue(await ai.use(HOME, "", "local", keep=True))
        self.assertEqual((ai.keyless, self.vault.kept), (True, {}))
        later = AiService(self.shell())
        self.assertEqual((later.ready, later.keyless, await later.service()), (True, True, Service(HOME)))
        await later.remove()
        self.assertEqual((later.ready, AiService(self.shell()).ready), (False, False))

    async def test_a_dialog_closed_during_the_check_changes_nothing(self):
        ai = AiService(self.shell())
        await ai.use(OPENAI, "sk-1", "small", keep=True)
        self.assertFalse(await ai.use(HOME, "sk-2", "local", keep=True, still=lambda: False))
        self.assertEqual((await ai.service(), ai.state.model), (Service(OPENAI, "sk-1"), "small"))
        self.assertEqual(list(self.vault.kept.values()), [f"{OPENAI}\nsk-1"])

    async def test_a_key_that_is_gone_from_the_storage_is_asked_for_again(self):
        await AiService(self.shell()).use(OPENAI, "sk-1", "small", keep=True)
        self.vault.kept.clear()
        later = AiService(self.shell())
        with self.assertRaises(ServiceError):
            await later.service()
        self.assertEqual((later.ready, self.values[KEPT], later.state.error), (False, False, "Enter the API key first."))
        self.assertEqual(later.state.address, OPENAI)  # only the key has to be entered

    async def test_without_a_storage_the_key_lasts_until_the_window_closes(self):
        self.vault.set = AsyncMock(side_effect=OSError)
        ai = AiService(self.shell())
        self.assertTrue(await ai.use(OPENAI, "sk-1", "small", keep=True))
        self.assertEqual((ai.ready, ai.state.kept, self.notices), (True, False, ["warning"]))
        self.assertFalse(AiService(self.shell()).ready)
        await ai.remove()
        self.assertEqual((ai.ready, ai.state.address, ai.state.model, self.values[ADDRESS]), (False, "", "", ""))

    async def test_a_browser_window_needs_a_safe_way_and_keeps_no_key(self):
        for host, url, offered in (("server", "ws://192.168.1.2:8550", False), ("server", "wss://nas.example", True),
                                   ("server", "ws://localhost:8550", True), ("browser", "https://page.example/", False)):
            self.assertEqual(AiService(self.shell(host, url)).offered, offered, (host, url))
        ai = AiService(self.shell("server", "wss://nas.example"))
        self.assertTrue(await ai.use(OPENAI, "sk-1", "small", keep=True))
        self.assertEqual((ai.ready, self.vault.kept, self.values.get(KEPT)), (True, {}, None))
        self.assertNotIn("sk-1", str(self.values))
        self.assertFalse(AiService(self.shell("server", "wss://nas.example")).ready)  # another window has none


class RunTests(Case):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        for patched in (patch("app.core.asmr.playback.subtitle_lines", side_effect=lambda _w, node, _p: FILES[node.file_id]),
                        patch("app.core.playback.video_player.downloaded_target", return_value="")):
            patched.start()
            self.addCleanup(patched.stop)
        self.session = await self.start()
        self.translation.set_language("en")
        await self.translation.ai.use(OPENAI, "sk-1", "small", keep=False)

    async def start(self, host="native", index=0) -> AudioSession:
        self.session = session = AudioSession(self.shell(host, "wss://nas.example"), None)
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
        self.assertEqual(self.asked, [list(range(5, 25)), list(range(25, 30)), list(range(5))])  # from the line spoken on
        self.assertEqual(self.texts()[0], "en:one 0")
        self.assertEqual((state.done, state.total, state.found, state.failed, state.made_by),
                         (30, 30, 30, False, "small"))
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
        self.assertEqual(self.translation.state.ahead, 0)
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

    async def test_a_subtitle_opened_from_the_device_goes_first_here_too(self):
        await self.go(1)
        own = self.session.track.key
        self.session._device_subtitles[own] = ("mine.srt", tuple(FILES["10"][:3]), 0)
        await self.go(3)
        self.translation.set_whole(True)
        await self.translation.count()
        self.assertEqual((self.translation.state.subtitles, self.translation.state.ahead), (4, 35))
        await self.run_it()
        self.assertEqual((await self.go(1)), ["en:one 0", "en:one 1", "en:one 2"])

    async def test_what_is_answered_for_another_track_does_not_show_with_this_one(self):
        begun, gate = threading.Event(), threading.Event()

        def slow(*args):
            begun.set()
            gate.wait(5)
            return self.answer(*args)

        with patch.object(run.openai_api, "ask", slow):
            running = asyncio.ensure_future(self.run_it())
            await asyncio.to_thread(begun.wait, 5)
            await self.go(1)
            gate.set()
            await running
        self.assertEqual((self.texts(), self.translation.state.found), (["two", "♪"], 0))
        self.assertEqual((await self.go(0))[0], "en:one 0")

    async def test_a_stop_keeps_what_came_and_the_rest_can_follow(self):
        seen = {}

        def stopping(*args):
            if len(self.asked) == 1:
                self.translation.stop()
                seen["stopping"] = self.translation.state.stopping
                return [], ""
            return self.answer(*args)

        with patch.object(run.openai_api, "ask", stopping):
            await self.run_it()
        state = self.translation.state
        self.assertTrue(seen["stopping"])
        self.assertEqual((state.running, state.stopping, state.failed, state.done), (False, False, False, 20))
        self.assertIn("Stopped", state.report)
        self.assertEqual((self.texts()[0], self.texts()[29]), ("en:one 0", "one 29"))
        await self.run_it()
        self.assertEqual((self.asked[-1], self.texts()[29]), (list(range(20, 30)), "en:one 29"))
        await self.go(1)
        self.assertEqual(state.report, "")  # it was about the other lines

    async def test_a_model_that_translates_nothing_ends_the_run_with_its_words(self):
        self.replies = ["I cannot help with that."] * 2
        self.translation.set_whole(True)
        await self.run_it()
        state = self.translation.state
        self.assertEqual((len(self.asked), state.failed, self.texts()[0]), (2, True, "one 0"))
        self.assertIn("It says: I cannot help with that.", state.report)
        self.translation.set_whole(False)
        await self.go(2)  # one line only, and nothing for it
        self.replies = ["No."]
        await self.run_it()
        self.assertEqual((state.failed, "No." in state.report), (True, True))

    async def test_a_key_that_is_refused_stays_and_the_reason_is_shown(self):
        self.replies = [ServiceError("not this key")]  # (OpenAI says so now and then of a key that is fine)
        await self.run_it()
        state = self.translation.state
        self.assertEqual((self.translation.ai.ready, state.report, state.failed), (True, "not this key", True))
        await self.run_it()
        self.assertEqual((state.found, state.failed), (30, False))

    async def test_nothing_is_sent_after_a_stop_while_the_subtitles_are_read(self):
        self.translation.set_whole(True)
        real, read = self.translation._piece_of, []

        async def stopped_meanwhile(track):
            read.append(track)
            self.translation.stop()
            return await real(track)

        with patch.object(self.translation, "_piece_of", stopped_meanwhile):
            await self.run_it()
        self.assertEqual((len(read), self.asked, self.translation.state.running), (1, [], False))
        self.assertIn("Stopped", self.translation.state.report)

    async def test_a_window_that_closes_says_nothing_more(self):
        def closing(*_args):
            self.translation.close()
            return [], ""

        with patch.object(run.openai_api, "ask", closing):
            await self.run_it()
        self.assertEqual((self.notices, self.translation.state.report), ([], ""))

    async def test_a_browser_window_leaves_its_translations_on_the_server(self):
        await self.start("server")
        await self.translation.ai.use(OPENAI, "sk-1", "small", keep=False)
        await self.run_it()
        self.assertEqual(SubtitleTranslations(self.history).count(), 0)  # (the window's own history ends with it)
        await self.start("server")  # another window
        self.assertEqual(self.texts()[0], "en:one 0")
        await self.translation.clear()
        self.assertEqual((self.texts()[0], await self.translation.kept()), ("one 0", 0))


if __name__ == "__main__":
    unittest.main()
