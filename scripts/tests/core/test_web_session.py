"""The sessions for Iwara and Hanime1: curl_cffi for what is read whole, requests for files and where there is none."""
from __future__ import annotations

import gzip
import importlib.util
import json
import sys
import threading
import tomllib
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import requests

from app.core import net_errors, web_session

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "tools"))


class _Site(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path.startswith("/slow"):
            self.server.release.wait(5)
        if self.path == "/moved":  # an address some servers put in the header as raw UTF-8
            return self._reply(302, b"", ("Location", "/echo?name=中".encode().decode("latin-1")))
        if self.path.startswith("/redirect"):
            return self._reply(302, b"", ("Location", "/echo"), ("Set-Cookie", "hop=1; Path=/"))
        if self.path == "/big":
            return self._reply(200, b"x" * 200_000)
        if self.path == "/packed":  # small on the wire, large once unpacked
            return self._reply(200, gzip.compress(bytes(200_000)), ("Content-Encoding", "gzip"))
        cookies = []
        if self.path == "/cookies":
            cookies = [("Set-Cookie", "first=1; Path=/"), ("Set-Cookie", "second=2; Path=/")]
        seen = {"method": self.command, "path": self.path, "body": body.decode(),
                "headers": {name.lower(): value for name, value in self.headers.items()}}
        self._reply(200, json.dumps(seen).encode(), ("Content-Type", "application/json"), *cookies)

    do_POST = do_HEAD = do_GET

    def _reply(self, status, body, *headers):
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def log_message(self, *args):
        pass


class _Served(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
        cls.server.daemon_threads = True
        cls.server.release = threading.Event()
        cls.server.handle_error = lambda *_args: None  # a client that gave up
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.release.set()
        cls.server.shutdown()
        cls.server.server_close()


@unittest.skipIf(web_session.curl is None, "no curl_cffi on this machine")
class ChromeTests(_Served):
    def setUp(self):
        self.session = web_session.new_session()
        self.addCleanup(self.session.close)
        self.session.trust_env = False
        # As over HTTPS, without a certificate to make up.
        self.session.mount("http://", web_session.ChromeAdapter(schemes=("http",)))

    def test_greets_as_chrome_and_keeps_what_the_caller_says(self):
        seen = self.session.get(f"{self.url}/echo", headers={"Accept": "application/json", "X-Site": "www.iwara.tv"},
                                timeout=10).json()["headers"]
        self.assertIn("Chrome/", seen["user-agent"])
        self.assertIn("sec-ch-ua", seen)
        self.assertEqual(seen["accept"], "application/json")
        self.assertEqual(seen["x-site"], "www.iwara.tv")

    def test_bodies_arrive(self):
        for body, sent in (({"json": {"email": "a"}}, '{"email": "a"}'), ({"data": {"q": "1 2"}}, "q=1+2"), ({}, "")):
            with self.subTest(body):
                seen = self.session.post(f"{self.url}/echo", timeout=10, **body).json()
                self.assertEqual((seen["method"], seen["body"]), ("POST", sent))
                self.assertEqual(seen["headers"]["content-length"], str(len(sent)))

    def test_cookies_stay_in_the_requests_session(self):
        answer = self.session.get(f"{self.url}/cookies", timeout=10)
        self.assertEqual(sorted(answer.cookies.keys()), ["first", "second"])
        self.assertEqual(sorted(self.session.cookies.keys()), ["first", "second"])
        self.assertEqual(self.session.get(f"{self.url}/echo", timeout=10).json()["headers"]["cookie"],
                         "first=1; second=2")
        self.session.cookies.clear()  # curl keeps none of its own
        self.assertNotIn("cookie", self.session.get(f"{self.url}/echo", timeout=10).json()["headers"])

    def test_requests_follows_redirects(self):
        answer = self.session.get(f"{self.url}/redirect", timeout=10)
        self.assertEqual((answer.status_code, answer.url, answer.reason), (200, f"{self.url}/echo", "OK"))
        self.assertEqual([hop.status_code for hop in answer.history], [302])
        self.assertEqual(answer.json()["headers"]["cookie"], "hop=1")
        stopped = self.session.get(f"{self.url}/redirect", timeout=10, allow_redirects=False)
        self.assertTrue(stopped.is_redirect)
        self.assertEqual(self.session.get(f"{self.url}/moved", timeout=10).json()["path"], "/echo?name=%E4%B8%AD")

    def test_head_and_a_signed_address(self):
        head = self.session.head(f"{self.url}/echo", timeout=10)
        self.assertEqual((head.status_code, head.content), (200, b""))
        seen = self.session.get(f"{self.url}/echo?sig=a%2Fb%3D&x=1", timeout=10).json()
        self.assertEqual(seen["path"], "/echo?sig=a%2Fb%3D&x=1")

    def test_the_environment_adds_no_proxy_of_its_own(self):
        with patch.dict("os.environ", {"http_proxy": "http://127.0.0.1:9", "ALL_PROXY": "http://127.0.0.1:9"}):
            self.assertEqual(self.session.get(f"{self.url}/echo", timeout=10).status_code, 200)

    def test_a_proxy_asked_for_is_used_whatever_the_environment_leaves_out(self):
        gone = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
        port = gone.server_port
        gone.server_close()
        with patch.dict("os.environ", {"NO_PROXY": "*", "no_proxy": "*"}):
            with self.assertRaises(requests.exceptions.ProxyError):
                self.session.get(f"{self.url}/echo", proxies={"http": f"http://127.0.0.1:{port}"}, timeout=10)

    def test_a_folder_of_certificates_is_left_to_requests(self):
        with TemporaryDirectory() as folder:
            seen = self.session.get(f"{self.url}/echo", verify=folder, timeout=10).json()["headers"]
        self.assertNotIn("sec-ch-ua", seen)

    def test_a_file_goes_through_requests(self):
        with self.session.get(f"{self.url}/echo", stream=True, timeout=10) as answer:
            seen = json.loads(b"".join(answer.iter_content(64)))["headers"]
        self.assertEqual(seen["user-agent"], web_session.BROWSER_HEADERS["User-Agent"])
        self.assertNotIn("sec-ch-ua", seen)

    def test_failures_are_the_ones_requests_raises(self):
        closed = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
        port = closed.server_port
        closed.server_close()
        for url, extra, raised, kind in (
                (f"http://127.0.0.1:{port}/", {}, requests.ConnectionError, net_errors.REFUSED),
                (f"{self.url}/slow", {"timeout": 0.3}, requests.ReadTimeout, net_errors.TIMEOUT),
                (f"{self.url}/echo", {"proxies": {"http": f"http://127.0.0.1:{port}"}},
                 requests.exceptions.ProxyError, net_errors.PROXY)):
            with self.subTest(kind), self.assertRaises(raised) as caught:
                self.session.get(url, **{"timeout": 10, **extra})
            self.assertEqual(net_errors.kind(caught.exception), kind, caught.exception)

    def test_a_closed_session_can_be_used_again(self):
        self.session.close()
        self.assertEqual(self.session.get(f"{self.url}/echo", timeout=10).status_code, 200)


class LimitTests(_Served):
    def sessions(self):
        """A session of at most 100 000 bytes an answer, one for each way of fetching it."""
        adapters = {"requests": web_session._Adapter(100_000)}
        if web_session.curl is not None:
            adapters["curl_cffi"] = web_session.ChromeAdapter(schemes=("http",), limit=100_000)
        for name, adapter in adapters.items():
            session = requests.Session()
            session.trust_env = False
            session.mount("http://", adapter)
            self.addCleanup(session.close)
            yield name, session

    def test_an_answer_over_the_limit_is_stopped_as_it_is_unpacked(self):
        for name, session in self.sessions():
            for path in ("/big", "/packed"):
                with self.subTest(name, path=path), self.assertRaises(web_session.TooLarge):
                    session.get(f"{self.url}{path}", timeout=10)
            with self.subTest(name, path="/cookies"):  # and the session goes on
                answer = session.get(f"{self.url}/cookies", timeout=10)
                self.assertEqual(answer.json()["method"], "GET")
                self.assertEqual(sorted(answer.cookies.keys()), ["first", "second"])

    def test_a_new_session_takes_the_limit_for_both_kinds_of_address(self):
        with web_session.new_session(limit=5) as session:
            for address in ("https://hanime1.me/", "http://hanime1.me/"):
                self.assertEqual(session.get_adapter(address)._limit, 5)


class CurlWordsTests(unittest.TestCase):
    def test_what_curl_says_of_a_failure_is_known(self):
        for words, kind in (
                ("curl: (6) Could not resolve host: api.iwara.tv", net_errors.NO_ADDRESS),
                ("curl: (5) Could not resolve proxy: nas", net_errors.PROXY),
                ("curl: (56) Proxy CONNECT aborted", net_errors.PROXY),
                ("curl: (35) BoringSSL SSL_connect: Connection closed abruptly", net_errors.CUT_OFF),
                ("curl: (52) Empty reply from server", net_errors.CUT_OFF),
                ("curl: (92) HTTP/2 stream 1 was not closed cleanly: CANCEL (err 8)", net_errors.CUT_OFF),
                ("curl: (60) SSL certificate OpenSSL verify result: self signed certificate (18)",
                 net_errors.CERTIFICATE)):
            with self.subTest(words):
                self.assertEqual(net_errors.kind(requests.ConnectionError(words)), kind)


class WithoutCurlTests(_Served):
    def test_everything_goes_through_requests_under_a_browsers_name(self):
        spec = importlib.util.spec_from_file_location("web_session_without_curl", web_session.__file__)
        without = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"curl_cffi": None}):  # as where there is no build for the device
            spec.loader.exec_module(without)
        self.assertIsNone(without.curl)
        self.assertIn("requests", without.description())
        with without.new_session() as session:
            session.trust_env = False
            self.assertIs(type(session.get_adapter("https://api.iwara.tv/")), requests.adapters.HTTPAdapter)
            seen = session.get(f"{self.url}/echo", timeout=10).json()["headers"]
        self.assertEqual(seen["user-agent"], web_session.BROWSER_HEADERS["User-Agent"])
        self.assertIn("text/html", seen["accept"])


class PackagingTests(unittest.TestCase):
    def test_every_list_asks_for_the_same_curl_cffi(self):
        import build
        import curl_standin

        wanted = f"curl_cffi=={curl_standin.VERSION}"
        pixi = tomllib.loads((ROOT / "pixi.toml").read_text(encoding="utf-8"))
        self.assertEqual(pixi["pypi-dependencies"]["curl_cffi"], f"=={curl_standin.VERSION}")
        self.assertIn(wanted, (ROOT / "docker" / "requirements.txt").read_text(encoding="utf-8").split())
        app = tomllib.loads(build.PYPROJECT.format(version="1.0"))["project"]["dependencies"]
        self.assertIn(f"{wanted}; platform_system != 'Emscripten'", app)  # no WebAssembly build of it

    def test_the_stand_in_for_32_bit_arm_fails_to_import(self):
        import curl_standin

        with TemporaryDirectory(prefix="with space ") as folder:
            env = curl_standin.environment(Path(folder) / "wheels", {"PIP_FIND_LINKS": "https://example.invalid/"})
            first, ours = env["PIP_FIND_LINKS"].split()
            self.assertEqual((first, ours), ("https://example.invalid/", (Path(folder) / "wheels").resolve().as_uri()))
            wheel = Path(folder) / "wheels" / f"curl_cffi-{curl_standin.VERSION}-{curl_standin.TAG}.whl"
            with zipfile.ZipFile(wheel) as archive:
                source = archive.read("curl_cffi/__init__.py").decode()
        with self.assertRaises(ImportError):
            exec(compile(source, "stand-in", "exec"), {})


if __name__ == "__main__":
    unittest.main()
