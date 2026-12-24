"""Picking from a batch that waits: what can be ticked, and that a ticked video really downloads."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app.config import app_config
from app.core.download import staging
from app.core.download.listing_preview import HAVE_FILE, HAVE_HISTORY, HAVE_QUEUED, HAVE_REMOTE
from app.core.download.manager import DownloadManager
from app.core.download.staging import STAGE_HERE, STAGE_PICKED, STAGE_READY, STAGE_SKIP, STAGE_UNAVAILABLE, stage_verdict
from app.core.history import DownloadHistory
from app.core.models import TaskStatus
from app.core.remote import protocol
from app.core.rules import default_rule_payload


def post(video_id: str, likes: int, **fields) -> dict:
    return {"id": video_id, "title": f"Title {video_id}", "numLikes": likes, "numViews": 10, "createdAt": "2026-01-02T00:00:00Z",
            "user": {"username": "ann", "name": "Ann"}, "tags": [], "thumbnail": 3,
            "file": {"id": f"file-{video_id}", "duration": 60}, "fileUrl": f"https://files.example/file/{video_id}?hash=x", **fields}


POSTS = [post("liked", 5000), post("quiet", 10), post("private", 5000, private=True, fileUrl="")]


class WaitingListTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.multiple(type(app_config), download_dir=folder.name, aria2_rpc_enabled=False,
                                         skip_existing_files=True))
        self.manager = DownloadManager()
        self.addCleanup(self.manager.shutdown, wait=True)
        self.manager._watchdog_stop.set()
        self.manager.history = DownloadHistory(str(Path(folder.name) / "test.db"))
        self.manager._try_activate = Mock()
        self.manager._queue_resolved_download = Mock()
        self.manager._resolve_download_url = Mock(return_value=("https://files.example/a.mp4", "Source"))
        self.manager._normalize_rule_id = lambda rule_id: rule_id or "popular"
        self.rules = {"popular": {**default_rule_payload(), "filter_enabled": True, "filter_min_likes_enabled": True,
                                  "filter_min_likes": 3000}, "all": default_rule_payload()}
        self.manager._rule_payload_for_id = lambda rule_id: self.rules[rule_id]
        self.manager._fetch_task_video_info = lambda task, _task_id: next(p for p in POSTS if p["id"] == task.video_id)

    def stage(self) -> str:
        preview = self.manager.preview_videos(POSTS, rule_id="popular", label="Ann")
        return self.manager.stage_preview(preview)["batch_id"]

    def tasks(self) -> dict:
        return {task.video_id: task for task in self.manager.get_tasks()}

    def verdicts(self) -> dict[str, str]:
        return {key: task.stage_verdict for key, task in self.tasks().items() if task.status == TaskStatus.STAGED}

    def test_a_ticked_video_downloads_although_its_rule_stops_it(self):
        batch = self.stage()
        self.assertEqual(self.verdicts(), {"liked": STAGE_READY, "quiet": STAGE_SKIP, "private": STAGE_UNAVAILABLE})
        quiet = self.tasks()["quiet"]
        result = self.manager.confirm_staged(task_ids=[quiet.task_id])
        self.assertEqual((result["queued"], quiet.status, quiet.stage_verdict), (1, TaskStatus.QUEUED_META, STAGE_PICKED))
        self.assertEqual(self.manager.staged_counts(batch), {"total": 2, "ready": 1, "skip": 0, "unavailable": 1})
        self.manager._resolve_task_impl(quiet.task_id)  # its rule is looked at once more there
        self.assertNotEqual(quiet.status, TaskStatus.SKIPPED)
        self.manager._queue_resolved_download.assert_called_once()

    def test_a_whole_batch_leaves_out_what_the_rule_stops(self):
        batch = self.stage()
        result = self.manager.confirm_staged(batch_id=batch)
        self.assertEqual(result, {"queued": 1, "marked": 0, "dropped": 2})
        self.assertEqual(list(self.tasks()), ["liked"])

    def test_a_video_its_rule_stopped_later_can_be_let_through(self):
        self.manager.enqueue_video_ids(["quiet"], rule_id="popular")
        task = self.tasks()["quiet"]
        self.assertFalse(self.manager.download_anyway(task.task_id))  # it still waits for its turn
        self.manager._queued_meta_ids.clear()
        self.manager._resolve_task_impl(task.task_id)
        self.assertEqual(task.status, TaskStatus.SKIPPED)
        self.manager._queue_resolved_download.assert_not_called()
        self.assertTrue(self.manager.download_anyway(task.task_id))
        self.assertEqual((task.status, task.error_msg), (TaskStatus.QUEUED_META, ""))
        self.manager._resolve_task_impl(task.task_id)
        self.manager._queue_resolved_download.assert_called_once()
        self.assertIn("download_anyway", protocol.MANAGER_METHODS)

    def test_another_rule_checks_the_batch_again(self):
        batch = self.stage()
        self.manager.restage("all", batch_id=batch)
        self.assertEqual(self.verdicts(), {"liked": STAGE_READY, "quiet": STAGE_READY, "private": STAGE_UNAVAILABLE})
        found, = self.manager.staged_batches()
        self.assertEqual((found["rule_id"], found["ready"], found["skip"], found["unavailable"]), ("all", 2, 0, 1))

    def test_a_waiting_video_has_its_cover(self):
        self.stage()
        self.assertEqual(self.tasks()["liked"].thumbnail_url, "https://files.example/image/original/file-liked/thumbnail-03.jpg")

    def test_what_the_queue_would_leave_out_cannot_be_ticked(self):
        def verdict(have: str) -> str:
            return stage_verdict({"have": have, "have_detail": "x"})[0]

        self.assertEqual([verdict(have) for have in (HAVE_FILE, HAVE_REMOTE, HAVE_QUEUED, HAVE_HISTORY)],
                         [STAGE_HERE, STAGE_SKIP, STAGE_HERE, STAGE_SKIP])  # (downloads go to this device)
        with patch.object(staging, "remote_mode_enabled", return_value=True):
            self.assertEqual(verdict(HAVE_REMOTE), STAGE_HERE)
        with patch.multiple(type(app_config), skip_existing_files=False):  # the same video may be here twice
            self.assertEqual([verdict(have) for have in (HAVE_FILE, HAVE_REMOTE, HAVE_QUEUED)],
                             [STAGE_SKIP, STAGE_SKIP, STAGE_HERE])


if __name__ == "__main__":
    unittest.main()
