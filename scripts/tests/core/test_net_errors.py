"""A site or server that cannot be reached is told in a sentence: why, and what to look at; never requests' own words."""

from __future__ import annotations

import socket
import threading
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests

from app.core import net_errors
from app.core.download.retry_policy import RETRY, classify_failure
from app.core.net_errors import failed_connection, kind, plain, says_unreachable, unreachable
from app.i18n import pinned_language

LANGUAGES = ("en", "zh", "ja")
POOL = "HTTPSConnectionPool(host='api.iwara.tv', port=443): Max retries exceeded with url: /user/token?key=secret "


def ask(url: str, **kwargs) -> Exception:
    """The error of a request that cannot work."""
    session = requests.Session()
    session.trust_env = False
    try:
        session.get(url, timeout=kwargs.pop("timeout", 5), **kwargs)
    except requests.RequestException as exc:
        return exc
    raise AssertionError("it was answered")


@contextmanager
def listener(answer):
    """A local server that calls ``answer(connection)`` for each connection; gives its port."""
    server = socket.create_server(("127.0.0.1", 0))
    open_connections = []

    def serve():
        while True:
            try:
                connection, _address = server.accept()
            except OSError:
                return
            open_connections.append(connection)
            answer(connection)

    threading.Thread(target=serve, daemon=True).start()
    try:
        yield server.getsockname()[1]
    finally:
        server.close()
        for connection in open_connections:
            connection.close()


def closed_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as server:
        return server.getsockname()[1]


def says(status: int, body=None, url: str = ""):
    return SimpleNamespace(status_code=status, url=url, headers={}, close=lambda: None, text="",
                           json=Mock(side_effect=ValueError()) if body is None else Mock(return_value=body))


class KindTests(unittest.TestCase):
    def test_what_requests_raises(self):
        self.assertEqual(kind(ask(f"http://127.0.0.1:{closed_port()}/")), net_errors.REFUSED)
        self.assertEqual(kind(ask("http://example.test/", proxies={"http": f"http://127.0.0.1:{closed_port()}"})),
                         net_errors.PROXY)
        with listener(lambda connection: None) as port:
            self.assertEqual(kind(ask(f"http://127.0.0.1:{port}/", timeout=0.2)), net_errors.TIMEOUT)
        with listener(lambda connection: connection.close()) as port:
            self.assertEqual(kind(ask(f"http://127.0.0.1:{port}/")), net_errors.CUT_OFF)
        with listener(lambda connection: (connection.recv(1024), connection.sendall(b"HTTP/1.1 400 Bad\r\n\r\n"))) as port:
            self.assertEqual(kind(ask(f"https://127.0.0.1:{port}/")), net_errors.INSECURE)  # plain HTTP is spoken there

    def test_what_systems_say(self):
        for said, expected in (
            ("(Caused by NameResolutionError(\"[Errno 8] nodename nor servname provided, or not known\"))", net_errors.NO_ADDRESS),
            ("(Caused by NewConnectionError('[Errno 7] No address associated with hostname'))", net_errors.NO_ADDRESS),
            ("(Caused by NewConnectionError('[Errno 11001] getaddrinfo failed'))", net_errors.NO_ADDRESS),
            ("(Caused by NewConnectionError('[WinError 10061] 由于目标计算机积极拒绝，无法连接。'))", net_errors.REFUSED),
            ("(Caused by NewConnectionError('[WinError 10060] 连接尝试失败。'))", net_errors.TIMEOUT),
            ("(Caused by NewConnectionError('[Errno 65] No route to host'))", net_errors.NO_WAY),
            ("(Caused by NewConnectionError('[Errno 101] Network is unreachable'))", net_errors.NO_WAY),
            ("(Caused by ProxyError('Unable to connect to proxy', OSError('Tunnel connection failed: 502 Bad Gateway')))",
             net_errors.PROXY),
            ("(Caused by SSLError(SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] self-signed certificate')))",
             net_errors.CERTIFICATE),
            ("(Caused by SSLError(SSLEOFError(8, 'EOF occurred in violation of protocol')))", net_errors.CUT_OFF),
        ):
            with self.subTest(said):
                self.assertEqual(kind(POOL + said), expected)
                self.assertEqual(kind(requests.ConnectionError(POOL + said)), expected)

    def test_the_cause_counts_and_a_path_does_not(self):
        try:
            try:
                raise OSError("[Errno 61] Connection refused")
            except OSError as cause:
                raise RuntimeError("Connection error.") from cause
        except RuntimeError as error:
            self.assertEqual(kind(error), net_errors.REFUSED)
        self.assertEqual(kind("Max retries exceeded with url: /tags/timeout-certificate (Caused by Oddity())"), "")

    def test_an_answer_that_says_no_is_no_failed_connection(self):
        for error in ("HTTP 504: gateway timeout", RuntimeError("HTTP 403: errors.privateVideo"), "", None,
                      requests.HTTPError("504 Server Error: Gateway Timeout for url: https://api.github.com/x"),
                      ValueError("Expecting value: line 1 column 1 (char 0)"), OSError(28, "No space left on device")):
            with self.subTest(str(error)):
                self.assertFalse(failed_connection(error))
        self.assertEqual(plain("GitHub", RuntimeError("HTTP 403: no")), "HTTP 403: no")
        self.assertTrue(failed_connection(requests.ConnectionError()))  # it does not say why


class SentenceTests(unittest.TestCase):
    def test_every_reason_reads_well_and_stays_a_reason_to_retry(self):
        signs = {found: words[0] for found, words in net_errors._SIGNS}
        for language in LANGUAGES:
            with pinned_language(language):
                told = {found: unreachable("Iwara", requests.ConnectionError(POOL + sign)) for found, sign in signs.items()}
                self.assertEqual(len(set(told.values())), len(signs))  # each has its own words
                for text in (*told.values(), unreachable("Iwara")):
                    with self.subTest(text):
                        self.assertNotIn("secret", text)
                        self.assertNotIn("Pool", text)
                        self.assertIn(net_errors.network_hint(), text)
                        self.assertTrue(says_unreachable(text, "Iwara"))
                        self.assertFalse(says_unreachable(text, "GitHub"))
                        self.assertEqual(kind(text), "")  # said again, it stays as it is
                        self.assertEqual(classify_failure(text), RETRY)

    def test_an_unknown_reason_names_the_error(self):
        text = unreachable("Iwara", requests.ConnectionError("something odd"))
        self.assertIn("ConnectionError", text)
        self.assertNotIn("odd", text)

    def test_an_address_that_is_none(self):
        for url in ("http://", "ftp://nas/", "nas:1"):
            with self.subTest(url), pinned_language("en"):
                self.assertEqual(unreachable("the NAS", ask(url)), "The address of the NAS is not valid.")
        with pinned_language("en"):
            self.assertIn("the proxy did not get through",
                          unreachable("Iwara", requests.exceptions.InvalidSchema("Missing dependencies for SOCKS support.")))


class IwaraTests(unittest.TestCase):
    def setUp(self):
        from app.core.api.client import IwaraAPI

        self.api = IwaraAPI()
        self.addCleanup(self.api.scraper.close)
        self.error = requests.ConnectionError(POOL + "(Caused by NameResolutionError('Failed to resolve'))")

    def check(self, text: str) -> None:
        self.assertEqual(text, unreachable("Iwara", self.error))

    def test_every_lookup_says_it_in_plain_words(self):
        with patch.object(self.api.scraper, "get", side_effect=self.error), self.assertLogs(level="WARNING") as log:
            self.check(self.api.get_video_info("v")[1])
            self.check(self.api.get_image_info("i")[1])
            self.check(self.api.get_related("video", "v")[1])
            self.check(self.api.get_comments("video", "v")[2])
            self.check(self.api.get_user_id("a")[1])
            self.check(self.api.get_user_following("u")[1])
            self.check(self.api.get_videos_page({}, page=0, limit=4)[3])
            self.check(self.api._fetch_file_sources("https://files.iwara.tv/file/a?expires=1", lambda _line: None)[1])
        self.assertIn("NameResolutionError", "\n".join(log.output))  # what a report needs

    def test_signing_in_and_renewing(self):
        with patch.object(self.api.scraper, "post", side_effect=self.error), self.assertLogs(level="WARNING"):
            self.check(self.api.login("name", "password")[1])
            self.api.restore_refresh_token("refresh")
            with patch.object(self.api.scraper, "get", side_effect=AssertionError("asked without a token")):
                self.check(self.api.get_video_info("v")[1])

    def test_the_likes_name_the_connection_not_the_sign_in(self):
        from app.core.search.personal import CollectionError, iwara_likes

        text = unreachable("Iwara", self.error)
        manager = SimpleNamespace(_api_call=Mock(return_value=([], None, False, text)))
        with self.assertRaises(CollectionError) as error:
            iwara_likes(manager, "tv", "all", 0)
        self.assertEqual(str(error.exception), text)

    def test_oreno3d(self):
        from app.core.oreno3d.client import Oreno3DClient

        client = Oreno3DClient(Mock(get=Mock(side_effect=self.error)), delay=0)
        with patch("app.core.oreno3d.client.cancellable_sleep"), self.assertRaises(RuntimeError) as error:
            client.fetch_listing_page(1)
        self.assertEqual(str(error.exception), unreachable("Oreno3D", self.error))


class NasTests(unittest.TestCase):
    PAIR = "http://nas:8550/api/v1/pair"

    def pair(self, answer) -> str:
        from app.core.remote.client import RemoteError, pair

        session = Mock()
        session.post = Mock(side_effect=answer if isinstance(answer, Exception) else [answer])
        with pinned_language("en"), self.assertRaises(RemoteError) as error:
            pair("nas:8550", "pw", "phone", session=session)
        return str(error.exception)

    def test_a_nas_that_is_away(self):
        text = self.pair(requests.ConnectTimeout(POOL + "(Caused by ConnectTimeoutError('timed out'))"))
        self.assertIn("Could not reach the NAS (no answer in time).", text)
        self.assertIn("the NAS is on", text)
        self.assertNotIn("Pool", text)

    def test_a_certificate_and_a_mac_that_keeps_the_app_off_the_network(self):
        self.assertIn("http://", self.pair(requests.exceptions.SSLError("CERTIFICATE_VERIFY_FAILED")))
        away = requests.ConnectionError("[Errno 65] No route to host")
        for platform, named in (("darwin", True), ("linux", False), ("win32", False)):
            with self.subTest(platform), patch("sys.platform", platform):
                self.assertEqual("Local Network" in self.pair(away), named)

    def test_the_servers_no_is_told_in_this_devices_language(self):
        self.assertEqual(self.pair(says(401, {"error": "Wrong password."}, self.PAIR)), "Wrong password.")
        self.assertIn("Too many", self.pair(says(429, {"error": "Too many wrong passwords; try again later."}, self.PAIR)))
        with pinned_language("zh"):
            from app.core.remote.client import _error

            self.assertEqual(str(_error(says(401, {"error": "Wrong password."}, self.PAIR))), "访问口令不正确。")

    def test_what_a_proxy_in_front_of_it_answers(self):
        self.assertIn("may still be starting (HTTP 502)", self.pair(says(502, None, self.PAIR)))
        self.assertIn("HTTP 401", self.pair(says(401, None, self.PAIR)))  # its own sign-in, not the server's
        self.assertIn("does not answer like an IwaraTool server", self.pair(says(200, None, self.PAIR)))
        self.assertIn("does not answer like an IwaraTool server", self.pair(says(200, {"ok": True}, self.PAIR)))


class Aria2Tests(unittest.TestCase):
    def call(self, answer) -> tuple:
        from app.config import app_config
        from app.core.download.aria2 import Aria2DownloadMixin

        aria2 = Aria2DownloadMixin()
        aria2.api = SimpleNamespace(scraper=Mock(post=Mock(side_effect=answer if isinstance(answer, Exception) else [answer])))
        with pinned_language("en"), patch.multiple(type(app_config), aria2_rpc_url="http://nas:6800/jsonrpc", aria2_rpc_token="t"):
            return aria2._aria2_rpc_call("aria2.getVersion", [])

    def test_its_answer(self):
        self.assertEqual(self.call(says(200, {"result": {"version": "1.37.0"}})), ({"result": {"version": "1.37.0"}}, ""))

    def test_a_refusal_is_explained(self):
        data, error = self.call(says(400, {"error": {"code": 1, "message": "Unauthorized"}}))
        self.assertIsNone(data)
        self.assertIn("RPC secret", error)
        self.assertEqual(self.call(says(400, {"error": {"code": 1, "message": "GID 1 is not found"}}))[1], "GID 1 is not found")

    def test_another_service_or_none(self):
        for answer in (says(404), says(200, {"hello": 1}), says(200, ["x"])):
            self.assertIn("usually ends in /jsonrpc", self.call(answer)[1])
        with self.assertLogs(level="WARNING"):
            error = self.call(requests.ConnectionError("[Errno 61] Connection refused"))[1]
        self.assertIn("Could not reach aria2 (nothing answers at this address).", error)
        self.assertEqual(classify_failure(error), RETRY)


class UpdateCheckTests(unittest.TestCase):
    def check(self, error: Exception) -> str:
        from app.core.update_checker import GitHubReleaseChecker

        with pinned_language("en"), self.assertLogs(level="WARNING"):
            return GitHubReleaseChecker(session=Mock(get=Mock(side_effect=error))).check().error

    def test_reasons(self):
        self.assertIn("Could not reach GitHub (no answer in time).", self.check(requests.ReadTimeout("Read timed out.")))
        self.assertIn("Try again in an hour", self.check(requests.HTTPError("403 Client Error", response=says(403))))
        self.assertEqual(self.check(requests.HTTPError("502 Server Error", response=says(502))), "GitHub HTTP 502")


if __name__ == "__main__":
    unittest.main()
