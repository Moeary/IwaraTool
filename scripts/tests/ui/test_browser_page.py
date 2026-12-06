"""The WebAssembly page (app/browser): relay addresses, request rewriting, thread shims and hidden pages."""

from __future__ import annotations

import concurrent.futures
import threading
import unittest
from types import SimpleNamespace
from unittest import mock


class RelayTests(unittest.TestCase):
    def setUp(self):
        from app.browser import relay

        self.relay = relay
        self.config = relay.RelayConfig("https://nas.example/relay", "k")

    def test_iwara_addresses_go_through_the_relay(self):
        rewrite = self.relay.rewrite
        self.assertEqual(rewrite("https://api.iwara.tv/videos?limit=1", self.config),
                         "https://nas.example/relay/api.iwara.tv/videos?limit=1")
        self.assertEqual(rewrite("https://i.iwara.tv", self.config), "https://nas.example/relay/i.iwara.tv/")
        self.assertEqual(rewrite("https://example.com/a", self.config), "https://example.com/a")
        self.assertEqual(rewrite("https://evil-iwara.tv/a", self.config), "https://evil-iwara.tv/a")
        self.assertEqual(rewrite("https://api.iwara.tv/x", self.relay.RelayConfig()), "https://api.iwara.tv/x")

    def test_pictures_carry_the_token_in_the_query(self):
        image = self.relay.image_url
        self.assertEqual(image("https://i.iwara.tv/a/b.jpg", self.config),
                         "https://nas.example/relay/i.iwara.tv/a/b.jpg?iwaratool_token=k")
        self.assertEqual(image("https://i.iwara.tv/a.jpg?w=1", self.config),
                         "https://nas.example/relay/i.iwara.tv/a.jpg?w=1&iwaratool_token=k")
        self.assertEqual(image("/local.png", self.config), "/local.png")
        self.assertEqual(image("", self.config), "")

    def test_the_relay_is_the_connected_nas(self):
        from app.core.remote import connection

        backend = connection.Backend(url="https://nas.example", token="t")
        with mock.patch.object(connection, "backend", return_value=backend):
            self.assertEqual(self.relay.current(), self.relay.RelayConfig("https://nas.example/relay", "t"))
        with mock.patch.object(connection, "backend", return_value=None):
            self.assertFalse(self.relay.current().configured)


class DemoTests(unittest.TestCase):
    def test_demo_pictures_are_data_addresses(self):
        from app.browser import demo

        fixture = SimpleNamespace(artwork=lambda path, avatar=False: b"\xff\xd8" + path.encode())
        with mock.patch.dict(demo._state, {"fixture": fixture}), mock.patch.dict(demo._images, clear=True):
            self.assertTrue(demo.active())
            self.assertTrue(demo.image_url("https://i.iwara.tv/image/x.jpg").startswith("data:image/jpeg;base64,"))
            self.assertTrue(demo.image_url("https://i.iwara.tv/image/avatar/u.png").startswith("data:image/png;base64,"))
        with mock.patch.dict(demo._state, {"fixture": None}):
            self.assertEqual(demo.image_url("https://i.iwara.tv/a.jpg"), "https://i.iwara.tv/a.jpg")


class RuntimeTests(unittest.TestCase):
    def test_requests_are_pointed_at_the_relay_without_forbidden_headers(self):
        from app.browser import relay, runtime

        request = SimpleNamespace(url="https://api.iwara.tv/videos?limit=1",
                                  headers={"User-Agent": "x", "Referer": "https://www.iwara.tv/", "X-Version": "v",
                                           "Accept-Encoding": "gzip"})
        with mock.patch.object(relay, "current", return_value=relay.RelayConfig("https://r.example/relay", "k")):
            runtime.prepare_request(request)
        self.assertEqual(request.url, "https://r.example/relay/api.iwara.tv/videos?limit=1")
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

        saved = {reason: set(found) for reason, found in routes._HIDDEN_BY.items()}
        try:
            routes.hide({routes.DOWNLOADS, routes.LIBRARY})
            self.assertNotIn(routes.DOWNLOADS, routes.shown(routes.PRIMARY))
            self.assertNotIn(routes.LIBRARY, routes.entries(desktop=True))
            self.assertFalse(routes.allowed(routes.route(routes.DOWNLOADS), desktop=True))
            self.assertIn(routes.HOME, routes.shown(routes.PRIMARY))
            routes.hide({routes.RULES, routes.DOWNLOADS}, reason="nas")
            routes.unhide("nas")  # what the host hides stays hidden
            self.assertNotIn(routes.DOWNLOADS, routes.shown(routes.PRIMARY))
            self.assertIn(routes.RULES, routes.shown(routes.FOOT + (routes.RULES,)))
        finally:
            routes._HIDDEN_BY.clear()
            routes._HIDDEN_BY.update(saved)
            routes.unhide("")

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
