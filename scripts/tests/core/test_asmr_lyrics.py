"""Subtitle parsing for the audio player, and the player reference the sleep timer keeps."""
from __future__ import annotations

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

    def test_decode_falls_back_to_shift_jis(self):
        self.assertEqual(lyrics.decode("こんにちは".encode("shift_jis")), "こんにちは")
        self.assertEqual(lyrics.decode("﻿abc".encode("utf-8")), "abc")


class PlayerRefTests(unittest.TestCase):
    def test_player_ref_can_join_the_sleep_timer_set(self):
        from app.ui.stores.audio import PlayerRef

        ref = PlayerRef()
        self.assertIn(ref, {ref})  # an unhashable ref crashed the app when playback started


if __name__ == "__main__":
    unittest.main()


class WorkModelTests(unittest.TestCase):
    def test_a_cancelled_page_effect_does_not_cancel_loading(self):
        import asyncio
        import json
        import threading
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch

        from app.core.asmr import client, models
        from app.ui.stores.asmr_work import AsmrWorks

        fixtures = Path(__file__).with_name("asmr_fixtures")
        work = models.parse_work(json.loads((fixtures / "work.json").read_text(encoding="utf-8")))
        nodes = models.parse_tree(json.loads((fixtures / "tracks.json").read_text(encoding="utf-8")))
        gate = threading.Event()

        def slow_work(_work_id):
            gate.wait(5)
            return work

        async def run():
            store = AsmrWorks(SimpleNamespace(downloads=None), None)
            model = store.model(work.work_id)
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
