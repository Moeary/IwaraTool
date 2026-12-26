"""Cloudflare's refusals are told as what they are, and are never taken for a word about a video, a login or a list."""
from __future__ import annotations

import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests
from requests.structures import CaseInsensitiveDict

from app.core import cloudflare
from app.core.api.client import IwaraAPI
from app.core.cloudflare import BLOCKED, CHECK, refusal, refusal_kind
from app.core.download.retry_policy import RETRY, classify_failure
from app.core.download.task_metadata import subscription_download_block_from_error
from app.core.hanime1 import HanimeError, client as hanime, network
from app.core.net_errors import failed_connection
from app.i18n import pinned_language

LANGUAGES = ("en", "zh", "ja")
CHECK_PAGE = '<!DOCTYPE html><html lang="en-US"><head><title>Just a moment...</title>'
BLOCK_PAGE = "<!DOCTYPE html>\n<html>\n<head>\n<title>Attention Required! | Cloudflare</title>"


def answer(status: int, body, **headers) -> requests.Response:
    """As a session gives it, read whole."""
    response = requests.Response()
    response.status_code = status
    html = isinstance(body, str)
    response._content, response.raw = (body if html else json.dumps(body)).encode(), io.BytesIO()
    response.headers = CaseInsensitiveDict({"Content-Type": "text/html; charset=UTF-8" if html else "application/json",
                                            **{name.replace("_", "-"): value for name, value in headers.items()}})
    return response


def check() -> requests.Response:
    return answer(403, CHECK_PAGE, Server="cloudflare", cf_mitigated="challenge")


def block() -> requests.Response:
    return answer(403, BLOCK_PAGE, Server="cloudflare")


class KindTests(unittest.TestCase):
    def test_its_two_answers_and_the_sites_own(self):
        self.assertEqual(refusal_kind(check()), CHECK)
        self.assertEqual(refusal_kind(block()), BLOCKED)
        self.assertEqual(refusal_kind(answer(403, "error code: 1020", Server="cloudflare")), BLOCKED)
        for said in (answer(403, {"message": "errors.privateVideo"}, Server="cloudflare"),
                     answer(403, "<title>Forbidden</title> behind Cloudflare", Server="cloudflare"),
                     answer(403, BLOCK_PAGE, Server="nginx"), answer(200, BLOCK_PAGE, Server="cloudflare"),
                     SimpleNamespace(status_code=403, headers={}), SimpleNamespace(status_code=403)):
            with self.subTest(said):
                self.assertEqual(refusal_kind(said), "")

    def test_the_sentence_is_taken_for_nothing_else(self):
        for language in LANGUAGES:
            with pinned_language(language), self.assertLogs("iwaratool", "WARNING"):
                told = [refusal(check(), "Iwara"), refusal(block(), "Iwara")]
            self.assertEqual(len(set(told)), 2)
            for text in told:
                with self.subTest(text):
                    self.assertIn("Cloudflare", text)
                    self.assertEqual(subscription_download_block_from_error(text), ("", ""))
                    self.assertNotEqual(classify_failure(text), RETRY)  # another node is the user's to choose
                    self.assertFalse(failed_connection(text))


class IwaraTests(unittest.TestCase):
    def setUp(self):
        self.api = IwaraAPI()
        self.addCleanup(self.api.scraper.close)
        self.enterContext(pinned_language("en"))
        quiet = patch.object(cloudflare, "logger")
        quiet.start()
        self.addCleanup(quiet.stop)

    def _answers(self, response) -> Mock:
        self.api.scraper.get = Mock(side_effect=lambda *_a, **_k: response())
        self.api.scraper.post = Mock(side_effect=lambda *_a, **_k: response())
        return self.api.scraper.get

    def test_a_video_behind_a_refusal_is_not_a_private_one(self):
        for response, words in ((check, "check in a browser"), (block, "blocked by Cloudflare")):
            self._answers(response)
            with self.subTest(words):
                info, error = self.api.get_video_info("abc")
                self.assertIsNone(info)
                self.assertIn(words, error)
                self.assertEqual(subscription_download_block_from_error(error), ("", ""))

    def test_neither_is_one_behind_a_page_of_some_other_gate(self):
        self._answers(lambda: answer(403, "<h1>Forbidden</h1>", Server="squid"))
        _info, error = self.api.get_video_info("abc")
        self.assertNotIn("permission", error)
        self.assertIn("HTTP 403", error)
        self.assertEqual(subscription_download_block_from_error(error), ("", ""))

    def test_the_sites_own_no_still_counts(self):
        self._answers(lambda: answer(403, {"message": "errors.forbidden"}, Server="cloudflare"))
        _info, error = self.api.get_video_info("abc")
        self.assertIn("no permission", error)
        self.assertTrue(subscription_download_block_from_error(error)[0])

    def test_signing_in_names_it_and_a_login_that_is_kept_stays(self):
        self._answers(check)
        ok, error = self.api.login("me", "secret")
        self.assertFalse(ok)
        self.assertIn("check in a browser", error)

        self.api.restore_refresh_token("refresh")
        self.assertTrue(self.api.validate_auth())
        _info, error = self.api.get_video_info("abc")  # its access token cannot be renewed
        self.assertIn("check in a browser", error)
        self.assertTrue(self.api.has_session)

    def test_a_files_list_is_not_asked_for_under_every_salt(self):
        get = self._answers(check)
        found, error = self.api.get_stream_sources({"fileUrl": "https://files.iwara.tv/file/abc?expires=1&hash=2"})
        self.assertEqual(found, [])
        self.assertIn("check in a browser", error)
        get.assert_called_once()


class HanimeTests(unittest.TestCase):
    def test_a_check_a_block_and_the_sites_no_have_words_of_their_own(self):
        self.enterContext(pinned_language("en"))
        told = []
        with patch.object(cloudflare, "logger"):
            for response in (check(), block(), answer(403, "<h1>No</h1>", Server="nginx")):
                with self.assertRaises(HanimeError) as caught:
                    network.refuse(response)
                told.append(str(caught.exception))
        self.assertIn("check in a browser", told[0])
        self.assertIn("blocked by Cloudflare", told[1])
        self.assertIn("refused access", told[2])
        network.refuse(answer(200, "<h1>Films</h1>", Server="cloudflare"))

    def test_the_comments_name_it_too(self):
        with patch.object(hanime, "_session") as session, patch.object(cloudflare, "logger"):
            session.return_value.get.return_value = check()
            with self.assertRaisesRegex(HanimeError, "Cloudflare"):
                hanime.comments("hanime1-42")


if __name__ == "__main__":
    unittest.main()
