"""Hanime1 has two addresses for one site: pages come from the chosen one, links that are kept name the first."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests

from app.config import app_config
from app.core import cloudflare, hanime1 as h
from app.core.download.url_intake import normalized_link
from app.core.hanime1 import client
from app.core.hanime1.account import COOKIE, Account
from app.presentation.downloads.task_text import task_url

KEY, FIRST, OTHER = "hanime1-42", "https://hanime1.me/watch?v=42", "https://hanimeone.me/watch?v=42"


def at(host: str):
    return patch.multiple(type(app_config), hanime1_address=host, hanime1_enabled=True)


def page(body: str = "", status: int = 200, **headers) -> requests.Response:
    response = requests.Response()
    response.status_code, response._content, response.raw = status, body.encode(), Mock()
    response.headers.update({name.replace("_", "-"): value for name, value in headers.items()})
    return response


class LinkTests(unittest.TestCase):
    def test_a_link_from_either_is_the_same_film_and_is_kept_under_the_first(self):
        for chosen in ("", "hanime1.me"):
            with at(chosen):
                for link in (OTHER, "http://www.hanimeone.me/download?v=42", "hanimeone.me/watch?v=42", FIRST,
                             "www.hanime1.me/watch?v=42", "https://hanime1.com/watch?v=42", "hanime1.com/watch?v=42"):
                    with self.subTest(link, chosen=chosen):
                        self.assertEqual(normalized_link(link), FIRST)
                self.assertEqual(h.watch_url(KEY), FIRST)
        for link in ("https://hanimeone.me.example.com/watch?v=42", "https://nothanimeone.me/watch?v=42",
                     "https://javchu.com/watch?v=42"):
            self.assertEqual(h.key_from_url(link), "")

    def test_what_opens_in_a_browser_follows_the_choice(self):
        task = SimpleNamespace(video_id=KEY, url=FIRST)
        with at("hanimeone.me"):
            self.assertEqual(h.visit_url(FIRST), OTHER)
            self.assertEqual(task_url(task), OTHER)
            self.assertEqual(h.visit_url("https://www.iwara.tv/video/abc"), "https://www.iwara.tv/video/abc")
            self.assertEqual(h.visit_url("https://hanime1.me.example.com/"), "https://hanime1.me.example.com/")
        with at("hanime1.me"):
            self.assertEqual((h.address(), task_url(task)), ("hanime1.me", FIRST))
        for unset in ("", "hanime1.com", "example.com"):  # the one that lets Japanese addresses in
            with self.subTest(unset), at(unset):
                self.assertEqual((h.address(), task_url(task)), ("hanimeone.me", OTHER))


class RequestTests(unittest.TestCase):
    def test_public_pages_come_from_the_chosen_address(self):
        session = Mock()
        session.get.side_effect = lambda *_a, **_k: page("<html></html>")
        with at("hanimeone.me"), patch.object(client, "_session", return_value=session):
            client._page("/search", {})
            with self.assertRaises(h.HanimeError):
                client.comments(KEY)  # a page, where JSON should be
        search, comments = session.get.call_args_list
        self.assertEqual((search.args[0], search.kwargs["headers"]["Referer"]),
                         ("https://hanimeone.me/search", "https://hanimeone.me/"))
        self.assertEqual((comments.args[0], comments.kwargs["headers"]["Referer"]),
                         ("https://hanimeone.me/loadComment", OTHER))

    def test_the_account_goes_along_and_takes_the_cookies_of_that_address_alone(self):
        def answer(_method, url, **_options):
            response = page('<meta name="current-user-id" content="21"><meta name="csrf-token" content="t">')
            response.cookies.set(COOKIE, "renewed-session", domain=".hanimeone.me", path="/")
            response.cookies.set("remember_web_" + "0" * 40, "from-elsewhere", domain=".hanime1.me", path="/")
            return response

        with at("hanimeone.me"), patch.object(app_config, "get_ui_value", return_value="all"), \
                patch("app.core.hanime1.account.enabled", return_value=True):
            user = Account("first-session")
            self.addCleanup(user.close)
            user._http.request = Mock(side_effect=answer)
            user._request("/")
        call = user._http.request.call_args
        self.assertEqual(call.args[1], "https://hanimeone.me/")
        self.assertEqual(call.kwargs["headers"]["Referer"], "https://hanimeone.me/")
        self.assertEqual(user._cookies, {COOKIE: "renewed-session"})

    def test_a_page_that_does_not_come_points_to_the_other_address(self):
        session = Mock()
        words = "站点地址|other address|サイトアドレス"
        with at(""), patch.object(client, "_session", return_value=session), patch.object(cloudflare, "logger"):
            for outcome in (requests.ConnectionError("refused"), page("", 403), page("", 403, cf_mitigated="challenge")):
                session.get.side_effect = [outcome]
                with self.subTest(outcome), self.assertRaisesRegex(h.HanimeError, words):
                    client.detail(KEY)

    def test_the_test_of_an_address_says_how_long_or_why_not(self):
        session = Mock()
        with at(""), patch.object(client, "_session", return_value=session), patch.object(cloudflare, "logger"):
            session.get.side_effect = [page("<html></html>")]
            self.assertGreaterEqual(client.ping("hanimeone.me"), 0)
            self.assertEqual(session.get.call_args.args[0], "https://hanimeone.me/login")
            session.get.side_effect = [page("<html></html>")]
            with patch.object(client, "page_proxies", side_effect=lambda base: {"https": base}):
                client.ping("hanimeone.me")
            self.assertEqual(session.proxies, {"https": "https://hanimeone.me"})  # not the chosen address's
            for outcome, words in ((page("", 403, cf_mitigated="challenge"), "Cloudflare"), (page("", 502), "502"),
                                   (requests.ConnectionError("refused"), "hanimeone.me")):
                session.get.side_effect = [outcome]
                with self.subTest(words), self.assertRaisesRegex(h.HanimeError, words) as caught:
                    client.ping("hanimeone.me")
                self.assertNotRegex(str(caught.exception), "站点地址|other address|サイトアドレス")


if __name__ == "__main__":
    unittest.main()
