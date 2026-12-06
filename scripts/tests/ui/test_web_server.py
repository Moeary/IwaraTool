"""Server mode (app/server): settings, the access password, /media and the server folder browser."""

from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HAS_WEB = importlib.util.find_spec("starlette") is not None and importlib.util.find_spec("httpx") is not None


class HostCapabilitiesTests(unittest.TestCase):
    def test_server_mode_keeps_server_work_and_drops_the_viewers_device(self):
        from app.ui.platform.capabilities import HOST_SERVER, Capabilities

        caps = Capabilities("macos", HOST_SERVER)
        self.assertTrue(caps.web and caps.server and caps.downloads and caps.repair and caps.tools)
        self.assertTrue(caps.local_aria2 and caps.server_files and caps.save_to_device and caps.keyboard_shortcuts)
        for name in ("open_folder", "player_command", "external_player", "window", "wasm"):
            self.assertFalse(getattr(caps, name), name)
        phone = Capabilities("android", HOST_SERVER)
        self.assertTrue(phone.mobile)
        self.assertFalse(phone.picture_in_picture or phone.keep_awake)

    def test_browser_host_has_no_files(self):
        from app.ui.platform.capabilities import HOST_BROWSER, Capabilities

        caps = Capabilities("windows", HOST_BROWSER)
        self.assertTrue(caps.web and caps.wasm)
        for name in ("downloads", "repair", "tools", "local_aria2", "open_folder", "server_files", "save_to_device"):
            self.assertFalse(getattr(caps, name), name)

    def test_host_variable(self):
        from app.ui.platform import capabilities as module

        with mock.patch.dict(os.environ, {module.HOST_VARIABLE: "server"}):
            self.assertEqual(module.current_host(), module.HOST_SERVER)
        with mock.patch.dict(os.environ, {module.HOST_VARIABLE: "nonsense"}):
            self.assertEqual(module.current_host(), module.HOST_NATIVE)


class SettingsTests(unittest.TestCase):
    def test_password_is_required_off_loopback(self):
        from app.server import settings

        self.assertEqual(settings.parse([], {}).problem(), "")  # 127.0.0.1 by default
        self.assertIn("password", settings.parse(["--host", "0.0.0.0"], {}).problem())
        self.assertEqual(settings.parse(["--host", "0.0.0.0"], {"IWARATOOL_WEB_PASSWORD": "x"}).problem(), "")
        self.assertEqual(settings.parse([], {"IWARATOOL_WEB_HOST": "::", "IWARATOOL_WEB_NO_AUTH": "1"}).problem(), "")

    def test_variables_and_password_file(self):
        from app.server import settings

        with tempfile.TemporaryDirectory() as folder:
            secret = Path(folder) / "pw"
            secret.write_text("hunter2\n", encoding="utf-8")
            parsed = settings.parse(["--port", "9000"], {"IWARATOOL_WEB_PASSWORD_FILE": str(secret),
                                                         "IWARATOOL_WEB_RELAY_KEY": " k ",
                                                         "IWARATOOL_WEB_RELAY_ORIGINS": "https://a.example/, https://b"})
        self.assertEqual((parsed.port, parsed.password, parsed.relay_key), (9000, "hunter2", "k"))
        self.assertEqual(parsed.relay_origins, ("https://a.example", "https://b"))
        self.assertNotIn("hunter2", repr(parsed))


class WebMediaTests(unittest.TestCase):
    def setUp(self):
        from app.core.playback import web_media

        self.media = web_media
        self.saved = dict(web_media._state)
        web_media.enable(b"k" * 32)

    def tearDown(self):
        self.media._state.clear()
        self.media._state.update(self.saved)

    def test_round_trip_and_tampering(self):
        path = "/downloads/作者/a video.mp4"
        url = self.media.file_url(path)
        self.assertTrue(url.startswith("/media/f/") and url.endswith("/a%20video.mp4"))
        token = url.split("/")[3]
        self.assertEqual(self.media.resolve(token), Path(path))
        encoded, _, signature = token.partition(".")
        forged = self.media.token_for("/etc/passwd").split(".")[0] + "." + signature
        self.assertIsNone(self.media.resolve(forged))
        self.assertIsNone(self.media.resolve(encoded))
        self.assertTrue(self.media.file_url(path, download=True).endswith("?download=1"))

    def test_browser_source(self):
        from app.ui.services.media_urls import browser_src

        page = SimpleNamespace(web=True, url="wss://nas.example:8443")
        self.assertTrue(browser_src(page, "/data/cover.jpg").startswith("https://nas.example:8443/media/f/"))
        self.assertEqual(browser_src(page, "/media/s/abc"), "https://nas.example:8443/media/s/abc")
        self.assertEqual(browser_src(page, "https://i.iwara.tv/x.jpg"), "https://i.iwara.tv/x.jpg")
        self.assertEqual(browser_src(SimpleNamespace(web=False, url=""), "/data/cover.jpg"), "/data/cover.jpg")


class AuthenticatorTests(unittest.TestCase):
    def test_cookie_expires_and_follows_the_password(self):
        from app.server.auth import MAX_AGE, Authenticator

        auth = Authenticator("pw", b"s" * 32)
        token = auth.issue(now=1000)
        self.assertTrue(auth.valid(token, now=1001))
        self.assertFalse(auth.valid(token, now=1000 + MAX_AGE + 1))
        self.assertFalse(Authenticator("other", b"s" * 32).valid(token, now=1001))
        self.assertFalse(auth.valid("garbage", now=1001))
        self.assertTrue(auth.check_password("pw") and not auth.check_password("PW"))

    def test_throttle_locks_out_after_many_failures(self):
        from app.server.auth import FAILURES_BEFORE_LOCK, LOCK_SECONDS, Throttle

        throttle = Throttle()
        for _ in range(FAILURES_BEFORE_LOCK):
            self.assertLessEqual(throttle.failed("1.2.3.4", now=100), 4.0)
        self.assertGreater(throttle.locked("1.2.3.4", now=101), 0)
        self.assertEqual(throttle.locked("5.6.7.8", now=101), 0)
        self.assertEqual(throttle.locked("1.2.3.4", now=101 + LOCK_SECONDS), 0)

    def test_secret_is_kept(self):
        from app.server.auth import load_secret

        with tempfile.TemporaryDirectory() as folder:
            first = load_secret(Path(folder))
            self.assertEqual(load_secret(Path(folder)), first)
            self.assertEqual(len(first), 32)


@unittest.skipUnless(HAS_WEB, "starlette / httpx not installed")
class MiddlewareTests(unittest.TestCase):
    def setUp(self):
        from starlette.applications import Starlette
        from starlette.responses import PlainTextResponse
        from starlette.routing import Route, WebSocketRoute
        from starlette.testclient import TestClient

        from app.core.playback import web_media
        from app.server import auth, media

        self.saved = dict(web_media._state)
        web_media.enable(b"k" * 32)
        self.folder = tempfile.TemporaryDirectory()
        self.file = Path(self.folder.name) / "clip.mp4"
        self.file.write_bytes(bytes(range(256)) * 4)

        async def home(_request):
            return PlainTextResponse("app")

        async def socket(websocket):
            await websocket.accept()
            await websocket.send_text("hi")
            await websocket.close()

        inner = Starlette(routes=[Route("/", home), WebSocketRoute("/ws", socket), *media.routes("/media", None)])
        app = auth.AuthMiddleware(inner, auth.Authenticator("pw", b"s" * 32), open_prefixes=("/relay/",))
        app.throttle.failed = lambda client, now=None: 0  # no delays in tests
        self.client = TestClient(app, follow_redirects=False)
        self.media = web_media

    def tearDown(self):
        self.folder.cleanup()
        self.media._state.clear()
        self.media._state.update(self.saved)

    def sign_in(self):
        response = self.client.post("/login", data={"password": "pw", "next": "/"})
        self.assertEqual(response.status_code, 303)
        return response

    def test_pages_need_the_password(self):
        response = self.client.get("/", headers={"accept": "text/html"})
        self.assertEqual((response.status_code, response.headers["location"]), (303, "/login?next=/"))
        self.assertEqual(self.client.get("/media/f/x/y").status_code, 401)
        self.assertIn(b"password", self.client.get("/login").content)
        self.assertEqual(self.client.post("/login", data={"password": "nope"}).status_code, 401)
        self.sign_in()
        self.assertEqual(self.client.get("/").text, "app")
        self.assertEqual(self.client.get("/logout").status_code, 303)

    def test_next_stays_on_this_server(self):
        response = self.client.post("/login", data={"password": "pw", "next": "//evil.example/"})
        self.assertEqual(response.headers["location"], "/")

    def test_websocket_needs_the_cookie_and_this_origin(self):
        from starlette.websockets import WebSocketDisconnect

        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/ws") as ws:
                ws.receive_text()
        self.sign_in()
        with self.client.websocket_connect("/ws") as ws:
            self.assertEqual(ws.receive_text(), "hi")
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/ws", headers={"origin": "https://evil.example"}) as ws:
                ws.receive_text()

    def test_files_with_ranges(self):
        self.sign_in()
        url = self.media.file_url(self.file)
        whole = self.client.get(url)
        self.assertEqual((whole.status_code, len(whole.content)), (200, 1024))
        part = self.client.get(url, headers={"range": "bytes=10-19"})
        self.assertEqual((part.status_code, part.content), (206, bytes(range(10, 20))))
        saved = self.client.get(self.media.file_url(self.file, download=True))
        self.assertIn("attachment", saved.headers["content-disposition"])
        self.assertEqual(self.client.get("/media/f/bogus.token/clip.mp4").status_code, 404)


class ServerFilesTests(unittest.TestCase):
    def test_listing_filters_and_sorts(self):
        from app.presentation import server_files

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "b").mkdir()
            (root / "A").mkdir()
            (root / ".hidden").mkdir()
            (root / "x.zip").write_text("")
            (root / "y.txt").write_text("")
            listing = server_files.list_folder(root, files=True, extensions=("zip",))
            self.assertEqual([p.name for p in listing.folders], ["A", "b"])
            self.assertEqual([p.name for p in listing.files], ["x.zip"])
            self.assertEqual(server_files.list_folder(root, files=False).files, ())
            self.assertTrue(server_files.list_folder(root / "missing", files=False).error)
            self.assertEqual(server_files.start_folder(str(root / "x.zip"), []), root)
            self.assertEqual(server_files.start_folder(str(root / "gone" / "deeper"), [str(root)]), root)


if __name__ == "__main__":
    unittest.main()
