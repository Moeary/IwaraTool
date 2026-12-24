"""Subtitle lines translated by an AI service: what is asked, what is made of the answer, and what is kept.

Nothing leaves this machine: the service is a stand-in (``test_openai_api.py`` has the requests).
"""
from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from app.core import openai_api
from app.core.asmr.lyrics import Line, shifted
from app.core.cancellation import CancelToken
from app.core.openai_api import AGAIN, Service, ServiceError
from app.core.play_history import PlayHistory
from app.core.translation import LANGUAGES, language, lines, run
from app.core.translation.store import SubtitleTranslations, key_of

CHINESE = language("zh-Hans")
SERVICE = Service("https://ai.example/v1", "made-up-key")


class LineTests(unittest.TestCase):
    def test_only_lines_with_words_are_sent_from_the_place_playing_on(self):
        texts = ["おはよう", "……", "♪", "a" * 3000, *(f"line {n}" for n in range(200))]
        found = lines.wanted(texts, done=[5])
        self.assertEqual(found[:4], [0, 4, 6, 7])
        batches = lines.batches(texts, found, 100)
        self.assertEqual((batches[0][0], len(batches[0])), (100, lines.FIRST))  # soon there is something to read
        self.assertEqual((batches[1][0], len(batches[1])), (100 + lines.FIRST, lines.BATCH))
        self.assertEqual(next(batch[0] for batch in batches if batch[0] < 100), 0)
        self.assertEqual(sorted(index for batch in batches for index in batch), found)
        self.assertEqual(lines.batches(texts, found, 999)[0], found[:lines.FIRST])
        self.assertEqual(len(lines.batches(["あ" * 1500] * 5, range(5), 0)), 3)  # long ones fill a request sooner

    def test_the_question_has_the_lines_around_it_and_their_translations(self):
        texts = [f"text {n}" for n in range(20)]
        asked = lines.question(texts, [10, 11], {9: "translated 9"})
        self.assertIn("10|text 9 => translated 9\n</before>", asked)
        self.assertIn("<lines>\n11|text 10\n12|text 11\n</lines>", asked)
        self.assertIn("<after>\n13|text 12\n14|text 13\n</after>", asked)
        self.assertNotIn("text 1\n", asked)
        self.assertTrue(lines.question(texts, [0], {}).startswith("<lines>\n1|text 0"))

    def test_what_the_tool_got_counts_line_by_line(self):
        calls = [{"lines": [{"number": 1, "text": " 早\n上好 "}, {"number": "2", "text": "晚安"}, {"number": 9, "text": "not asked for"},
                            {"number": 1, "text": "again"}, {"number": 3, "text": ""}, {"number": "x", "text": "?"}, {"text": "?"}, "odd",
                            {"number": 3.2, "text": "?"}, {"number": True, "text": "?"}, {"number": 3, "text": ["?"]}, {"number": "²", "text": "?"}]},
                 {"lines": [{"number": 4, "text": "later"}]}, {"lines": "1|text"}, {}]
        self.assertEqual(lines.translated(calls, [0, 1, 2, 3]), {0: "早 上好", 1: "晚安", 3: "later"})
        odd = [{"number": number, "text": "x"} for number in ("9" * 5000, "\x1f\x1f", "²", "", " 2 ")]
        self.assertEqual(lines.translated([{"lines": odd}], [0, 1, 2, 3]), {1: "x"})

    def test_the_instructions_name_the_tool_and_the_language(self):
        for item in LANGUAGES:
            text = lines.instructions(item)
            self.assertIn(f"into {item.english}.", text)
            self.assertIn(lines.TOOL["name"], text)

    def test_the_lines_are_shown_translated_or_with_the_translation_under_them(self):
        original = (Line(1000, 2000, "one"), Line(3000, 0, "two"))
        texts = {0: "一"}
        self.assertEqual(lines.composed(original, texts, lines.TRANSLATED), (Line(1000, 2000, "一"), original[1]))
        both = lines.composed(original, texts, lines.BOTH)
        self.assertEqual(both, (Line(1000, 2000, "one", "一"), original[1]))
        self.assertEqual(shifted(both, 500)[0], Line(1500, 2500, "one", "一"))
        self.assertEqual(lines.composed(original, texts, lines.ORIGINAL), original)

    def test_the_hint_that_it_is_in_this_language_already(self):
        texts = ["おやすみなさい、また明日ね。"] * 1000
        by_key = {item.key: item for item in LANGUAGES}
        self.assertTrue(lines.already_in(texts, by_key["ja"]))
        self.assertFalse(lines.already_in(texts, by_key["zh-Hans"]))
        self.assertTrue(lines.already_in(["今天也辛苦了，晚安。"] * 9, by_key["zh-Hans"]))
        self.assertTrue(lines.already_in(["Good night, sleep tight."] * 9, by_key["en"]))
        self.assertFalse(lines.already_in(["ね"], by_key["ja"]))

    def test_the_language_follows_the_interface_until_one_is_chosen(self):
        for interface, wanted in (("zh", "zh-Hans"), ("ja", "ja"), ("en", "en")):
            with patch("app.core.translation.current_language", return_value=interface):
                self.assertEqual((language("").key, language("ja").key), (wanted, "ja"))


class StoreTests(unittest.TestCase):
    def test_translations_are_kept_by_the_words_and_the_language(self):
        with tempfile.TemporaryDirectory() as folder:
            history = PlayHistory(os.path.join(folder, "history.db"))
            store = SubtitleTranslations(history)
            key = key_of(["one", "two", "three"])
            self.assertEqual(store.get(key, "ja"), ({}, ""))
            store.save(key, "ja", {}, "large")
            store.save(key, "ja", {2: "三"}, "large")
            store.save(key, "ja", {0: "一", 2: "三"}, "small")
            store.save(key, "en", {0: "1"}, "small")
            history.clear()  # the play history's own rows
            self.assertEqual(SubtitleTranslations(history).get(key, "ja"), ({0: "一", 2: "三"}, "small"))
            self.assertEqual(store.count(), 2)
            store.delete(key, "ja")
            self.assertEqual((store.get(key, "ja")[0], store.count()), ({}, 1))
            store.clear()
            self.assertEqual(store.count(), 0)


class RunTests(unittest.TestCase):
    """The loop, with the service stood in for."""

    def setUp(self):
        self.asked: list[list[int]] = []  # by request: the lines (from 0) and nothing around them
        self.told: list[dict[int, str]] = []
        self.token = CancelToken()
        self.enterContext(patch.object(run, "AGAIN_AFTER", 0))
        self.enterContext(patch.object(openai_api, "ask", self.answer))
        self.replies: list = []  # by request: an error, what the model says instead, or the lines to leave out

    def answer(self, service, model, instructions, text, tool):
        self.assertEqual((service, model, tool), (SERVICE, "small", lines.TOOL))
        rows = [row.split("|", 1) for row in text.partition("<lines>\n")[2].partition("\n</lines>")[0].split("\n")]
        self.asked.append([int(number) - 1 for number, _text in rows])
        reply = self.replies.pop(0) if self.replies else []
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, str):
            return [], reply
        return [{"lines": [{"number": int(number), "text": said.upper()} for number, said in rows
                           if int(number) - 1 not in reply]}], ""

    def go(self, count: int = 100, done=(), start: int = 0) -> run.Outcome:
        texts = [f"line {n}" for n in range(count)]
        return run.translate_all(SERVICE, "small", CHINESE, texts, {n: "x" for n in done}, start, self.token, self.told.append)

    def test_everything_is_translated_and_handed_over_request_by_request(self):
        outcome = self.go(done=range(90, 100), start=50)
        self.assertEqual([len(batch) for batch in self.asked], [20, 20, 40, 10])
        self.assertEqual([len(found) for found in self.told], [20, 20, 40, 10])
        self.assertEqual((self.asked[0][0], self.told[0][50]), (50, "LINE 50"))
        self.assertEqual(outcome, run.Outcome())

    def test_lines_left_out_are_asked_for_once_more(self):
        self.replies = [[3, 4], [4]]
        outcome = self.go(20)
        self.assertEqual(self.asked[1:], [[3, 4]])
        self.assertEqual((outcome.missing, outcome.gave_up), (1, False))

    def test_a_request_without_a_translation_is_passed_over_and_two_in_a_row_end_the_run(self):
        self.replies = ["I would rather not.", [], "No.", "No again."]
        outcome = self.go(400)
        self.assertEqual([batch[0] for batch in self.asked], [0, 20, 60, 100])
        self.assertEqual((outcome.missing, outcome.gave_up, outcome.said), (400 - 40, True, "No again."))

    def test_every_request_counts_also_across_subtitles(self):
        self.replies = [[3], "No.", "No."]  # one line left out, and nothing for it nor for the next ones
        self.assertTrue(self.go(400).gave_up)
        self.assertEqual([len(batch) for batch in self.asked], [20, 1, 40])
        self.asked.clear()
        self.replies = ["No.", "No."]
        outcome = self.go(1)
        self.assertEqual((outcome.gave_up, outcome.missing), (False, 1))
        outcome = run.translate_all(SERVICE, "small", CHINESE, ["another", "one"], {}, 0, self.token, self.told.append, outcome)
        self.assertEqual((outcome.gave_up, outcome.missing, len(self.asked)), (True, 3, 2))

    def test_nothing_is_asked_after_a_stop(self):
        self.token.cancel()
        self.assertEqual((self.go().missing, self.asked), (100, []))

    def test_what_may_pass_is_tried_once_more(self):
        self.replies = [ServiceError("gone", AGAIN)]
        self.assertEqual(self.go(20).missing, 0)
        self.assertEqual(self.asked, [list(range(20))] * 2)
        self.replies = [[], ServiceError("gone", AGAIN), ServiceError("gone", AGAIN)]
        self.told.clear()
        with self.assertRaises(ServiceError):
            self.go()
        self.assertEqual([len(found) for found in self.told], [20])  # what came before it is kept

    def test_other_errors_end_the_run_at_once(self):
        self.replies = [ServiceError("no")]
        with self.assertRaises(ServiceError):
            self.go()
        self.assertEqual(len(self.asked), 1)

    def test_a_stop_does_not_wait_for_a_slow_answer(self):
        begun, gate = threading.Event(), threading.Event()
        self.addCleanup(gate.set)

        def slow(*_args):
            begun.set()
            gate.wait(20)
            return [], ""

        def stop() -> None:
            begun.wait(5)
            self.token.cancel()

        with patch.object(openai_api, "ask", slow):
            threading.Thread(target=stop).start()
            started = time.monotonic()
            outcome = self.go()
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual((outcome.gave_up, outcome.missing, self.told), (False, 100, []))

    def test_a_model_is_tried_with_a_made_up_line(self):
        run.check(SERVICE, "small")
        self.assertEqual(self.asked, [[0]])
        self.replies = ["I have no tools."]
        with self.assertRaises(ServiceError) as raised:
            run.check(SERVICE, "small")
        self.assertIn("I have no tools.", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
