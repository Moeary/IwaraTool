"""Bug-report diagnostics: recent problems from the log, without the account or secrets."""

from __future__ import annotations

import os
import tempfile
import unittest
import zipfile
from unittest import mock
from urllib.parse import parse_qs, urlparse

from app.core import diagnostics
from app.presentation.settings import groups

LOG = """\
2026-12-06 13:20:01,100 INFO    [asyncio_0] iwaratool.bootstrap: IwaraTool 1.3.3 starting (flet interface)
2026-12-06 13:20:02,100 WARNING [subscription-refresh_0] iwaratool.core.net_policy: GET api.iwara.tv -> HTTP 429; retry 1/2 in 1.0s
2026-12-06 13:20:02,200 WARNING [subscription-refresh_1] iwaratool.core.net_policy: GET api.iwara.tv -> HTTP 429; retry 1/2 in 1.0s
2026-12-06 13:20:03,100 ERROR   [iwara-download_0] iwaratool.core.download.transfer: Native download failed for task t1
Traceback (most recent call last):
  File "C:\\Users\\alice\\AppData\\x.py", line 1, in f
requests.exceptions.SSLError: HTTPSConnectionPool(host='phoebe.iwara.tv'): /download?hash=deadbeef&expires=1
2026-12-06 13:20:04,100 INFO    [asyncio_0] iwaratool.ui: fine
"""


class RedactTests(unittest.TestCase):
    def test_secrets_and_names_are_replaced(self):
        text = ('Authorization: Bearer abc.def-ghi  token=xyz&a=1  {"password": "hunter2"}  me@example.com  '
                'C:\\Users\\alice\\data  /home/bob/x  /Users/carol/y  eyJhbGciOiJI.eyJzdWIiOiIxMjM0.sig  myname')
        out = diagnostics.redact(text, secrets=["myname"])
        for leaked in ("abc.def-ghi", "xyz", "hunter2", "me@example.com", "alice", "bob", "carol", "eyJhbGciOiJI", "myname"):
            self.assertNotIn(leaked, out)
        self.assertIn("a=1", out)

    def test_keys_of_services_are_replaced(self):
        out = diagnostics.redact("key sk-proj-MADEUPmadeup-0123_456789 and sk-MADEUPmadeup0123456789  "
                                 "ghp_madeupmadeup0123456789  /task-1234567890123456789", secrets=[])
        self.assertNotIn("MADEUP", out)
        self.assertNotIn("ghp_", out)
        self.assertIn("/task-1234567890123456789", out)

    def test_nas_tokens_and_signed_links_are_replaced(self):
        text = ("Player failed: https://nas.lan:8550/media/f/abcSIGNED123/video.mp4?iwaratool_token=PAIRSECRET "
                "headers {'X-IwaraTool-Token': 'HEADERSECRET'} /media/s/STREAMSIG")
        out = diagnostics.redact(text, secrets=[])
        for leaked in ("abcSIGNED123", "PAIRSECRET", "HEADERSECRET", "STREAMSIG"):
            self.assertNotIn(leaked, out)
        self.assertIn("video.mp4", out)

    def test_the_other_sites_accounts_are_replaced(self):
        from unittest import mock

        from app.core import diagnostics, mediaserver
        from app.core.asmr.account import Account as AsmrAccount
        from app.core.mediaserver import client

        listener = AsmrAccount("asmrtokenvalue", "listener_name", server="")
        viewer = client.Account("emby", "http://emby.home:8096", "embytokenvalue", "u1", "viewer_name")
        lines = [str(client.auth_headers(kind, "0123456789abcdef")) for kind in mediaserver.KINDS]
        lines += ["GET /Videos/1/stream?api_key=0123456789abcdef&x=1", "X-Emby-Token: 0123456789abcdef",
                  'Authorization: MediaBrowser Client="a", Token="0123456789abcdef"',
                  "listener_name viewer_name asmrtokenvalue embytokenvalue"]
        with mock.patch.object(client, "account", lambda kind: viewer if kind == "emby" else None):
            text = diagnostics.redact("\n".join(lines))
        for secret in ("0123456789abcdef", "listener_name", "viewer_name", "asmrtokenvalue", "embytokenvalue"):
            self.assertNotIn(secret, text)
        self.assertIn("x=1", text)
        self.assertTrue(listener.active)

    def test_a_hanime_session_is_replaced_without_its_name(self):
        from app.core import diagnostics
        from app.core.hanime1.account import Account

        account = Account("hanime1_session=eyJsession%3Dvalue0123456789")
        value = account._cookies["hanime1_session"]
        self.assertNotIn(value, diagnostics.redact(f"kept {value} here"))

    def test_signed_in_name_from_settings_is_replaced(self):
        with mock.patch.object(diagnostics, "_known_secrets", return_value=["SecretUser"]):
            self.assertEqual(diagnostics.redact("login SecretUser ok"), "login <redacted> ok")


class RecentProblemsTests(unittest.TestCase):
    def test_warnings_and_errors_with_repeats_folded_and_the_last_traceback_line(self):
        problems = diagnostics.recent_problems(LOG)
        self.assertEqual(len(problems), 2)
        self.assertIn("HTTP 429", problems[0])
        self.assertIn("(×2)", problems[0])
        self.assertIn("Native download failed", problems[1])
        self.assertIn("SSLError", problems[1])
        self.assertNotIn("deadbeef", problems[1])
        self.assertNotIn("INFO", "".join(problems))

    def test_keeps_only_the_last_ones(self):
        lines = "".join(f"2026-12-06 13:20:{i:02d},000 ERROR   [t] m: failure {i}\n" for i in range(30))
        problems = diagnostics.recent_problems(lines, limit=5)
        self.assertEqual(len(problems), 5)
        self.assertIn("failure 29", problems[-1])


class BundleTests(unittest.TestCase):
    def test_bundle_holds_the_report_and_redacted_logs(self):
        with tempfile.TemporaryDirectory() as folder:
            logs = os.path.join(folder, "logs")
            os.makedirs(logs)
            with open(os.path.join(logs, "iwaratool.log"), "w", encoding="utf-8") as handle:
                handle.write(LOG)
            target = os.path.join(folder, "bundle.zip")
            with mock.patch.object(diagnostics, "log_dir", return_value=logs), \
                    mock.patch.object(diagnostics, "_known_secrets", return_value=[]):
                self.assertEqual(diagnostics.write_log_bundle(target, interface="windows, native"), 1)
            with zipfile.ZipFile(target) as archive:
                self.assertEqual(sorted(archive.namelist()), ["diagnostics.txt", "logs/iwaratool.log"])
                report = archive.read("diagnostics.txt").decode()
                log = archive.read("logs/iwaratool.log").decode()
        self.assertIn("IwaraTool", report)
        self.assertIn("Recent warnings and errors", report)
        self.assertNotIn("deadbeef", log)
        self.assertNotIn("alice", log)


class IssueUrlTests(unittest.TestCase):
    def test_fields_are_filled_by_id(self):
        url = groups.new_issue_url("bug_report.yml", version="1.4.0", platform="windows", diagnostics="")
        query = parse_qs(urlparse(url).query)
        self.assertEqual(query["template"], ["bug_report.yml"])
        self.assertEqual(query["version"], ["1.4.0"])
        self.assertNotIn("diagnostics", query)

    def test_ids_exist_in_the_templates(self):
        root = os.path.join(os.path.dirname(__file__), "..", "..", "..", ".github", "ISSUE_TEMPLATE")
        with open(os.path.join(root, "bug_report.yml"), encoding="utf-8") as handle:
            bug = handle.read()
        for field in ("version", "platform", "diagnostics"):
            self.assertIn(f"id: {field}\n", bug)


if __name__ == "__main__":
    unittest.main()
