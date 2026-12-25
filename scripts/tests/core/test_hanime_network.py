"""Hanime1 sessions ignore .netrc but still take the system or configured proxy."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests

from app.config import app_config
from app.core import hanime1 as h
from app.core import web_session
from app.core.hanime1 import client, network
from app.core.hanime1.account import Account
from app.core.net_errors import network_hint
from app.i18n import tr
from scripts.tests.core.hanime_fixtures import KEY

SYSTEM = {"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890", "no": "localhost"}
FILE = "https://vdownload.hembed.com/sample-720p.mp4"


class ProxyTests(unittest.TestCase):
    def setUp(self):
        for p in (patch.object(type(app_config), "api_proxy_enabled", False),
                  patch.object(type(app_config), "api_proxy_url", "http://127.0.0.1:9000"),
                  patch("urllib.request.getproxies", return_value=SYSTEM),
                  patch("urllib.request.proxy_bypass", return_value=False)):
            p.start()
            self.addCleanup(p.stop)

    def test_system_proxy_without_other_entries(self):
        self.assertEqual(network.system_proxies(h.ROOT), {k: SYSTEM[k] for k in ("http", "https")})
        with patch("urllib.request.proxy_bypass", return_value=True):
            self.assertEqual(network.system_proxies(h.ROOT), {})
        with patch("urllib.request.getproxies", side_effect=OSError):
            self.assertEqual(network.system_proxies(h.ROOT), {})

    def test_configured_proxy_wins(self):
        self.assertEqual(network.page_proxies(h.ROOT)["https"], SYSTEM["https"])
        with patch.object(type(app_config), "api_proxy_enabled", True):
            self.assertEqual(network.page_proxies(h.ROOT), {"http": "http://127.0.0.1:9000",
                                                            "https": "http://127.0.0.1:9000"})
        self.assertEqual(network.file_proxies(FILE, {"http": None, "https": None})["https"], SYSTEM["https"])
        self.assertEqual(network.file_proxies(FILE, None)["https"], SYSTEM["https"])
        self.assertEqual(network.file_proxies(FILE, {"https": "socks5://d:1"}), {"https": "socks5://d:1"})

    def test_page_session_and_media_use_the_proxy(self):
        local = SimpleNamespace()
        with patch.object(client, "_local", local), patch.object(client, "enabled", return_value=True):
            session = client._session(page=True)
            self.assertFalse(session.trust_env)
            self.assertEqual(session.proxies["https"], SYSTEM["https"])
            files = client._session(page=False)
            files.get = Mock(return_value=Mock(status_code=206, headers={"Content-Type": "video/mp4"}))
            client.fetch_media(KEY, FILE, video=True, proxies={"http": None, "https": None})
        self.assertEqual(files.get.call_args.kwargs["proxies"]["https"], SYSTEM["https"])

    def test_connection_errors_suggest_the_proxy(self):
        page = Mock()
        page.get.side_effect = requests.ConnectionError("refused")
        with patch.object(client, "_session", return_value=page), self.assertRaises(h.HanimeError) as error:
            client.detail(KEY)
        self.assertIn(network_hint(), str(error.exception))

    def test_account_requests_use_the_proxy(self):
        with patch("app.core.hanime1.account.enabled", return_value=True), \
                patch.object(app_config, "get_ui_value", return_value="all"):
            user = Account("test-session")
            self.addCleanup(user.close)
            user._http.request = Mock(side_effect=requests.ConnectionError("refused"))
            with self.assertRaises(h.HanimeError) as error:
                user.verify()
        self.assertEqual(user._http.request.call_args.kwargs["proxies"]["https"], SYSTEM["https"])
        self.assertIn(network_hint(), str(error.exception))

    def test_an_account_page_of_too_great_a_length_is_stopped_and_named(self):
        with patch("app.core.hanime1.account.enabled", return_value=True), \
                patch.object(app_config, "get_ui_value", return_value="all"):
            user = Account("test-session")
            self.addCleanup(user.close)
            self.assertEqual(user._http.get_adapter("https://hanime1.me/")._limit, 8 * 1024 * 1024)
            user._http.request = Mock(side_effect=web_session.TooLarge("over"))
            with self.assertRaisesRegex(h.HanimeError, tr("Response too large", "原站响应过大", "応答が大きすぎます")):
                user.verify()


if __name__ == "__main__":
    unittest.main()
