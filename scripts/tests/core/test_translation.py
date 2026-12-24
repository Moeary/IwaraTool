"""Subtitle lines translated by Claude: what is sent, what is made of the answer, and what is kept.

Nothing leaves this machine: the API is a small server of the test's own, or a stand-in object.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.core.asmr.lyrics import Line, shifted
from app.core.cancellation import CancelToken
from app.core.play_history import PlayHistory
from app.core.translation import LANGUAGES, MODELS, TranslationError, claude, language, lines, model, run
from app.core.translation.store import SubtitleTranslations, key_of

OPUS, SONNET, HAIKU = MODELS
CHINESE = language("zh-Hans")
KEY = "made-up-key"


class LineTests(unittest.TestCase):
    def test_only_lines_with_words_are_sent_from_the_place_playing_on(self):
        texts = ["おはよう", "……", "♪", "a" * 3000, *(f"line {n}" for n in range(200))]
        found = lines.wanted(texts, done=[5])
        self.assertEqual(found[:4], [0, 4, 6, 7])
        batches = lines.batches(texts, found, 100)
        self.assertEqual((batches[0][0], len(batches[0])), (100, lines.FIRST))  # soon there is something to read
        self.assertEqual((batches[1][0], len(batches[1])), (124, 80))
        self.assertEqual(batches[2][0], 0)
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

    def test_an_answer_counts_line_by_line(self):
        answer = lines.Answer([0, 1, 2, 3])
        for piece in ("Here you are:\n1|早", "上好\n 2 ｜ 晚 安\n9|not asked for\n2|again\n3|", "\n4|cut o"):
            answer.feed(piece)
        self.assertEqual(answer.found, {0: "早上好", 1: "晚 安"})
        answer.end()
        self.assertEqual(answer.found[3], "cut o")

    def test_the_lines_are_shown_translated_or_with_the_translation_under_them(self):
        original = (Line(1000, 2000, "one"), Line(3000, 0, "two"))
        texts = {0: "一"}
        self.assertEqual(lines.composed(original, texts, lines.TRANSLATED), (Line(1000, 2000, "一"), original[1]))
        both = lines.composed(original, texts, lines.BOTH)
        self.assertEqual(both, (Line(1000, 2000, "one", "一"), original[1]))
        self.assertEqual(shifted(both, 500)[0], Line(1500, 2500, "one", "一"))
        self.assertEqual(lines.composed(original, texts, lines.ORIGINAL), original)

    def test_the_estimate_and_the_hint(self):
        texts = ["おやすみなさい、また明日ね。"] * 1000
        costs = [lines.estimate(texts, range(1000), item) for item in MODELS]
        self.assertTrue(0.3 < costs[0] < 1.0, costs)
        self.assertAlmostEqual(costs[0], costs[1] * 2)
        self.assertLess(costs[2], 0.05)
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
        self.assertEqual((model("").id, model("claude-haiku-5-5").fallback), ("claude-opus-5-6", False))


class StoreTests(unittest.TestCase):
    def test_translations_are_kept_by_the_words_and_the_language(self):
        with tempfile.TemporaryDirectory() as folder:
            history = PlayHistory(os.path.join(folder, "history.db"))
            store = SubtitleTranslations(history)
            key = key_of(["one", "two", "three"])
            self.assertEqual(store.get(key, "ja"), ({}, ""))
            store.save(key, "ja", {}, OPUS.id)
            store.save(key, "ja", {2: "三"}, OPUS.id)
            store.save(key, "ja", {0: "一", 2: "三"}, HAIKU.id)
            store.save(key, "en", {0: "1"}, HAIKU.id)
            history.clear()  # the play history's own rows
            self.assertEqual(SubtitleTranslations(history).get(key, "ja"), ({0: "一", 2: "三"}, HAIKU.id))
            self.assertEqual(store.count(), 2)
            store.delete(key, "ja")
            self.assertEqual((store.get(key, "ja")[0], store.count()), ({}, 1))
            store.clear()
            self.assertEqual(store.count(), 0)


class RunTests(unittest.TestCase):
    """The loop, with the requests stood in for."""

    def setUp(self):
        self.asked: list[list[int]] = []
        self.told: list[dict[int, str]] = []
        self.token = CancelToken()
        self.enterContext(patch.object(run, "AGAIN_AFTER", 0))
        self.enterContext(patch.object(claude, "translate", self.translate))
        self.replies: list = []  # by request: a reason, an error, or the lines to leave out

    def translate(self, _client, _model, _language, texts, batch, _done, answer, usage, _token):
        self.asked.append(list(batch))
        usage.tokens_out += len(batch)
        reply = self.replies.pop(0) if self.replies else []
        if reply == claude.REFUSED or reply == "words":
            return claude.REFUSED if reply == claude.REFUSED else "end_turn"
        for index in batch if reply != claude.STOPPED else batch[:3]:
            if not isinstance(reply, list) or index not in reply:
                answer.found[index] = texts[index].upper()
        if isinstance(reply, Exception):
            for index in batch[2:]:
                answer.found.pop(index)
            raise reply
        return reply if isinstance(reply, str) else "end_turn"

    def go(self, count: int = 100, done=(), start: int = 0):
        texts = [f"line {n}" for n in range(count)]
        return run.translate_all(None, OPUS, CHINESE, texts, {n: "x" for n in done}, start, self.token,
                                 lambda found, usage: self.told.append(found))

    def test_everything_is_translated_and_handed_over_request_by_request(self):
        outcome = self.go(done=range(90, 100), start=50)
        self.assertEqual([len(batch) for batch in self.asked], [24, 16, 50])
        self.assertEqual([len(found) for found in self.told], [24, 16, 50])
        self.assertEqual((outcome.missing, outcome.declined, outcome.gave_up), (0, 0, False))
        self.assertEqual(outcome.usage.tokens_out, 90)

    def test_lines_left_out_are_asked_for_once_more(self):
        self.replies = [[3, 4], [4]]
        outcome = self.go(24)
        self.assertEqual(self.asked[1:], [[3, 4]])
        self.assertEqual((outcome.missing, outcome.declined), (1, 0))

    def test_what_is_declined_is_not_asked_again_and_two_in_a_row_end_the_run(self):
        self.replies = [claude.REFUSED, [], "words", claude.REFUSED]
        outcome = self.go(400)
        self.assertEqual([batch[0] for batch in self.asked], [0, 24, 104, 184])
        self.assertEqual((outcome.declined, outcome.missing, outcome.gave_up), (24 + 160, 400 - 80, True))

    def test_a_dropped_connection_is_tried_once_more_with_what_is_left(self):
        broken = TranslationError("gone", claude.CONNECTION)
        self.replies = [broken]
        self.assertEqual(self.go(24).missing, 0)
        self.assertEqual(self.asked[1], list(range(2, 24)))
        self.asked.clear()
        self.told.clear()
        self.replies = [broken, broken]
        with self.assertRaises(TranslationError):
            self.go(24)
        self.assertEqual([len(found) for found in self.told], [2, 2])  # they are paid for: kept

    def test_other_errors_end_the_run_at_once_and_so_does_a_stop(self):
        self.replies = [TranslationError("no", claude.KEY)]
        with self.assertRaises(TranslationError):
            self.go()
        self.assertEqual(len(self.asked), 1)
        self.replies = [claude.STOPPED]
        outcome = self.go()
        self.assertEqual((outcome.gave_up, len(self.told[-1]), len(self.asked)), (False, 3, 2))


def _events(model_id: str, pieces: list[str], *, reason: str = "end_turn", iterations=None, fallback: str = "") -> bytes:
    """A streamed answer as the API writes it."""
    usage = {"input_tokens": 100, "output_tokens": 1}
    events = [{"type": "message_start", "message": {
        "id": "msg_1", "type": "message", "role": "assistant", "model": model_id, "content": [], "stop_reason": None,
        "stop_sequence": None, "usage": usage}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "abc"}},
        {"type": "content_block_stop", "index": 0}]
    index = 1
    for number, piece in enumerate(pieces):
        if number and fallback:  # another model goes on with the text
            events += [{"type": "content_block_start", "index": index, "content_block": {
                "type": "fallback", "from": {"model": model_id}, "to": {"model": fallback},
                "trigger": {"type": "refusal", "category": "bio"}}}, {"type": "content_block_stop", "index": index}]
            index += 1
        events += [{"type": "content_block_start", "index": index, "content_block": {"type": "text", "text": ""}},
                   {"type": "content_block_delta", "index": index, "delta": {"type": "text_delta", "text": piece}},
                   {"type": "content_block_stop", "index": index}]
        index += 1
    events += [{"type": "message_delta", "delta": {"stop_reason": reason, "stop_sequence": None},
                "usage": {"output_tokens": 50, "input_tokens": 100, **({"iterations": iterations} if iterations else {})}},
               {"type": "message_stop"}]
    return "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events).encode()


class RequestTests(unittest.TestCase):
    """The real SDK against a server on this machine."""

    def setUp(self):
        test = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self):
                size = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(size)) if size else None
                test.requests.append(SimpleNamespace(path=self.path, headers=dict(self.headers), body=body))
                status, content = test.answers.pop(0)
                self.send_response(status)
                self.send_header("content-type", "text/event-stream" if status == 200 and body else "application/json")
                self.send_header("content-length", str(len(content)))
                self.send_header("x-should-retry", "false")
                self.end_headers()
                self.wfile.write(content)

            do_GET = do_POST = _answer

            def log_message(self, *_args):
                pass

        self.requests: list = []
        self.answers: list[tuple[int, bytes]] = []
        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.enterContext(patch.object(claude, "API", f"http://127.0.0.1:{server.server_port}"))
        self.enterContext(patch.object(claude, "page_proxies", return_value={}))
        self.usage = claude.Usage()
        self.token = CancelToken()

    def translate(self, chosen=OPUS, texts=("おはよう", "おやすみ")):
        answer = lines.Answer(range(len(texts)))
        with claude.connected(KEY) as client:
            reason = claude.translate(client, chosen, CHINESE, texts, range(len(texts)), {}, answer, self.usage, self.token)
        return reason, answer.found

    def test_only_the_lines_and_the_language_are_sent(self):
        self.answers = [(200, _events(OPUS.id, ["1|早上好\n2|晚", "安"]))]
        with patch.dict(os.environ, {"ANTHROPIC_BASE_URL": "http://127.0.0.1:9", "ANTHROPIC_API_KEY": "another",
                                     "ANTHROPIC_AUTH_TOKEN": "another", "HTTPS_PROXY": "http://127.0.0.1:9",
                                     "HTTP_PROXY": "http://127.0.0.1:9"}):
            self.assertEqual(self.translate(), ("end_turn", {0: "早上好", 1: "晚安"}))
        sent = self.requests[0]
        headers = {name.lower(): value for name, value in sent.headers.items()}
        self.assertEqual((sent.path, headers["authorization"]), ("/v1/messages", f"Bearer {KEY}"))
        self.assertNotIn("another", str(headers))
        self.assertEqual(headers["anthropic-beta"], claude.FALLBACK_BETA)
        self.assertEqual(set(sent.body), {"model", "max_tokens", "system", "messages", "output_config", "fallbacks", "stream"})
        self.assertEqual((sent.body["model"], sent.body["fallbacks"], sent.body["output_config"]),
                         (OPUS.id, "default", {"effort": "low"}))
        self.assertEqual(sent.body["messages"], [{"role": "user", "content": "<lines>\n1|おはよう\n2|おやすみ\n</lines>"}])
        self.assertIn("Simplified Chinese", sent.body["system"])
        self.assertAlmostEqual(self.usage.dollars, (100 * 4 + 50 * 20) / 1_000_000)

    def test_a_model_without_fallback_is_asked_plainly(self):
        self.answers = [(200, _events(HAIKU.id, ["1|早上好\n2|cut"], reason="max_tokens"))]
        self.assertEqual(self.translate(HAIKU), ("max_tokens", {0: "早上好"}))
        self.assertNotIn("fallbacks", self.requests[0].body)
        self.assertNotIn("anthropic-beta", {name.lower() for name in self.requests[0].headers})

    def test_another_model_goes_on_with_the_text_at_its_own_price(self):
        attempts = [{"type": kind, "model": name, "input_tokens": 100, "output_tokens": out,
                     "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
                    for kind, name, out in (("message", OPUS.id, 10), ("fallback_message", "claude-opus-4-8", 40))]
        self.answers = [(200, _events(OPUS.id, ["1|早上", "好\n2|晚安"], fallback="claude-opus-4-8", iterations=attempts))]
        self.assertEqual(self.translate(), ("end_turn", {0: "早上好", 1: "晚安"}))
        self.assertAlmostEqual(self.usage.dollars, (100 * 4 + 10 * 20 + 100 * 5 + 40 * 25) / 1_000_000)
        self.assertEqual((self.usage.tokens_in, self.usage.tokens_out), (200, 50))

    def test_a_declined_answer_is_dropped(self):
        self.answers = [(200, _events(OPUS.id, ["1|早上好\n2|"], reason="refusal"))]
        self.assertEqual(self.translate(), (claude.REFUSED, {}))

    def test_a_stop_keeps_the_lines_that_came(self):
        self.answers = [(200, _events(OPUS.id, ["1|早上好\n2|晚安"]))]
        feed = lines.Answer.feed

        def stop(answer, text):
            feed(answer, text)
            self.token.cancel()

        with patch.object(lines.Answer, "feed", stop):
            self.assertEqual(self.translate(), (claude.STOPPED, {0: "早上好"}))
        self.assertGreater(self.usage.tokens_out, 0)

    def test_what_went_wrong_is_said_without_the_key(self):
        def error(status: int, message: str) -> tuple[int, bytes]:
            return status, json.dumps({"type": "error", "error": {"type": "x", "message": message}}).encode()

        for status, kind, words in ((401, claude.KEY, f"bad {KEY}"), (403, "", "Request not allowed"), (404, "", "model"),
                                    (400, "", "credit balance is too low"), (429, "", "slow down"), (529, "", "Overloaded")):
            self.answers = [error(status, words)]
            with self.assertRaises(TranslationError) as raised:
                self.translate()
            said = str(raised.exception)
            self.assertEqual(raised.exception.kind, kind)
            self.assertNotIn(KEY, said)
            self.assertIn(words.replace(KEY, "…"), said)
        broken = _events(OPUS.id, ["1|早上好\n"]).split(b"event: message_delta")[0]
        self.answers = [(200, broken + b'event: error\ndata: {"type":"error","error":{"type":"overloaded_error","message":'
                                       b'"Overloaded"}}\n\n')]
        with self.assertRaises(TranslationError):
            self.translate()

    def test_the_key_is_checked_without_sending_a_text(self):
        self.answers = [(200, b'{"data":[],"has_more":false,"first_id":null,"last_id":null}')]
        claude.check_key(KEY)
        self.assertEqual((self.requests[0].path, self.requests[0].body), ("/v1/models?limit=1", None))

    def test_no_connection_is_told_apart(self):
        with patch.object(claude, "API", "http://127.0.0.1:9"), patch("time.sleep"):
            with self.assertRaises(TranslationError) as raised:
                claude.check_key(KEY)
        self.assertEqual(raised.exception.kind, claude.CONNECTION)

    def test_a_proxy_it_cannot_use_is_no_crash(self):
        with patch.object(claude, "page_proxies", return_value={"https": "socks5://127.0.0.1:9"}):
            with self.assertRaises(TranslationError):
                claude.check_key(KEY)


if __name__ == "__main__":
    unittest.main()
