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

    def test_settings_cards_of_each_host(self):
        from app.presentation.settings import groups
        from app.ui.pages.settings.page import cards_of

        downloads = groups.find("downloads")
        self.assertIn("paired_devices", cards_of(downloads, desktop=True, server=True))
        self.assertNotIn("nas", cards_of(downloads, desktop=True, server=True))
        self.assertNotIn("paired_devices", cards_of(downloads, desktop=True))
        self.assertIn("nas", cards_of(downloads, desktop=True))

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
                                                         "IWARATOOL_WEB_ALLOWED_ORIGINS": "https://a.example/, https://b"})
        self.assertEqual((parsed.port, parsed.password), (9000, "hunter2"))
        self.assertEqual(parsed.allowed_origins, ("https://a.example", "https://b"))
        self.assertEqual(settings.parse([], {}).allowed_origins, settings.DEFAULT_ORIGINS)
        self.assertEqual(settings.parse([], {"IWARATOOL_WEB_ALLOWED_ORIGINS": ""}).allowed_origins, ())
        self.assertNotIn("hunter2", repr(parsed))

    def test_server_name(self):
        from app.server import settings

        self.assertEqual(settings.server_name({"IWARATOOL_WEB_NAME": "  Home   NAS "}, host="x"), "Home NAS")
        self.assertEqual(settings.server_name({}, host="15b712bd2567", container=True), "IwaraTool-15b712bd2567")
        self.assertEqual(settings.server_name({}, host="itx.local", container=False), "itx")
        self.assertEqual(settings.server_name({}, host="", container=True), "IwaraTool")
        self.assertEqual(len(settings.server_name({"IWARATOOL_WEB_NAME": "n" * 200})), settings.NAME_LIMIT)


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

    def test_device_tokens_expire_and_follow_the_password(self):
        from app.server.auth import Authenticator

        auth = Authenticator("pw", b"s" * 32)
        token = auth.issue_device("abc123", now=1000, max_age=100)
        self.assertEqual(auth.device_of(token, now=1050), "abc123")
        self.assertEqual(auth.device_of(token, now=1101), "")
        self.assertEqual(Authenticator("other", b"s" * 32).device_of(token, now=1050), "")
        self.assertEqual(auth.device_of(token.replace("abc123", "abc124"), now=1050), "")
        self.assertFalse(auth.device_token_valid(token, now=1050))  # no paired list: nobody is paired

    def test_paired_devices_are_kept_until_the_password_changes(self):
        from app.server.auth import Authenticator
        from app.server.devices import Devices

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "paired_devices.json"
            key = Authenticator("pw", b"s" * 32).devices_key()
            first = Devices(path, key)
            phone = first.add("phone", "10.0.0.2", now=100)
            self.assertTrue(first.seen(phone.id, "10.0.0.3", now=200))
            first.flush()
            again = Devices(path, key)
            self.assertEqual([(d.name, d.last_seen, d.address) for d in again.list()], [("phone", 200, "10.0.0.3")])
            self.assertEqual(Devices(path, Authenticator("new", b"s" * 32).devices_key()).list(), [])
            self.assertFalse(again.seen("unknown"))

    def test_a_removal_that_could_not_be_saved_is_reported_and_saved_later(self):
        from unittest import mock

        from app.server.auth import Authenticator
        from app.server.devices import Devices

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "paired_devices.json"
            key = Authenticator("pw", b"s" * 32).devices_key()
            devices = Devices(path, key)
            phone = devices.add("phone", now=100)
            with mock.patch.object(Path, "write_text", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    devices.remove(phone.id)
            self.assertFalse(devices.known(phone.id))  # refused at once all the same
            self.assertEqual([d.id for d in Devices(path, key).list()], [phone.id])  # the file still has it
            devices.flush()
            self.assertEqual(Devices(path, key).list(), [])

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
        from app.server import api, auth, media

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

        from app.server import devices

        authenticator = auth.Authenticator("pw", b"s" * 32)
        authenticator.devices = devices.Devices(Path(self.folder.name) / devices.FILE_NAME, authenticator.devices_key())
        throttle = auth.Throttle()
        throttle.failed = lambda client, now=None: 0  # no delays in tests
        self.authenticator = authenticator
        inner = Starlette(routes=[Route("/", home), WebSocketRoute("/ws", socket), *media.routes("/media"),
                                  *api.routes(authenticator, throttle)])
        app = auth.AuthMiddleware(inner, authenticator, open_paths=("/api/v1/pair",),
                                  token_prefixes=("/api/v1/", "/media/", "/relay/"),
                                  allowed_origins=("https://demo.example",), throttle=throttle)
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


    def test_apps_pair_and_call_with_a_token(self):
        from app.core.models import DownloadTask, TaskStatus
        from app.core.remote import protocol

        self.assertEqual(self.client.post("/api/v1/pair", json={"password": "nope"}).status_code, 401)
        self.assertEqual(self.client.get("/api/v1/info").status_code, 401)
        token = self.client.post("/api/v1/pair", json={"password": "pw", "device": "phone"}).json()["token"]
        headers = {protocol.TOKEN_HEADER: token}
        self.assertTrue(self.client.get("/api/v1/info", headers=headers).json()["downloads"])
        task = DownloadTask(task_id="t1", url="u", video_id="v1", status=TaskStatus.DOWNLOADING, raw_json="{big}")
        fake = SimpleNamespace(get_tasks=lambda: [task], cancel_task=lambda task_id: task_id == "t1",
                               history=SimpleNamespace(get_record=lambda video_id: {"video_id": video_id}))
        with mock.patch("app.server.api._manager", return_value=fake):
            answer = self.client.post("/api/v1/call", headers=headers, json={"method": "get_tasks"}).json()
            tasks = protocol.decode(answer["result"])
            self.assertEqual((tasks[0].task_id, tasks[0].status, tasks[0].raw_json), ("t1", TaskStatus.DOWNLOADING, ""))
            answer = self.client.post("/api/v1/call", headers=headers,
                                      json={"method": "cancel_task", "args": ["t1"]}).json()
            self.assertIs(answer["result"], True)
            answer = self.client.post("/api/v1/call", headers=headers,
                                      json={"method": "history.get_record", "args": ["v1"]}).json()
            self.assertEqual(answer["result"], {"video_id": "v1"})
            refused = self.client.post("/api/v1/call", headers=headers, json={"method": "apply_config"})
            self.assertEqual(refused.status_code, 400)
        self.assertEqual(self.client.get(self.media.file_url(self.file), params={protocol.TOKEN_PARAM: token}).status_code, 200)

    def test_each_device_can_be_removed_alone(self):
        from app.core.remote import protocol

        phone = self.client.post("/api/v1/pair", json={"password": "pw", "device": "phone"}).json()["token"]
        laptop = self.client.post("/api/v1/pair", json={"password": "pw", "device": "laptop"}).json()["token"]
        registry = self.authenticator.devices
        self.assertEqual(sorted(d.name for d in registry.list()), ["laptop", "phone"])
        phone_id = self.authenticator.device_of(phone)
        registry.remove(phone_id)
        refused = self.client.get("/api/v1/info", headers={protocol.TOKEN_HEADER: phone})
        self.assertEqual((refused.status_code, refused.json()["reason"]), (401, "unpaired"))
        self.assertEqual(self.client.get("/api/v1/info", headers={protocol.TOKEN_HEADER: laptop}).status_code, 200)
        # A device leaving on its own (disconnecting) is forgotten as well.
        answer = self.client.post("/api/v1/unpair", headers={protocol.TOKEN_HEADER: laptop}).json()
        self.assertTrue(answer["removed"])
        self.assertEqual(registry.list(), [])
        self.assertEqual(self.client.get("/api/v1/info", headers={protocol.TOKEN_HEADER: laptop}).status_code, 401)

    def test_a_browser_session_is_not_a_device_token(self):
        from app.core.remote import protocol

        cookie_token = self.authenticator.issue()
        self.assertEqual(self.client.get("/api/v1/info", headers={protocol.TOKEN_HEADER: cookie_token}).status_code, 401)
        forged = "d.0123456789abcdef.9999999999." + "0" * 64
        self.assertEqual(self.client.get("/api/v1/info", headers={protocol.TOKEN_HEADER: forged}).status_code, 401)

    def test_other_sites_need_the_token_and_the_allow_list(self):
        from app.core.remote import protocol

        preflight = self.client.options("/api/v1/call", headers={
            "origin": "https://demo.example", "access-control-request-method": "POST",
            "access-control-request-private-network": "true"})
        self.assertEqual(preflight.status_code, 204)
        self.assertEqual(preflight.headers["access-control-allow-origin"], "https://demo.example")
        self.assertEqual(preflight.headers["access-control-allow-private-network"], "true")
        other = self.client.options("/api/v1/call", headers={"origin": "https://evil.example",
                                                              "access-control-request-method": "POST"})
        self.assertNotIn("access-control-allow-origin", other.headers)
        self.sign_in()  # a browser cookie does not work for another site's page
        self.assertEqual(self.client.get("/api/v1/info", headers={"origin": "https://evil.example"}).status_code, 401)
        self.assertEqual(self.client.get("/api/v1/info").status_code, 200)
        token = self.client.post("/api/v1/pair", json={"password": "pw", "device": "browser"}).json()["token"]
        answer = self.client.get("/api/v1/info", headers={"origin": "https://demo.example", protocol.TOKEN_HEADER: token})
        self.assertEqual(answer.headers["access-control-allow-origin"], "https://demo.example")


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
