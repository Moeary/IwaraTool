"""The WebAssembly page (app/browser): relay addresses, request rewriting, thread shims and hidden pages."""

from __future__ import annotations

import concurrent.futures
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


class RelayTests(unittest.TestCase):
    def setUp(self):
        from app.browser import relay

        self.relay = relay
        self.config = relay.RelayConfig("https://relay.example/x", "k")

    def test_iwara_addresses_go_through_the_relay(self):
        rewrite = self.relay.rewrite
        self.assertEqual(rewrite("https://api.iwara.tv/videos?limit=1", self.config),
                         "https://relay.example/x/api.iwara.tv/videos?limit=1")
        self.assertEqual(rewrite("https://i.iwara.tv", self.config), "https://relay.example/x/i.iwara.tv/")
        self.assertEqual(rewrite("https://example.com/a", self.config), "https://example.com/a")
        self.assertEqual(rewrite("https://evil-iwara.tv/a", self.config), "https://evil-iwara.tv/a")
        self.assertEqual(rewrite("https://api.iwara.tv/x", self.relay.RelayConfig()), "https://api.iwara.tv/x")

    def test_pictures_carry_the_key_in_the_query(self):
        image = self.relay.image_url
        self.assertEqual(image("https://i.iwara.tv/a/b.jpg", self.config),
                         "https://relay.example/x/i.iwara.tv/a/b.jpg?relay_key=k")
        self.assertEqual(image("https://i.iwara.tv/a.jpg?w=1", self.config),
                         "https://relay.example/x/i.iwara.tv/a.jpg?w=1&relay_key=k")
        self.assertEqual(image("/local.png", self.config), "/local.png")
        self.assertEqual(image("", self.config), "")

    def test_normalize_adds_https_and_drops_the_trailing_slash(self):
        self.assertEqual(self.relay.normalize_url(" relay.example/x/ "), "https://relay.example/x")
        self.assertEqual(self.relay.normalize_url("http://127.0.0.1:8550/relay"), "http://127.0.0.1:8550/relay")
        self.assertEqual(self.relay.normalize_url(""), "")

    def test_the_choice_is_kept_in_the_data_folder(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"IWARATOOL_DATA_DIR": folder}):
            try:
                self.assertFalse(self.relay.load().configured)
                self.relay.save(self.config)
                self.assertTrue((Path(folder) / self.relay.FILE_NAME).is_file())
                self.assertEqual(self.relay.load(), self.config)
                self.relay.clear()
                self.assertFalse(self.relay.current().configured)
                self.assertFalse(self.relay.load().configured)
            finally:
                self.relay.clear()


class RuntimeTests(unittest.TestCase):
    def test_requests_are_pointed_at_the_relay_without_forbidden_headers(self):
        from app.browser import relay, runtime

        request = SimpleNamespace(url="https://api.iwara.tv/videos?limit=1",
                                  headers={"User-Agent": "x", "Referer": "https://www.iwara.tv/", "X-Version": "v",
                                           "Accept-Encoding": "gzip"})
        with mock.patch.object(relay, "current", return_value=relay.RelayConfig("https://r.example", "k")):
            runtime.prepare_request(request)
        self.assertEqual(request.url, "https://r.example/api.iwara.tv/videos?limit=1")
        self.assertEqual(request.headers, {"X-Version": "v", relay.KEY_HEADER: "k"})

    def test_thread_pool_work_runs_in_place(self):
        from app.browser import runtime

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        with mock.patch.object(concurrent.futures.ThreadPoolExecutor, "submit", runtime._submit):
            done = executor.submit(lambda a, b: a + b, 2, 3)
            failed = executor.submit(lambda: 1 / 0)
        executor.shutdown()
        self.assertEqual(done.result(timeout=0), 5)
        self.assertIsInstance(failed.exception(timeout=0), ZeroDivisionError)

    def test_background_threads_are_not_started(self):
        from app.browser import runtime

        ran = []
        thread = threading.Thread(target=lambda: ran.append(1), daemon=True)
        runtime._thread_start(thread)
        self.assertFalse(thread.is_alive())
        thread.join(timeout=0)
        self.assertEqual(ran, [])


class HiddenPagesTests(unittest.TestCase):
    def test_hidden_destinations_leave_the_navigation_and_routes(self):
        from app.ui import routes

        saved = set(routes._HIDDEN)
        try:
            routes.hide({routes.DOWNLOADS, routes.LIBRARY})
            self.assertNotIn(routes.DOWNLOADS, routes.shown(routes.PRIMARY))
            self.assertNotIn(routes.LIBRARY, routes.entries(desktop=True))
            self.assertFalse(routes.allowed(routes.route(routes.DOWNLOADS), desktop=True))
            self.assertIn(routes.HOME, routes.shown(routes.PRIMARY))
        finally:
            routes._HIDDEN.clear()
            routes._HIDDEN.update(saved)

    def test_settings_groups_whose_cards_are_all_hidden_are_not_listed(self):
        from app.presentation.settings import groups

        saved = set(groups._HIDDEN_CARDS)
        try:
            keys = {g.key for g in groups.visible(desktop=True)}
            self.assertIn("downloads", keys)
            downloads = groups.find("downloads")
            groups.hide_cards(downloads.cards)
            self.assertNotIn("downloads", {g.key for g in groups.visible(desktop=True)})
            self.assertFalse(groups.card_shown(downloads.cards[0]))
        finally:
            groups._HIDDEN_CARDS.clear()
            groups._HIDDEN_CARDS.update(saved)


if __name__ == "__main__":
    unittest.main()
