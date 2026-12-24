"""The page of one waiting batch: what is ticked, and what confirming does with it (a fake manager, no window)."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.core.download.staging import STAGE_HERE, STAGE_PICKED, STAGE_READY, STAGE_SKIP, STAGE_UNAVAILABLE
from app.core.models import DownloadTask, TaskStatus
from app.core.remote.client import NotAvailable, RemoteError
from app.i18n import pinned_language
from app.presentation.downloads.staging import picked_notice
from app.ui import layout, routes
from app.ui.components import task_row
from app.ui.icons import AppIcon
from app.ui.pages.downloads import page as downloads_page
from app.ui.pages.downloads import waiting as page
from app.ui.services.downloads import DownloadService
from app.ui.stores.waiting import WaitingStore


def staged(video_id: str, verdict: str = STAGE_READY, batch: str = "b1", **fields) -> DownloadTask:
    return DownloadTask(task_id=f"t-{video_id}", url="", video_id=video_id, title=video_id, status=TaskStatus.STAGED,
                        batch_id=batch, batch_label="Ann", rule_id="r1", stage_verdict=verdict, stage_reason=verdict, **fields)


class Manager:
    def __init__(self):
        self.tasks = [staged("ready"), staged("stopped", STAGE_SKIP), staged("here", STAGE_HERE),
                      staged("private", STAGE_UNAVAILABLE), staged("other", batch="b2"),
                      DownloadTask(task_id="t-running", url="", video_id="running", status=TaskStatus.DOWNLOADING, batch_id="b1")]
        self.calls: list[tuple] = []

    def get_tasks(self):
        return self.tasks

    def confirm_staged(self, *, batch_id="", task_ids=None):
        self.calls.append(("confirm", batch_id, task_ids))
        return {"queued": len(task_ids), "marked": 0, "dropped": 0}

    def discard_staged(self, *, batch_id=""):
        self.calls.append(("discard", batch_id))
        return 2

    def restage(self, rule_id, *, batch_id=""):
        self.calls.append(("restage", rule_id, batch_id))
        for task in self.tasks:
            if task.batch_id == batch_id:
                task.rule_id = rule_id
                task.stage_verdict = STAGE_READY if task.stage_verdict == STAGE_SKIP else task.stage_verdict
        return 1


class Case(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.manager = Manager()
        self.jobs: list = []
        self.shell = SimpleNamespace(
            page=SimpleNamespace(run_task=lambda job, *args: self.jobs.append(job(*args))), open=Mock(),
            navigator=Mock(), refresh_badges=AsyncMock(), audio=SimpleNamespace(now=SimpleNamespace(work_key="")),
            state=SimpleNamespace(staged_downloads=4, language="en", layout=SimpleNamespace(width_class=layout.WIDTH_COMPACT)))
        self.shell.downloads = DownloadService(self.shell, manager=self.manager)
        self.store = WaitingStore(self.shell, "b1")

    @property
    def picked(self) -> list[str]:
        return sorted(task_id.removeprefix("t-") for task_id in self.store.state.picked)


class StoreTests(Case):
    async def test_what_would_download_is_ticked_and_the_rest_can_be(self):
        await self.store.load()
        self.assertEqual([task.video_id for task in self.store.state.tasks], ["ready", "stopped", "here", "private"])
        self.assertIsNot(self.store.state.tasks[0], self.manager.tasks[0])  # a copy: a change to it shows
        self.assertEqual(self.picked, ["ready"])
        self.store.tick_shown(True)
        self.assertEqual(self.picked, ["ready", "stopped"])  # not what is here, nor what the site does not give
        self.assertEqual(self.store.groups(), {STAGE_READY: 1, STAGE_SKIP: 2, STAGE_UNAVAILABLE: 1})
        self.store.set_group(STAGE_SKIP)
        self.assertEqual([task.video_id for task in self.store.shown()], ["stopped", "here"])
        self.store.tick_shown(False)
        self.assertEqual(self.picked, ["ready"])  # what does not show stays as it was

    async def test_reading_the_list_again_keeps_the_ticks(self):
        await self.store.load()
        self.store.toggle("t-ready")
        self.store.toggle("t-stopped")
        self.manager.tasks += [staged("new"), staged("let-through", STAGE_PICKED)]
        await self.store.load()
        self.assertEqual(self.picked, ["let-through", "new", "stopped"])
        self.store.set_group(STAGE_UNAVAILABLE)
        self.manager.tasks = [task for task in self.manager.tasks if task.video_id not in ("private", "stopped")]
        await self.store.load()
        self.assertEqual((self.picked, self.store.state.group), (["let-through", "new"], ""))  # the group is gone

    async def test_confirming_downloads_the_ticked_ones_and_drops_the_rest(self):
        await self.store.load()
        self.store.toggle("t-ready")
        self.assertIsNone(await self.store.confirm())  # nothing ticked: nothing is dropped either
        self.assertEqual(self.manager.calls, [])
        self.store.toggle("t-stopped")
        self.assertEqual(await self.store.confirm(), {"queued": 1, "marked": 0, "dropped": 2})
        self.assertEqual(self.manager.calls, [("confirm", "b1", ["t-stopped"]), ("discard", "b1")])

    async def test_another_rule_ticks_what_it_lets_through(self):
        await self.store.load()
        await self.store.set_rule("r1")  # the one it has
        self.assertEqual(self.manager.calls, [])
        self.store.toggle("t-ready")
        await self.store.set_rule("r2")
        self.assertEqual((self.manager.calls, self.store.rule_id), ([("restage", "r2", "b1")], "r2"))
        self.assertEqual(self.picked, ["ready", "stopped"])

    async def test_a_nas_that_does_not_answer_changes_nothing(self):
        await self.store.load()
        self.manager.confirm_staged = Mock(side_effect=RemoteError("away"))
        self.assertIsNone(await self.store.confirm())
        self.assertEqual((self.store.state.error, self.store.state.busy, self.picked), ("away", False, ["ready"]))
        self.manager.get_tasks = Mock(side_effect=RemoteError("still away"))
        await self.store.load()
        self.assertEqual((self.store.state.error, len(self.store.state.tasks)), ("still away", 4))
        self.manager.get_tasks = Manager().get_tasks
        await self.store.load()
        self.assertEqual(self.store.state.error, "")

    def test_the_notice_tells_what_did_not_go_in(self):
        with pinned_language("en"):
            self.assertEqual(picked_notice({"queued": 2, "marked": 0, "dropped": 3}, 2)[0], "success")
            kind, _title, content = picked_notice({"queued": 1, "marked": 0, "dropped": 3}, 2)
        self.assertEqual(kind, "warning")
        self.assertIn("1 did not go into the queue", content)


class PageTests(Case):
    def setUp(self):
        super().setUp()
        self.notice = self.enterContext(patch.object(page, "notice"))
        for name, stand_in in (("use_shell", lambda: self.shell), ("subscribe", lambda *_a: None), ("Cover", Mock()),
                               ("PageFrame", lambda **parts: SimpleNamespace(**parts)),
                               ("palette_for", lambda _page: Mock()), ("VideoRow", lambda *args, **_k: args)):
            self.enterContext(patch.object(page, name, stand_in))
        self.enterContext(patch.object(ft, "use_state", lambda _new: (self.store, None)))
        self.enterContext(patch.object(ft, "use_effect", lambda *_a: None))
        self.enterContext(pinned_language("en"))
        self.shell.downloads.rule_choices = lambda: [("r1", "One"), ("r2", "Two")]

    def draw(self):
        frame = page.WaitingPage.__wrapped__("b1")
        return frame.title, frame.body

    async def test_the_page_from_loading_to_the_end(self):
        self.assertIsInstance(self.draw()[1].content, ft.ProgressRing)
        await self.store.load()
        title, body = self.draw()
        self.assertEqual(title, "Ann")
        rows, foot = body.controls
        self.assertEqual([row[1].video_id for row in rows.controls[1:]], ["ready", "stopped", "here", "private"])
        discard, confirm = foot.controls
        self.assertEqual((confirm.content, confirm.disabled), ("Confirm 1", False))
        confirm.on_click(None)
        await self.jobs.pop()
        self.assertEqual(self.manager.calls, [("confirm", "b1", ["t-ready"]), ("discard", "b1")])
        self.assertEqual(self.notice.call_args.args[1], "success")
        self.shell.navigator.go_root.assert_called_once_with("downloads")
        self.shell.refresh_badges.assert_awaited_once()
        self.store.toggle("t-ready")
        self.assertTrue(self.draw()[1].controls[1].controls[1].disabled)
        discard.on_click(None)
        await self.jobs.pop()
        self.assertEqual(self.manager.calls[-1], ("discard", "b1"))
        self.manager.tasks = []
        await self.store.load()
        self.assertEqual(self.draw()[0], "Waiting list")  # handled meanwhile: it says so

    async def test_only_what_can_download_has_a_box(self):
        await self.store.load()
        for task, tick in zip(self.store.state.tasks, (True, True, False, False), strict=True):
            row = page._VideoRow.__wrapped__(self.store, task, False, False, True, Mock(), "en")
            self.assertEqual(isinstance(row.content.controls[0].content, ft.Checkbox), tick, task.video_id)
            self.assertEqual(row.on_click is not None, tick, task.video_id)

    def test_it_has_its_own_address(self):
        path = routes.waiting("b1")
        self.assertEqual((path, routes.waiting("")), ("/downloads/waiting/b1", "/downloads"))
        with patch.object(downloads_page, "use_shell", return_value=self.shell), \
                patch.object(downloads_page, "WaitingPage") as shown:
            downloads_page.DownloadsPage.__wrapped__("downloads", path)
        shown.assert_called_once_with("b1", key="b1")


class NoticeTests(Case):
    async def test_what_was_just_added_is_one_tap_away(self):
        self.shell.state.destination = "search"
        with patch("app.ui.services.downloads.notice") as shown:
            await self.shell.downloads.stage_job(dict)  # (the manager answers a batch without any videos)
            self.assertEqual(shown.call_args.args[1], "error")
            self.manager.stage_preview = lambda _preview, **_k: {
                "batch_id": "b1", "label": "Ann", "staged": 3, "in_list": 0, "total": 3, "ready": 3, "skip": 0, "unavailable": 0}
            await self.shell.downloads.stage_job(dict)
        shown.call_args.kwargs["on_action"]()
        self.shell.open.assert_called_once_with("/downloads/waiting/b1")


class TaskListTests(Case):
    async def test_a_skipped_task_can_be_downloaded_all_the_same(self):
        task = DownloadTask(task_id="t", url="", video_id="v", status=TaskStatus.SKIPPED)
        button = task_row._primary_action(self.shell, task)
        self.assertEqual(button.icon, AppIcon.DOWNLOAD)
        self.manager.download_anyway = Mock(return_value=True)
        button.on_click(None)
        await self.jobs.pop()
        self.manager.download_anyway.assert_called_once_with("t")
        self.manager.download_anyway.side_effect = NotAvailable("download_anyway is not available")  # an older NAS
        with patch("app.ui.services.downloads.notice") as shown:
            await self.shell.downloads.download_anyway("t")
        self.assertEqual(shown.call_args.args[1], "warning")


if __name__ == "__main__":
    unittest.main()
