"""Subtitle parsing for the audio player, and the player reference the sleep timer keeps."""
from __future__ import annotations

import asyncio
import unittest

from app.core.asmr import lyrics


class LyricsTests(unittest.TestCase):
    def test_lrc_with_several_stamps_and_offset(self):
        text = "[ti:x]\n[offset:500]\n[00:01.50][00:10.00]hello <b>there</b>\n[00:05.2]second\n[00:07.00]\n"
        lines = lyrics.parse(text, "lrc")
        self.assertEqual([(l.start, l.text) for l in lines], [(1000, "hello there"), (4700, "second"), (9500, "hello there")])
        self.assertEqual(lyrics.line_at(lines, 0), -1)
        self.assertEqual(lyrics.line_at(lines, 4700), 1)
        self.assertEqual(lyrics.line_at(lines, 99_000), 2)

    def test_lrc_times_are_written_in_several_ways(self):
        times = {"[00:12.34]": 12_340, "[00:12,34]": 12_340, "[00:12:34]": 12_340, "[0:12]": 12_000, "[75:00.5]": 4_500_500,
                 "[1:02:03.50]": 3_723_500, "[01:02:03,5]": 3_723_500, "[00:12.345678]": 12_345, "  [00:12.34]": 12_340}
        for stamp, start in times.items():
            with self.subTest(stamp=stamp):
                self.assertEqual([(l.start, l.text) for l in lyrics.parse(f"{stamp}words", "lrc")], [(start, "words")])
        both = lyrics.parse("[00:12,34][1:00:01.00]twice\n[ar:who]\n[1:2:3:4.5]no time\n", "lrc")
        self.assertEqual([(l.start, l.text) for l in both], [(12_340, "twice"), (3_601_000, "twice")])

    def test_vtt_and_srt_cues_with_gaps(self):
        vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:02.500\nOne\nline\n\n00:04.000 --> 00:05.000\n<i>Two</i>\n"
        lines = lyrics.parse(vtt, "vtt")
        self.assertEqual([(l.start, l.end, l.text) for l in lines], [(1000, 2500, "One line"), (4000, 5000, "Two")])
        self.assertEqual(lyrics.line_at(lines, 3000), -1)  # between cues
        srt = "1\n00:00:01,200 --> 00:00:02,000\nThree\n"
        self.assertEqual(lyrics.parse(srt, "srt")[0].start, 1200)

    def test_ass_dialogue(self):
        text = "[Events]\nDialogue: 0,0:00:01.50,0:00:03.00,Default,,0,0,0,,{\\i1}Four\\Nfive\n"
        line = lyrics.parse(text, "ass")[0]
        self.assertEqual((line.start, line.end, line.text), (1500, 3000, "Four five"))

    def test_gbk_text_is_not_read_as_shift_jis(self):
        from app.core.asmr.lyrics import decode

        self.assertEqual(decode("欢迎回来".encode("gb18030")), "欢迎回来")
        self.assertEqual(decode("おかえりなさい".encode("shift_jis")), "おかえりなさい")

    def test_decode_falls_back_to_shift_jis(self):
        self.assertEqual(lyrics.decode("こんにちは".encode("shift_jis")), "こんにちは")
        self.assertEqual(lyrics.decode("﻿abc".encode("utf-8")), "abc")


class PlayerRefTests(unittest.TestCase):
    def test_player_ref_can_join_the_sleep_timer_set(self):
        from app.ui.stores.audio import PlayerRef

        ref = PlayerRef()
        self.assertIn(ref, {ref})  # an unhashable ref crashed the app when playback started


class WorkModelTests(unittest.TestCase):
    def test_a_cancelled_page_effect_does_not_cancel_loading(self):
        import asyncio
        import json
        import threading
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch

        from app.core.asmr import client, models
        from app.ui.stores.works import Works

        fixtures = Path(__file__).with_name("asmr_fixtures")
        work = models.parse_work(json.loads((fixtures / "work.json").read_text(encoding="utf-8")))
        nodes = models.parse_tree(json.loads((fixtures / "tracks.json").read_text(encoding="utf-8")))
        gate = threading.Event()

        def slow_work(_work_id):
            gate.wait(5)
            return work

        async def run():
            store = Works(SimpleNamespace(downloads=None), None)
            model = store.model(work.key)
            first = asyncio.ensure_future(model.start())
            await asyncio.sleep(0.05)
            first.cancel()  # the page remounted: Flet cancels the effect that started loading
            await asyncio.gather(first, return_exceptions=True)
            gate.set()
            await model.start()  # the remounted page waits for the same load
            return model

        with patch.object(client, "work", side_effect=slow_work), \
                patch.object(client, "tracks", return_value=nodes), \
                patch.object(client, "similar", return_value=client.WorksPage([], 0, 1, 20)):
            model = asyncio.run(run())
        self.assertIs(model.state.work, work)
        self.assertTrue(model.state.nodes)


class _FakeVideo:
    def __init__(self):
        self.calls = []

    async def jump_to(self, index):
        self.calls.append(("jump", index))

    async def play(self):
        self.calls.append(("play",))

    async def pause(self):
        self.calls.append(("pause",))

    async def seek(self, position):
        self.calls.append(("seek", position))

    async def get_duration(self):
        return 20_000


class AudioSessionTests(unittest.TestCase):
    def _session(self, resume=0):
        from types import SimpleNamespace

        from app.core.asmr.playback import Track
        from app.ui.stores.audio import AudioSession

        async def resume_position(_key):
            await asyncio.sleep(0)
            return resume

        tasks = []
        page = SimpleNamespace(run_task=lambda fn, *a: tasks.append((fn, a)))
        shell = SimpleNamespace(page=page, progress=SimpleNamespace(resume_position=resume_position,
                                                                    remember=lambda *a: None))
        session = AudioSession(shell, None)
        session.state.tracks = (Track("asmr-1-1", "01.mp3"), Track("asmr-1-2", "02.mp3"))
        session.ref.current = video = _FakeVideo()
        return session, video

    def test_a_pause_while_loading_keeps_the_queue_from_starting(self):
        session, video = self._session()

        async def run():
            await session.pause()  # a video opened while the queue was still being prepared
            await session.loaded()

        asyncio.run(run())
        self.assertNotIn(("play",), video.calls)

    def test_a_bookmarked_moment_outlives_the_tracks_second_report_and_its_resume_point(self):
        for moment in (44_000, 2_000, 0):  # (the first seconds count too)
            session, video = self._session(resume=60_000)
            session._moment = ("asmr-1-2", moment)

            async def run():
                session._starting, session.state.start_index = True, 1
                await session._prepare_track(1)
                await session.track_changed(1)  # the player's report after its first jump
                await session.duration_known()
                await session.track_changed(1)

            async def length():
                return 100_000

            video.get_duration = length
            asyncio.run(run())
            self.assertEqual([call for call in video.calls if call[0] == "seek"], [("seek", max(1, moment))])
            self.assertIsNone(session._moment)

    def test_a_seek_still_under_way_leaves_the_next_bookmark_alone(self):
        session, video = self._session()

        async def run():
            session._duration_for, session._pending_seek = 0, (0, 60_000)
            reached = asyncio.Event()

            async def seek(_position):
                await reached.wait()

            video.seek = seek
            seeking = asyncio.ensure_future(session._apply_pending_seek())
            await asyncio.sleep(0)
            asked = session.requests
            with patch.object(session, "_quiet_others", AsyncMock()):
                await session.play_from(SimpleNamespace(key="asmr-1", work_id=1), (), "asmr-1-2", 9_000)
            self.assertEqual(session.requests, asked + 1)  # a work still loading does not take over
            reached.set()
            await seeking

        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch

        session.state.work_key = "asmr-1"
        asyncio.run(run())
        self.assertEqual(session._moment, ("asmr-1-2", 9_000))

    def test_a_bookmark_plays_the_very_file_it_marks(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch

        from app.core.asmr.models import AUDIO, Node
        from app.core.asmr.playback import queue

        session, _video = self._session()
        nodes = tuple(Node(AUDIO, f"01.{ext}", (ext.upper(),), file_id, stream_url=f"https://x/{file_id}")
                      for file_id, ext in (("1", "mp3"), ("2", "wav")))
        work = SimpleNamespace(key="asmr-1", work_id=1)
        (preferred,), _index = queue(1, nodes)
        other = next(node for node in nodes if not preferred.key.endswith(f"-{node.file_id}"))
        with patch.object(session, "play", AsyncMock()) as play, patch("app.ui.services.notify.notice") as notice:
            asyncio.run(session.play_from(work, nodes, preferred.key, 9_000))
            asyncio.run(session.play_from(work, nodes, f"asmr-1-{other.file_id}", 9_000))
            self.assertEqual([call.args[2] for call in play.call_args_list], [None, other])
            self.assertEqual(play.call_args.kwargs["moment"], 9_000)
            asyncio.run(session.play_from(work, nodes, "asmr-1-9", 9_000))
        self.assertEqual((play.call_count, notice.call_count), (2, 1))

    def test_the_resume_point_applies_when_the_duration_came_first(self):
        session, video = self._session(resume=60_000)

        async def run():
            session.state.index = 0
            preparing = asyncio.ensure_future(session._prepare_track(0))
            await asyncio.sleep(0)
            await session.duration_known()  # the player reports the duration during the lookup
            await preparing

        asyncio.run(run())
        self.assertIn(("seek", 60_000), video.calls)

    def test_a_track_is_named_without_its_files_extension(self):
        from app.core.asmr.playback import Track

        names = [Track("k", title).name for title in ("01 Welcome.mp3", "02.雨音.FLAC", "vol. 3", "Ver.2.0 no music", ".mp3", "")]
        self.assertEqual(names, ["01 Welcome", "02.雨音", "vol. 3", "Ver.2.0 no music", ".mp3", ""])

    def test_lines_change_on_time_at_another_speed(self):
        import time
        from unittest.mock import patch

        from app.core.asmr.lyrics import Line

        sleep = asyncio.sleep

        async def changes(rate: float, early: float = 0) -> list[tuple[int, int]]:
            session, _video = self._session()
            session.state.lyrics = (Line(100, 0, "one"), Line(300, 0, "two"))
            session.set_rate(rate)
            session._sampled = (0, time.monotonic())
            began, seen = time.monotonic(), []
            with patch.object(session, "_show_line", lambda at: seen.append((at, round((time.monotonic() - began) * 1000)))), \
                    patch.object(asyncio, "sleep", lambda seconds: sleep(max(0, seconds - early))):
                await session._until_poll(session._session)
            return seen

        for rate, wanted in ((1, (100, 300)), (2, (50, 150)), (0.5, (200, None))):  # (the poll comes after 500 ms)
            seen = asyncio.run(changes(rate))
            self.assertEqual([at for at, _when in seen], [100, 300][:sum(when is not None for when in wanted)])
            for (_at, when), due in zip(seen, wanted):
                self.assertTrue(due - 20 <= when <= due + 100, (rate, seen))  # (Windows' clock: steps of 15.6 ms)
        # A timer may go off that much too early there: each line is still shown once.
        self.assertEqual([at for at, _when in asyncio.run(changes(1, early=0.012))], [100, 300])

    def test_end_of_track_stops_when_the_queue_moves_on(self):
        from unittest.mock import patch

        session, video = self._session()
        with patch("app.ui.stores.audio.sleep_at_end", return_value=True):
            asyncio.run(session.track_changed(1))
        self.assertIn(("pause",), video.calls)


if __name__ == "__main__":
    unittest.main()
