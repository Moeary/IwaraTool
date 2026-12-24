"""Talking to a service with OpenAI's API: what is sent, what is made of its answers, and what is said when it fails.

Nothing leaves this machine: the service is a small server of the test's own.
"""
from __future__ import annotations

import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest.mock import patch

from app.core import openai_api
from app.core.cancellation import CancelToken, cancel_scope
from app.core.openai_api import AGAIN, OPENAI, REFUSED, Service, ServiceError, address_of, server_of
from app.i18n import pinned_language

SECRET = "made-up-key"
TOOL = {"name": "keep", "description": "Takes it.", "parameters": {"type": "object"}}


def call(arguments, name: str = "keep") -> dict:
    return {"type": "function_call", "name": name, "call_id": "1", "status": "completed",
            "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments)}


def said(text: str, kind: str = "output_text") -> dict:
    return {"type": "message", "role": "assistant", "content": [
        {"type": kind, "refusal" if kind == "refusal" else "text": text}]}


class AddressTests(unittest.TestCase):
    def test_an_address_is_taken_as_people_write_it(self):
        for text, address in (
                ("https://api.openai.com/v1", "https://api.openai.com/v1"),
                (" https://api.openai.com/ ", "https://api.openai.com/v1"),
                ("https://ai.example/api/v3/responses", "https://ai.example/api/v3"),
                ("https://ai.example/v1/chat/completions", "https://ai.example/v1"),
                ("http://192.168.1.10:11434", "http://192.168.1.10:11434/v1"),
                ("http://[fd00::1]:8000/v1/", "http://[fd00::1]:8000/v1"),
                ("https://API.openai.com:443/v1", OPENAI), ("http://home:80", "http://home/v1"),
                ("api.openai.com", ""), ("", ""), ("ftp://ai.example", ""), ("https://", ""), ("https://a b.example", ""),
                ("https://me:secret@ai.example/v1", ""), ("https://ai.example:port/v1", "")):
            self.assertEqual(address_of(text), address, text)
        self.assertEqual((server_of("http://home:1234/api/v3"), server_of("home")), ("http://home:1234", ""))

    def test_a_service_is_named_by_its_host_and_never_shows_its_key(self):
        service = Service("http://home:1234/v1", SECRET)
        self.assertEqual(service.name, "home:1234")
        self.assertNotIn(SECRET, repr(service))


class ServiceTests(unittest.TestCase):
    def setUp(self):
        test = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self):
                size = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(size)) if size else None
                headers = {name.lower(): value for name, value in self.headers.items()}
                test.requests.append(SimpleNamespace(path=self.path, headers=headers, body=body))
                status, content = test.answers.pop(0)
                data = content if isinstance(content, bytes) else json.dumps(content).encode()
                self.send_response(status)
                if status == 302:
                    self.send_header("location", "/elsewhere")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _answer

            def log_message(self, *_args):
                pass

        self.requests: list = []
        self.answers: list = []
        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(openai_api._plain.clear)
        self.enterContext(pinned_language("en"))
        self.service = Service(f"http://127.0.0.1:{server.server_port}/v1", SECRET)

    def ask(self, *answers) -> tuple[list[dict], str]:
        self.answers = list(answers)
        return openai_api.ask(self.service, "small", "Do it.", "text", TOOL)

    def refused(self, *answers) -> ServiceError:
        with self.assertRaises(ServiceError) as raised:
            self.ask(*answers)
        self.assertNotIn(SECRET, str(raised.exception))
        return raised.exception

    def test_the_answer_comes_through_the_tool_and_little_is_sent(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "another", "OPENAI_BASE_URL": "http://127.0.0.1:9",
                                     "HTTP_PROXY": "http://127.0.0.1:9"}):
            answer = self.ask((200, {"status": "completed", "error": None, "output": [
                {"type": "reasoning", "summary": []}, call({"a": 1}), call({"b": 2})]}))
        self.assertEqual(answer, ([{"a": 1}, {"b": 2}], ""))
        sent = self.requests[0]
        self.assertEqual((sent.path, sent.headers["authorization"], sent.headers["user-agent"]),
                         ("/v1/responses", f"Bearer {SECRET}", "Mozilla/5.0"))
        self.assertEqual(sent.body, {
            "model": "small", "instructions": "Do it.", "store": False, "tool_choice": "required",
            "tools": [{"type": "function", "strict": True, **TOOL}],
            "input": [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "text"}]}]})

    def test_a_service_that_does_not_know_the_optional_fields_is_asked_plainly(self):
        fine = {"output": [call({"a": 1})]}
        self.assertEqual(self.ask((400, {"error": {"message": "Unknown parameter: 'strict'"}}), (200, fine))[0], [{"a": 1}])
        plain = self.requests[1].body
        self.assertEqual(set(plain), {"model", "instructions", "input", "tools"})
        self.assertNotIn("strict", plain["tools"][0])
        self.ask((200, fine))  # from then on at once
        self.assertEqual(self.requests[2].body, plain)
        self.service = Service(self.service.address.replace("/v1", "/v2"), SECRET)
        error = self.refused((400, {"error": {"message": "No such thing"}}), (400, {"error": {"message": "Still not"}}))
        self.assertIn("No such thing", str(error))

    def test_openai_is_always_told_to_keep_nothing(self):
        sent = []

        def answer(_service, _method, _path, _timeout, body):
            sent.append(body)
            return SimpleNamespace(status_code=400 if len(sent) == 1 else 200, ok=len(sent) > 1, url=OPENAI,
                                   json=lambda: {"output": [call({"a": 1})]})

        for address in (OPENAI, "https://eu.api.openai.com/v1"):
            sent.clear()
            with patch.object(openai_api, "_send", answer):
                openai_api.ask(Service(address, SECRET), "old", "Do it.", "text", TOOL)
            self.assertEqual([(body.get("tool_choice"), body["store"]) for body in sent], [("required", False), (None, False)])

    def test_after_a_stop_nothing_more_is_sent(self):
        token = CancelToken()
        self.answers = [(400, {"error": {"message": "Unknown parameter"}}), (200, {"output": []})]
        real = openai_api._send

        def stopped_meanwhile(*args, **more):
            try:
                return real(*args, **more)
            finally:
                token.cancel()

        with cancel_scope(token), patch.object(openai_api, "_send", stopped_meanwhile), self.assertRaises(ServiceError):
            openai_api.ask(self.service, "small", "Do it.", "text", TOOL)
        self.assertEqual(len(self.requests), 1)

    def test_what_is_no_call_counts_for_nothing(self):
        cut_off = {"status": "incomplete", "output": [call('{"a": [1, 2'), call('"text"'), said("I  cannot\ndo that."),
                                                      said("Sorry.", "refusal"), "odd"]}
        self.assertEqual(self.ask((200, cut_off)), ([], "I cannot do that. Sorry."))
        self.assertEqual(self.ask((200, {"output": [{"type": "function_call", "arguments": {"a": 1}}]}))[0], [{"a": 1}])
        self.assertEqual(self.ask((200, {"output": None, "status": "completed"})), ([], ""))

    def test_what_went_wrong_is_said_without_the_key(self):
        def error(message: str, code: str = "") -> dict:
            return {"error": {"message": message, "code": code}}

        for status, body, kind, words in (
                (401, error(f"bad {SECRET} sk-proj-****abcd"), "", "does not accept this API key. It says: bad … sk-…"),
                (403, error("not here"), REFUSED, "not here"),
                (401, error("You have insufficient permissions. Missing scopes: x"), REFUSED, "refused access"),
                (404, error("The model `x` does not exist", "model_not_found"), "", "does not have this model"),
                (404, b"", "", "usually ends in /v1"),
                (429, error("no credit", "insufficient_quota"), "", "no credit left"),
                (429, {"message": "slow down"}, AGAIN, "slow down"),
                (503, b"<html>", AGAIN, "busy"),
                (302, b"", "", "redirected"),
                (200, b"<html>", "", "does not answer the way"),
                (200, {"status": "failed", **error("it broke")}, "", "it broke")):
            raised = self.refused((status, body))
            self.assertEqual(raised.kind, kind, status)
            self.assertIn(words, str(raised))
        self.assertEqual(len(self.requests), 11)  # nothing was sent twice, nor to the redirect's address
        self.service = Service(self.service.address)
        self.assertIn("asks for an API key", str(self.refused((401, b""))))
        self.assertNotIn("authorization", self.requests[-1].headers)

    def test_the_models_that_write_are_listed(self):
        names = ["small", "Large", "small-2026-01-02", "only-2026-01-02", "gpt-x-tts", "whisper-1", "text-embedding-3", "live-1",
                 "olive-7b", "omni-moderation-latest", "gpt-realtime"]
        rows = [{"id": name} for name in names] + [
            {"id": "painter", "architecture": {"output_modalities": ["image"]}},
            {"id": "no-tools", "supported_parameters": ["temperature"]},
            {"id": "maker/one:free", "supported_parameters": ["tools"], "architecture": {"output_modalities": ["text"]}},
            {"id": ""}, "odd"]
        for body in ({"data": rows}, {"models": rows}, rows):
            self.answers = [(200, body)]
            self.assertEqual(openai_api.models(self.service),
                             ["Large", "maker/one:free", "olive-7b", "only-2026-01-02", "small"])
        self.assertEqual((self.requests[0].path, self.requests[0].body), ("/v1/models", None))
        self.answers = [(200, {"data": [{"id": "tts-1"}]})]  # the names say nothing good: all of them, then
        self.assertEqual(openai_api.models(self.service), ["tts-1"])

    def test_a_service_without_a_list_is_told_from_one_that_says_no(self):
        for answer in ((404, b""), (405, b""), (200, {"object": "list"})):
            self.answers = [answer]
            self.assertEqual(openai_api.models(self.service), [])
        self.answers = [(401, b"")]
        with self.assertRaises(ServiceError) as raised:
            openai_api.models(self.service)
        self.assertEqual((raised.exception.kind, "API key" in str(raised.exception)), ("", True))

    def test_no_connection_may_pass_by_itself(self):
        with self.assertRaises(ServiceError) as raised:
            openai_api.models(Service("http://127.0.0.1:9/v1", SECRET))
        self.assertEqual(raised.exception.kind, AGAIN)
        self.assertIn("127.0.0.1:9", str(raised.exception))
        with patch.object(openai_api, "proxies_for", return_value={"http": "socks5://127.0.0.1:9"}):
            with self.assertRaises(ServiceError) as raised:
                openai_api.models(self.service)
        self.assertIn("proxy", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
