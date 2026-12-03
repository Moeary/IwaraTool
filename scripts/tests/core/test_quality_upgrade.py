"""Downloading a recorded video again at a higher quality (issue #41)."""

import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from app.config import AppConfig
from app.core.download.manager import DownloadManager
from app.core.download.quality_upgrade import can_upgrade, quality_rank
from app.core.history import DownloadHistory
from app.core.models import DownloadTask, TaskStatus
from app.core.subscription.store import SubscriptionStore


class QualityRankTests(unittest.TestCase):
    def test_ranks(self):
        self.assertGreater(quality_rank("Source"), quality_rank("540"))
        self.assertGreater(quality_rank("540"), quality_rank("360"))
        self.assertEqual(quality_rank(""), -1)
        self.assertTrue(can_upgrade("360"))
        self.assertFalse(can_upgrade("source"))
        self.assertFalse(can_upgrade(""))  # unknown: not offered in bulk


class QualityUpgradeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="iwaratool-upgrade-")
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.mgr = DownloadManager()
        self.addCleanup(self.mgr.shutdown, wait=False)
        self.mgr._try_activate = lambda: None
        self.mgr._schedule_task_persist = lambda: None
        self.mgr.history = DownloadHistory(os.path.join(self._tmp, "history.db"))
        self.mgr.subscriptions = SubscriptionStore(os.path.join(self._tmp, "subscriptions.db"))
        self.files = {}
        for video_id, quality in (("lowVideo01", "360"), ("bestVideo02", "Source"), ("unknownVid03", "")):
            path = os.path.join(self._tmp, "author", f"{video_id}.mp4")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as stream:
                stream.write(b"old")
            self.files[video_id] = path
            self.mgr.history.upsert_downloaded({"video_id": video_id, "title": video_id, "file_path": path,
                                                "quality": quality})

    def test_only_lower_qualities_are_offered_and_queued(self):
        self.assertEqual(self.mgr.upgradable_ids(), ["lowVideo01"])
        summary = self.mgr.upgrade_quality(["lowVideo01", "bestVideo02", "unknownVid03", "missing0004"])
        self.assertEqual(summary, {"queued": 1, "best": 2, "missing": 1, "busy": 0})
        task = self.mgr.get_task(self.mgr._task_id_by_video_id["lowvideo01"])
        self.assertEqual((task.replace_path, task.replace_quality), (self.files["lowVideo01"], "360"))
        # A chosen record of unknown quality may be tried; a running task is left alone.
        self.assertEqual(self.mgr.upgrade_quality(["unknownVid03"], force=True)["queued"], 1)
        self.assertEqual(self.mgr.upgrade_quality(["lowVideo01"])["busy"], 1)

    def test_a_finished_task_of_the_video_gives_way(self):
        old = DownloadTask("old-task", "", "lowVideo01", status=TaskStatus.COMPLETED)
        with self.mgr._lock:
            self.mgr._tasks[old.task_id] = old
            self.mgr._task_id_by_video_id["lowvideo01"] = old.task_id
            self.mgr._mark_terminal_locked(old)
        self.assertEqual(self.mgr.upgrade_quality(["lowVideo01"])["queued"], 1)
        self.assertIsNone(self.mgr.get_task("old-task"))

    def test_nothing_better_keeps_the_file_and_better_downloads_over_it(self):
        self.mgr.upgrade_quality(["lowVideo01"])
        task = self.mgr.get_task(self.mgr._task_id_by_video_id["lowvideo01"])
        meta = {"title": "t", "author": "a", "username": "a", "published_at": "", "likes": 0, "views": 0,
                "comments": 0, "duration": 0, "slug": "", "rating": ""}
        with patch.object(self.mgr, "_fetch_task_video_info", return_value={"id": "lowVideo01"}), \
                patch.object(self.mgr, "_store_task_metadata", return_value=meta), \
                patch.object(self.mgr, "_resolve_download_url", return_value=("https://x/360", "360")), \
                patch.object(self.mgr, "_start_downloading") as start:
            self.mgr._resolve_task_impl(task.task_id)
        start.assert_not_called()
        self.assertEqual(task.status, TaskStatus.COMPLETED)
        self.assertEqual(task.quality, "360")
        with open(self.files["lowVideo01"], "rb") as stream:
            self.assertEqual(stream.read(), b"old")

        self.mgr.upgrade_quality(["lowVideo01"])
        task = self.mgr.get_task(self.mgr._task_id_by_video_id["lowvideo01"])
        with patch.object(AppConfig, "skip_existing_files", True), \
                patch.object(self.mgr, "_fetch_task_video_info", return_value={"id": "lowVideo01"}), \
                patch.object(self.mgr, "_store_task_metadata", return_value=meta), \
                patch.object(self.mgr, "_task_passes_filters", return_value=False) as filters, \
                patch.object(self.mgr, "_resolve_download_url", return_value=("https://x/src", "Source")), \
                patch.object(self.mgr, "_start_downloading") as start:
            self.mgr._resolve_task_impl(task.task_id)
        filters.assert_not_called()  # the rule's filters do not apply to an upgrade
        start.assert_called_once_with(task.task_id)
        self.assertEqual((task.file_path, task.quality), (self.files["lowVideo01"], "Source"))

    def test_a_file_of_unknown_quality_is_only_replaced_by_the_source_file(self):
        self.mgr.upgrade_quality(["unknownVid03"], force=True)
        task = self.mgr.get_task(self.mgr._task_id_by_video_id["unknownvid03"])
        self.assertTrue(self.mgr._upgrade_not_better(task, "540"))
        self.assertFalse(self.mgr._upgrade_not_better(task, "Source"))

    def test_finishing_an_upgrade_keeps_the_record_and_only_changes_the_quality(self):
        self.mgr.history.upsert_downloaded({"video_id": "lowVideo01", "title": "kept", "file_path": self.files["lowVideo01"],
                                            "thumbnail_path": "/covers/low.jpg", "quality": "360"})
        before = self.mgr.history.get_record("lowVideo01")
        for offered in ("360", "Source"):  # nothing better, then a real upgrade
            self.mgr.upgrade_quality(["lowVideo01"])
            task = self.mgr.get_task(self.mgr._task_id_by_video_id["lowvideo01"])
            task.file_path, task.quality, task.title, task.thumbnail_path = self.files["lowVideo01"], offered, "new", ""
            self.mgr._complete_task(task.task_id)
            record = self.mgr.history.get_record("lowVideo01")
            self.assertEqual((record["thumbnail_path"], record["title"], record["downloaded_at"]),
                             ("/covers/low.jpg", "kept", before["downloaded_at"]))
            self.assertEqual(record["quality"], offered)

    def test_a_record_renamed_during_the_upgrade_keeps_its_quality(self):
        self.mgr.upgrade_quality(["lowVideo01"])
        task = self.mgr.get_task(self.mgr._task_id_by_video_id["lowvideo01"])
        renamed = os.path.join(self._tmp, "author", "renamed.mp4")
        os.rename(self.files["lowVideo01"], renamed)
        self.mgr.history.update_file_paths("lowVideo01", file_path=renamed)
        task.file_path, task.quality = self.files["lowVideo01"], "Source"
        self.mgr._complete_task(task.task_id)
        self.assertEqual(self.mgr.history.get_record("lowVideo01")["quality"], "360")

    def _downloaded_upgrade(self):
        self.mgr.upgrade_quality(["lowVideo01"])
        task = self.mgr.get_task(self.mgr._task_id_by_video_id["lowvideo01"])
        temp = self.files["lowVideo01"] + "_temp"
        with open(temp, "wb") as stream:
            stream.write(b"new")
        return task, temp

    def test_a_file_moved_by_the_repair_center_during_the_upgrade_is_not_replaced(self):
        task, temp = self._downloaded_upgrade()
        a, b = self.files["lowVideo01"], os.path.join(self._tmp, "moved", "lowVideo01.mp4")
        os.makedirs(os.path.dirname(b))
        os.rename(a, b)  # the repair center moves the old video and points its record at B
        self.mgr.history.update_file_paths("lowVideo01", file_path=b)
        with open(a, "wb") as stream:  # and another file takes A
            stream.write(b"someone else")
        self.assertFalse(self.mgr._finalize_temp_file(task.task_id, temp_path=temp, final_path=a))
        with open(a, "rb") as stream:
            self.assertEqual(stream.read(), b"someone else")
        with open(b, "rb") as stream:
            self.assertEqual(stream.read(), b"old")
        kept = [n for n in os.listdir(os.path.dirname(a)) if n.startswith("lowVideo01 (")]
        self.assertEqual(len(kept), 1)  # the new download is kept, out of the "_temp" name a retry clears
        with open(os.path.join(os.path.dirname(a), kept[0]), "rb") as stream:
            self.assertEqual(stream.read(), b"new")
        self.assertFalse(os.path.exists(temp))
        record = self.mgr.history.get_record("lowVideo01")
        self.assertEqual((record["file_path"], record["quality"]), (b, "360"))
        self.assertEqual(task.status, TaskStatus.FAILED)
        self.assertIn(kept[0], task.error_msg)
        # A retry upgrades the file where the library has it now.
        self.assertTrue(self.mgr._retarget_upgrade(task.task_id))
        self.assertEqual((task.replace_path, task.file_path, task.replace_quality), (b, b, "360"))

    def test_an_untouched_file_is_replaced(self):
        task, temp = self._downloaded_upgrade()
        self.assertTrue(self.mgr._finalize_temp_file(task.task_id, temp_path=temp, final_path=self.files["lowVideo01"]))
        with open(self.files["lowVideo01"], "rb") as stream:
            self.assertEqual(stream.read(), b"new")
        self.assertFalse(os.path.exists(temp))

    def test_a_library_rename_waits_until_the_upgrade_has_swapped_the_file(self):
        import threading

        task, temp = self._downloaded_upgrade()
        task.quality = "Source"
        check = self.mgr._upgrade_target_moved
        renamer: list[threading.Thread] = []

        def check_then_rename(*args):
            moved = check(*args)
            # The library renames the file between the check and the swap.
            thread = threading.Thread(target=self.mgr.rename_history_file, args=("lowVideo01", "renamed"))
            thread.start()
            thread.join(0.3)
            self.assertTrue(thread.is_alive())  # held back by the shared lock
            renamer.append(thread)
            return moved

        with patch.object(self.mgr, "_upgrade_target_moved", side_effect=check_then_rename):
            self.assertTrue(self.mgr._finalize_temp_file(task.task_id, temp_path=temp, final_path=self.files["lowVideo01"]))
        renamer[0].join(5)
        renamed = os.path.join(self._tmp, "author", "renamed.mp4")
        with open(renamed, "rb") as stream:  # the rename then carried the upgraded file along
            self.assertEqual(stream.read(), b"new")
        record = self.mgr.history.get_record("lowVideo01")
        self.assertEqual((record["file_path"], record["quality"]), (renamed, "Source"))  # quality written before the rename

    def test_a_retry_without_the_librarys_file_is_refused_and_the_kept_copy_never_overwrites(self):
        task, temp = self._downloaded_upgrade()
        os.remove(self.files["lowVideo01"])
        self.assertFalse(self.mgr._retarget_upgrade(task.task_id))
        with self.mgr._lock:
            task.status = TaskStatus.FAILED
        self.mgr._retry_claimed_task(task.task_id, "t", task.file_path)
        self.assertEqual(task.status, TaskStatus.FAILED)
        self.assertEqual(task.error_msg, self.mgr._upgrade_target_lost_text())  # the row says why
        self.assertTrue(os.path.exists(temp))  # and the finished download was not cleared
        stem = os.path.splitext(self.files["lowVideo01"])[0]
        with open(f"{stem} (upgrade).mp4", "wb") as stream:
            stream.write(b"taken")
        kept = self.mgr._keep_upgrade_download(task.task_id, temp, self.files["lowVideo01"])
        self.assertNotEqual(kept, f"{stem} (upgrade).mp4")
        with open(f"{stem} (upgrade).mp4", "rb") as stream:
            self.assertEqual(stream.read(), b"taken")
        with open(kept, "rb") as stream:
            self.assertEqual(stream.read(), b"new")


if __name__ == "__main__":
    unittest.main()
