"""The MCP server (app/mcp): both protocol generations, the token, jobs, tools and bug reports."""

from __future__ import annotations

import http.client
import json
import os
import stat
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from app.config import app_config
from app.core.models import DownloadTask, TaskStatus
from app.mcp import access, desktop, host, issues, jobs, protocol, registry, schema, tools

MODERN = "2026-07-28"


class Base(unittest.TestCase):
    def setUp(self):
        saved = (app_config.mcp_enabled, app_config.mcp_port, app_config.mcp_issue_reports)
        app_config.mcp_enabled = True
        self.token = access.renew_token()

        def restore():
            app_config.mcp_enabled, app_config.mcp_port, app_config.mcp_issue_reports = saved
            access.save("reports", [])
            access.set_github_token("")

        self.addCleanup(restore)

    def post(self, message, **headers):
        sent = {"authorization": f"Bearer {self.token}", **{k.replace("_", "-"): v for k, v in headers.items()}}
        body = message if isinstance(message, bytes) else json.dumps(message).encode()
        answer = protocol.handle("POST", sent, body)
        return answer.status, json.loads(answer.body) if answer.body else None

    def modern(self, method, params=None, *, name=None, meta=None, **headers):
        meta = meta if meta is not None else {protocol.META + "protocolVersion": MODERN, protocol.META + "clientCapabilities": {}}
        sent = {"mcp_protocol_version": MODERN, "mcp_method": method, **({"mcp_name": name} if name else {}), **headers}
        return self.post({"jsonrpc": "2.0", "id": 1, "method": method, "params": {**(params or {}), "_meta": meta}}, **sent)

    def legacy(self, method, params=None, **headers):
        return self.post({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, **headers)


class ProtocolTests(Base):
    def test_off_by_default_and_closed_without_the_token(self):
        self.assertFalse(app_config._DEFAULTS["mcp_enabled"] or app_config._DEFAULTS["mcp_issue_reports"])
        for value in ("", "Bearer ", "Bearer nope", f"Basic {self.token}"):
            self.assertEqual(protocol.handle("POST", {"authorization": value}, b"{}").status, 401)
        self.assertEqual(protocol.handle("GET", {"authorization": f"Bearer {self.token}"}, b"").status, 405)
        app_config.mcp_enabled = False
        self.assertEqual(protocol.handle("POST", {"authorization": f"Bearer {self.token}"}, b"{}").status, 404)

    def test_handshake_clients(self):
        status, answer = self.legacy("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
        self.assertEqual((status, answer["result"]["protocolVersion"]), (200, "2025-06-18"))
        self.assertEqual(self.legacy("initialize", {"protocolVersion": "2024-11-05"})[1]["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(self.post({"jsonrpc": "2.0", "method": "notifications/initialized"}), (202, None))
        self.assertEqual(self.legacy("ping")[1]["result"], {})
        listed = self.legacy("tools/list", mcp_protocol_version="2025-06-18")[1]["result"]
        self.assertEqual([t["name"] for t in listed["tools"]], list(tools.REGISTRY))
        self.assertNotIn("resultType", listed)
        status, answer = self.legacy("resources/list")
        self.assertEqual((status, answer["error"]["code"]), (200, -32601))

    def test_stateless_clients(self):
        status, answer = self.modern("server/discover")
        self.assertEqual((status, answer["result"]["resultType"]), (200, "complete"))
        self.assertIn(MODERN, answer["result"]["supportedVersions"])
        self.assertEqual(answer["result"]["_meta"][protocol.META + "serverInfo"]["name"], "iwaratool")
        self.assertIn("ttlMs", self.modern("tools/list")[1]["result"])
        status, answer = self.modern("ping")
        self.assertEqual((status, answer["error"]["code"]), (404, -32601))
        status, answer = self.modern("tools/list", mcp_method="tools/call")
        self.assertEqual((status, answer["error"]["code"]), (400, -32020))
        status, answer = self.modern("tools/list", meta={protocol.META + "protocolVersion": MODERN})
        self.assertEqual((status, answer["error"]["code"]), (400, -32602))
        status, answer = self.modern("tools/list", mcp_protocol_version="2099-01-01", meta={
            protocol.META + "protocolVersion": "2099-01-01", protocol.META + "clientCapabilities": {}})
        self.assertEqual((status, answer["error"]["code"], answer["error"]["data"]["requested"]), (400, -32022, "2099-01-01"))
        call = {"name": "get_job", "arguments": {"job_id": "x"}}
        self.assertEqual(self.modern("tools/call", call)[1]["error"]["code"], -32020)
        for name in ("get_job", "=?base64?Z2V0X2pvYg==?="):
            self.assertTrue(self.modern("tools/call", call, name=name)[1]["result"]["isError"])

    def test_malformed_messages(self):
        self.assertEqual(self.post(b"{")[1]["error"]["code"], -32700)
        for message in ([], [{"jsonrpc": "2.0", "id": 1, "method": "ping"}], {"id": 1, "method": "ping"},
                        {"jsonrpc": "2.0", "id": None, "method": "ping"}, {"jsonrpc": "2.0", "id": 1}):
            self.assertEqual(self.post(message)[0], 400, message)
        self.assertEqual(self.legacy("tools/call", {"name": "nope"})[1]["error"]["code"], -32602)

    def test_every_tool_describes_itself(self):
        for tool in tools.listing():
            self.assertTrue(tool["description"] and tool["title"], tool["name"])
            self.assertFalse(tool["annotations"]["readOnlyHint"] and tool["annotations"]["destructiveHint"], tool["name"])
            names = tools.REGISTRY[tool["name"]].run.__code__
            self.assertEqual(set(names.co_varnames[:names.co_argcount]), set(tool["inputSchema"]["properties"]), tool["name"])


class AccessTests(Base):
    def test_the_file_is_private_and_logs_hide_what_it_holds(self):
        from app.core import backup, diagnostics

        access.set_github_token("ghp_" + "a" * 30)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(access._file()).st_mode), 0o600)
        self.assertNotIn(access.FILE_NAME, backup.BACKUP_FILES)
        text = diagnostics.redact(f"x {self.token} y {access.github_token()} iwt_{'b' * 40}")
        self.assertNotIn(self.token, text)
        self.assertNotIn("ghp_", text)
        self.assertNotIn("bbbb", text)
        old, new = self.token, access.renew_token()
        self.assertTrue(access.token_valid(new) and not access.token_valid(old))


class SchemaTests(unittest.TestCase):
    def test_arguments(self):
        spec = {"a": schema.number("", low=1, high=5, default=2), "b": schema.texts("", most=2), "c": schema.text("", choices=("x",))}
        self.assertEqual(schema.check(spec, (), None), {"a": 2, "b": None, "c": None})
        self.assertEqual(schema.check(spec, (), {"a": 3.0, "b": ["q"]})["a"], 3)
        for bad in ({"a": 9}, {"a": True}, {"a": "1"}, {"b": [1]}, {"b": ["1", "2", "3"]}, {"c": "y"}, {"z": 1}, []):
            with self.assertRaises(schema.ToolError, msg=bad):
                schema.check(spec, (), bad)
        with self.assertRaises(schema.ToolError):
            schema.check(spec, ("b",), {})


class JobTests(unittest.TestCase):
    def test_follow_cancel_and_one_at_a_time(self):
        gate = threading.Event()

        def work(job):
            job.progress(1, 3, "one")
            while not gate.wait(0.01) and not job.should_stop():
                pass
            return "end"

        first = jobs.run("t", work, wait=0, key="k")
        self.assertEqual(first["state"], jobs.RUNNING)
        with self.assertRaises(schema.ToolError):
            jobs.start("t", work, key="k")
        self.assertEqual(jobs.get(first["job_id"]).describe()["progress"], {"done": 1, "total": 3})
        gate.set()
        ok, answer = registry.call("get_job", {"job_id": first["job_id"], "wait_seconds": 5})
        self.assertEqual((ok, answer["state"], answer["result"]), (True, jobs.DONE, "end"))
        gate.clear()
        second = jobs.start("t", work, key="k")
        self.assertEqual(registry.call("cancel_job", {"job_id": second.id})[1]["state"], jobs.CANCELLED)

    def test_failures_are_told(self):
        def fail(_job):
            raise ValueError("broken")

        with self.assertLogs(jobs.logger, "ERROR"):
            self.assertIn("broken", jobs.run("t", fail, wait=5)["error"])


class Downloads:
    """The download manager, as far as the tools use it."""

    def __init__(self):
        self.tasks, self.calls = [], []

    def get_tasks(self):
        return list(self.tasks)

    def _parse_iwara_url(self, url):
        kind = "user" if "/profile/" in url else "video" if "/video/" in url else ""
        return (kind, url.rsplit("/", 1)[-1]) if kind else None

    def preview_videos(self, videos, **options):
        self.calls.append(("videos", [v["id"] for v in videos], options))
        return {"n": len(videos)}

    def preview_listing(self, url, **options):
        self.calls.append(("listing", url, options))
        return {"error": "private profile"} if "bad" in url else {"n": 3}

    def stage_preview(self, preview, **_options):
        return preview if "error" in preview else {"batch_id": "b1", "total": preview["n"], "ready": preview["n"]}

    def confirm_staged(self, *, batch_id):
        self.calls.append(("confirm", batch_id))
        return {"queued": 2, "marked": 0}

    def discard_staged(self, *, task_ids):
        self.calls.append(("discard", task_ids))

    def add_url(self, url, **options):
        self.calls.append(("add_url", url))

    def _set(self, call, task_id, status):
        self.calls.append((call, task_id))
        next(t for t in self.tasks if t.task_id == task_id).status = status
        return True

    def retry_task(self, task_id):
        self._set("retry", task_id, TaskStatus.QUEUED_META)

    def restore_cancelled_task(self, task_id):
        self.calls.append(("restore", task_id))
        return False  # its last job is still stopping

    def cancel_task(self, task_id):
        return self._set("cancel", task_id, TaskStatus.CANCELLED)

    def _api_call(self, method, video_id):
        self.calls.append((method, video_id))
        return ({"id": video_id, "title": "Real title", "createdAt": "2026-01-01"}, "") if video_id != "gone000000" else (None, "404")


class ToolTests(Base):
    def setUp(self):
        super().setUp()
        self.manager = Downloads()
        for name in ("local_manager", "downloads_manager"):
            patch = mock.patch.object(host, name, lambda: self.manager)
            patch.start()
            self.addCleanup(patch.stop)

    def call(self, name, **arguments):
        ok, answer = registry.call(name, arguments)
        self.assertTrue(ok, answer)
        return answer

    def test_links_become_batches(self):
        answer = self.call("add_downloads", links=["https://www.iwara.tv/video/abcdef1234", "https://www.iwara.tv/profile/bob",
                                                   "https://www.iwara.tv/profile/bad"])["result"]
        self.assertEqual([b.get("queued") for b in answer["batches"]], [2, 2, None])
        self.assertIn("private profile", answer["batches"][2]["error"])
        self.assertEqual(self.manager.calls[0][:2], ("videos", ["abcdef1234"]))
        self.manager.calls.clear()
        waiting = self.call("add_downloads", links=["https://www.iwara.tv/video/abcdef1234"], start=False)["result"]
        self.assertEqual(waiting["batches"][0]["batch_id"], "b1")
        self.assertNotIn("confirm", [c[0] for c in self.manager.calls])
        self.assertFalse(registry.call("add_downloads", {"links": ["https://example.com/x"]})[0])
        self.assertFalse(registry.call("add_downloads", {"links": ["abcdef1234"], "rule_id": "nope"})[0])

    def test_queue_progress_and_retry(self):
        self.manager.tasks = [
            DownloadTask(url="", task_id="1", video_id="v1", title="One", status=TaskStatus.FAILED, error_msg="404"),
            DownloadTask(url="", task_id="2", video_id="v2", title="Two", status=TaskStatus.DOWNLOADING, total_bytes=200, downloaded_bytes=50),
            DownloadTask(url="", task_id="3", video_id="v3", title="Three", status=TaskStatus.CANCELLED)]
        answer = self.call("list_downloads", limit=1)
        self.assertEqual((answer["items"][0]["percent"], answer["next_offset"], answer["counts"]["failed"]), (25.0, 1, 1))
        self.assertEqual(self.call("list_downloads", status="failed")["items"][0]["error"], "404")
        answer = self.call("retry_downloads", task_ids=["1", "2", "3"])
        self.assertEqual((answer["retried"], answer["not_retried"]), (1, ["2", "3"]))
        self.assertEqual(self.manager.calls, [("retry", "1"), ("restore", "3")])

    def test_cancelling_leaves_the_waiting_list_alone(self):
        self.manager.tasks = [DownloadTask(url="", task_id="1", video_id="v1", status=TaskStatus.STAGED),
                              DownloadTask(url="", task_id="2", video_id="v2", status=TaskStatus.RESOLVING)]
        self.assertEqual(self.call("cancel_downloads", task_ids=["1"]), {"cancelled": 0})
        self.assertEqual(self.call("cancel_downloads", all_active=True), {"cancelled": 1})
        self.assertEqual(self.manager.calls, [("cancel", "2")])

    def test_a_job_stopped_while_a_list_is_read_queues_nothing(self):
        from app.mcp.tools import downloads

        old = DownloadTask(url="", task_id="old", video_id="v1", status=TaskStatus.STAGED)
        new = DownloadTask(url="", task_id="new", video_id="v2", status=TaskStatus.STAGED, batch_id="b1")
        self.manager.tasks = [old]

        def stage(_preview):
            old.batch_id = "b1"  # it waited already and joins the new batch
            self.manager.tasks.append(new)
            return {"batch_id": "b1", "total": 2, "ready": 2}

        self.manager.stage_preview = stage
        stops = iter((False, True))
        self.assertEqual(downloads.queue(self.manager, {"n": 3}, start=True, should_stop=lambda: next(stops))["queued"], 0)
        self.assertEqual(self.manager.calls, [("discard", ["new"])])
        self.manager.calls.clear()
        self.assertEqual(downloads.queue(self.manager, {"n": 3}, start=True, should_stop=lambda: True)["queued"], 0)
        self.assertEqual(self.manager.calls, [])

    def test_the_rules_filters_see_the_real_title(self):
        from app.mcp.tools import downloads

        rule = {"id": "r", "payload": {"title_include": "real"}}
        seen = []
        self.manager.preview_videos = lambda videos, **_o: seen.extend(dict(v) for v in videos) or {"n": len(videos)}
        with mock.patch.object(downloads, "pick_rule", lambda _m, _r: rule):
            answer = self.call("add_downloads", links=["abcdef1234", "gone000000"])["result"]
        self.assertEqual([(v["id"], v["title"], "_stats_known" in v) for v in seen], [("abcdef1234", "Real title", False)])
        self.assertEqual(answer["added_unchecked"], ["gone000000"])
        self.assertIn(("add_url", "https://www.iwara.tv/video/gone000000"), self.manager.calls)

    def test_a_list_goes_to_the_manager_that_checked_it(self):
        other = Downloads()

        def leave(*_args, **_options):
            self.manager = other  # the user connects to a NAS meanwhile
            return {"n": 1}

        first = self.manager
        first.preview_videos = leave
        self.call("add_downloads", links=["abcdef1234"])
        self.assertEqual((first.calls, other.calls), ([("confirm", "b1")], []))

    def test_searches_keep_the_content_rating(self):
        from app.core import asmr
        from app.mcp.tools import downloads
        from app.presentation import preferences

        asked = []

        def run(filters, *_args, **_options):
            asked.append(filters.rating)
            return SimpleNamespace(error="", videos=[], total=0, next_page=None)

        for rating, expected in (("general", "general"), ("all", "")):
            with mock.patch.object(downloads, "run_search", run), mock.patch.object(asmr, "enabled", return_value=True), \
                    mock.patch.object(preferences, "current_rating", return_value=rating), \
                    mock.patch.object(downloads, "_states", return_value={}):
                self.call("search_videos", query="x", site="asmr")
                self.call("search_videos", query="x")
            self.assertEqual(asked[-2:], [expected, expected])

    def test_sign_in_uses_what_is_saved_and_never_answers_with_it(self):
        from app.core import account

        with mock.patch.object(account, "is_logged_in", return_value=False), \
                mock.patch.object(account, "saved_credentials", return_value=("me", "hunter2")), \
                mock.patch.object(account, "restore_login", return_value=True) as restore:
            self.assertEqual(self.call("sign_in"), {"site": "iwara", "signed_in": True})
            restore.assert_called_once()
        with mock.patch.object(account, "login", return_value=(False, "bad hunter2")), \
                mock.patch("app.core.diagnostics._known_secrets", return_value=["hunter2"]):
            ok, answer = registry.call("sign_in", {"username": "me", "password": "hunter2"})
        self.assertFalse(ok)
        self.assertNotIn("hunter2", answer)
        self.assertFalse(registry.call("sign_in", {"username": "me"})[0])
        self.assertFalse(registry.call("sign_in", {"site": "asmr"})[0])  # no window here

    def test_refresh_and_download_what_is_new(self):
        from app.mcp.tools import subscriptions

        self.manager.subscriptions = SimpleNamespace(list_sources=lambda: [{"id": 4}])
        self.manager.subscription_videos = lambda ids: [{"id": i} for i in ids]
        summary = {"sources": 1, "new_video_ids": ["n1", "n2"], "errors": []}
        with mock.patch.object(subscriptions, "refresh_sources", return_value=summary) as refresh:
            answer = self.call("refresh_subscriptions", source_ids=[4], download_new=True)["result"]
            self.assertEqual((answer["new_videos"], answer["downloads"]["queued"]), (2, 2))
            self.assertTrue(refresh.call_args.kwargs["ignore_disabled"])
            self.assertFalse(registry.call("refresh_subscriptions", {"source_ids": [9]})[0])
            refresh.return_value = {"sources": 0, "new_video_ids": [], "errors": [], "busy": True}
            self.assertIn("already running", self.call("refresh_subscriptions")["error"])

    def test_scan_match_and_repair_a_folder(self):
        from app.core.repair import runs

        def rows(folder):
            return [{"path": f"{folder}/a.mp4", "status": "ready", "video_id": "a1", "target_path": "x"},
                    {"path": f"{folder}/b.mp4", "status": "not_found", "video_id": ""}]

        def match(_manager, items, **_options):
            return {"items": [items[0], {**items[1], "status": "ready", "video_id": "b1"}], "tried": 1, "matched": 1}

        def repair(_manager, items, **_options):
            return {"items": [{**i, "status": "completed"} for i in items], "renamed": len(items)}

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(runs, "scan", lambda _m, f, **_o: rows(f)), \
                mock.patch.object(runs, "match_unmatched", match), mock.patch.object(runs, "repair", repair):
            scan = self.call("scan_folder", folder=folder)["result"]
            self.assertEqual(scan["files"], 2)
            listed = self.call("list_scanned_files", scan_id=scan["scan_id"], state="not_found")
            self.assertEqual(listed["total"], 1)
            done = self.call("repair_files", scan_id=scan["scan_id"], auto_match=True)["result"]
            self.assertEqual((done["renamed"], done["matching"]["matched"]), (2, 1))
            self.assertIn("No file is ready", self.call("repair_files", scan_id=scan["scan_id"])["error"])
        self.assertFalse(registry.call("scan_folder", {"folder": os.path.abspath(os.sep)})[0])
        self.assertFalse(registry.call("list_scanned_files", {"scan_id": "old"})[0])


    def test_the_library_says_which_files_are_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "one.mp4")
            open(path, "wb").close()
            self.manager.get_history_records = lambda: [
                {"video_id": "v1", "title": "One", "file_path": path}, {"video_id": "v2", "title": "Two", "file_path": path + "x"}]
            self.manager.get_history_tags = lambda: {}
            answer = self.call("search_library")
            self.assertEqual({r["video_id"]: r["state"] for r in answer["items"]}, {"v1": "elsewhere", "v2": "missing"})
            app_config.download_dir, saved = folder, app_config.download_dir
            self.addCleanup(setattr, app_config, "download_dir", saved)
            self.assertEqual(self.call("search_library")["library"], {"records": 2, "present": 1, "elsewhere": 0, "missing": 1})
            self.assertEqual([r["video_id"] for r in self.call("search_library", state="missing")["items"]], ["v2"])
        self.assertNotIn("sync_library", tools.REGISTRY)  # it deletes records


class IssueTests(Base):
    REPORTS = [{"number": 7, "title": "Repair Center leaves NFO files behind", "state": "open", "url": "u7"}]

    def setUp(self):
        super().setUp()
        for target, value in ((mock.patch.object(issues, "recent_reports", side_effect=lambda: list(self.REPORTS)), "read"),
                              (mock.patch.object(issues, "_post", return_value="https://github.com/x/1"), "post"),
                              (mock.patch.object(host, "local_manager", return_value=SimpleNamespace(is_logged_in=False)), "m"),
                              (mock.patch("app.core.account.is_logged_in", return_value=False), "s")):
            setattr(self, value, target.start())
            self.addCleanup(target.stop)

    def report(self, title="Download list jumps to the top", **values):
        ok, answer = registry.call("report_bug", {"title": title, "what_happened": "It jumps", "steps": "Scroll", **values})
        self.assertTrue(ok, answer)
        return answer

    def test_only_a_draft_until_allowed(self):
        app_config.mcp_issue_reports = False
        answer = self.report(publish=True, log_lines=f"token {self.token} @someone")
        self.assertFalse(answer["published"])
        self.assertIn("issues/new", answer["link"])
        self.assertLessEqual(len(answer["link"]), issues.LINK_LIMIT)
        self.assertNotIn(self.token, answer["body"])
        self.assertNotIn(" @someone", answer["body"])
        self.post.assert_not_called()

    def test_similar_ones_come_first_and_the_same_is_never_sent_twice(self):
        app_config.mcp_issue_reports = True
        alike = self.report("NFO files left behind by the Repair Center", publish=True)
        self.assertEqual((alike["published"], alike["similar"][0]["number"]), (False, 7))
        self.assertTrue(self.report("NFO files left behind by the Repair Center", publish=True, not_a_duplicate=True)["published"])
        self.assertIn("already_reported", self.report("nfo files LEFT behind by the repair center", publish=True))
        self.assertEqual(self.post.call_count, 1)

    def test_turned_off_while_it_waits(self):
        for name in ("mcp_issue_reports", "mcp_enabled"):
            app_config.mcp_enabled = app_config.mcp_issue_reports = True

            def look():
                setattr(app_config, name, False)
                return []

            self.read.side_effect = look
            self.assertFalse(self.report(publish=True)["published"])
        self.post.assert_not_called()

    def test_a_few_a_day(self):
        app_config.mcp_issue_reports = True
        access.save("reports", [{"time": int(time.time()), "key": str(i), "url": ""} for i in range(issues.PER_DAY)])
        self.assertFalse(registry.call("report_bug", {"title": "Another fault here", "what_happened": "x", "steps": "y", "publish": True})[0])
        self.post.assert_not_called()


class DesktopTests(Base):
    def setUp(self):
        super().setUp()
        import socket

        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]
        app_config.mcp_port = self.port
        self.addCleanup(desktop.stop)

    def ask(self, method="POST", path="/mcp", body=b'{"jsonrpc":"2.0","id":1,"method":"ping"}', **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request(method, path, body, {"Authorization": f"Bearer {self.token}", **headers})
            answer = connection.getresponse()
            return answer.status, answer.read()
        finally:
            connection.close()

    def test_listens_only_while_on_and_only_to_this_computer(self):
        self.assertTrue(desktop.sync())
        self.assertEqual(desktop._server.server_address[0], "127.0.0.1")
        self.assertEqual(self.ask()[0], 200)
        self.assertEqual(self.ask(Origin="https://evil.example")[0], 403)
        self.assertEqual(self.ask(Host="evil.example")[0], 403)
        self.assertEqual(self.ask(path="/other")[0], 404)
        self.assertEqual(self.ask(Authorization="Bearer x")[0], 401)
        self.assertEqual(self.ask("GET", body=None)[0], 405)
        self.assertEqual(self.ask(body=b"x", **{"Content-Length": str(protocol.MAX_BODY + 1)})[0], 413)
        app_config.mcp_enabled = False
        self.assertTrue(desktop.sync())
        self.assertFalse(desktop.running())
        with self.assertRaises(OSError):
            self.ask()

    def test_a_taken_port_is_told(self):
        import socket

        with socket.socket() as other:
            other.bind(("127.0.0.1", self.port))
            other.listen()
            with self.assertLogs(desktop.logger, "WARNING"):
                self.assertFalse(desktop.sync())
        self.assertIn(str(self.port), desktop.error())
        self.assertTrue(desktop.sync())
        self.assertEqual(desktop.error(), "")


if __name__ == "__main__":
    unittest.main()
