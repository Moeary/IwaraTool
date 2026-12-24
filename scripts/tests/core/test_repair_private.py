"""Files of a video the site no longer shows (made private, removed): the repair center goes by what this
device holds about it, its history row or a subscription's."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app.config import app_config
from app.core.download.manager import DownloadManager
from app.core.download.task_metadata import subscription_item_from_video
from app.core.history import DownloadHistory
from app.core.subscription.store import SubscriptionStore

VIDEO, OTHER = "7rntP6twy92J0R", "Zz9yX8wV7uT6sR"
TITLE = "Midnight Dance Rehearsal"
REFUSED = "HTTP 403: errors.privateVideo"
OPTIONS = {"filename_template": "{YYYY-MM-DD}_{title}_{id}", "rename": True, "add_to_history": True,
           "download_thumbnail": False, "collect_nfo": False}
WITH_ID = {
    "default": f"2024-05-06_{TITLE}_{VIDEO}.mp4",
    "browser": f"Iwara - {TITLE} [{VIDEO}] [Source].mp4",
    "labelled": f"{TITLE} Iwara ID {VIDEO}.mp4",
}


class PrivateVideoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.multiple(type(app_config), download_dir=tmp.name, aria2_rpc_enabled=False))
        self.manager = mgr = DownloadManager()
        self.addCleanup(mgr.shutdown, wait=True)
        mgr._watchdog_stop.set()
        mgr.history = DownloadHistory(str(self.root / "history.db"))
        mgr.subscriptions = SubscriptionStore(str(self.root / "subscriptions.db"))
        mgr.create_worker_api_client = Mock(side_effect=RuntimeError("one client is enough here"))
        self.online: dict[str, dict] = {}
        mgr._api_call = self.api

    def api(self, method, *args, **_kwargs):
        if method == "get_videos_by_query":
            return [], ""
        self.assertEqual(method, "get_video_info")
        found = self.online.get(args[0])
        return (found, "") if found else (None, REFUSED)

    def subscribe(self) -> None:
        source = self.manager.subscriptions.add_source("user", "maker", title="maker")
        self.manager.subscriptions.upsert_items(source, [subscription_item_from_video({
            "id": VIDEO, "title": TITLE, "private": True, "createdAt": "2024-05-06T12:00:00.000Z",
            "user": {"username": "maker", "name": "Maker"}, "numLikes": 7, "numViews": 90,
            "tags": [{"id": "dance"}, {"id": "mmd"}]})])

    def scan(self, name: str) -> dict:
        folder = Path(tempfile.mkdtemp(dir=self.root))
        (folder / name).write_bytes(b"video")
        item, = self.manager.scan_repair_folder(str(folder), filename_template=OPTIONS["filename_template"])
        return item

    def repair(self, item: dict) -> dict:
        items = self.manager.preview_repair_files([item], options=OPTIONS)
        return self.manager.repair_folder_files(items, options=OPTIONS)["items"][0]

    def test_a_subscribed_video_is_found_by_the_id_in_its_name(self):
        self.subscribe()
        for case, name in WITH_ID.items():
            with self.subTest(case=case):
                item = self.scan(name)
                self.assertEqual((item["status"], item["video_id"], item["title"]), ("ready", VIDEO, TITLE))
                self.assertIn(REFUSED, item["message"])  # it says that the site was no help

    def test_so_it_is_by_an_id_entered_by_hand(self):
        self.subscribe()
        item = self.scan("clip.mp4")
        self.assertEqual(item["status"], "not_found")
        fixed, = self.manager.resolve_repair_item([item], item["path"], VIDEO, options=OPTIONS)
        self.assertEqual((fixed["status"], fixed["title"], fixed["author"]), ("ready", TITLE, "maker"))

    def test_the_record_it_gets_is_complete(self):
        self.subscribe()
        done = self.repair(self.scan(WITH_ID["browser"]))
        self.assertEqual(done["status"], "completed", done["message"])
        record = self.manager.history.get_record(VIDEO, include_raw=True)
        self.assertEqual((record["title"], record["author"], record["published_at"][:10], record["likes"]),
                         (TITLE, "maker", "2024-05-06", 7))
        self.assertTrue(record["source_url"].endswith(f"/video/{VIDEO}"))
        self.assertEqual(json.loads(record["tags_json"]), ["dance", "mmd"])
        self.assertTrue(Path(record["file_path"]).is_file())
        item, = self.manager.subscriptions.get_items_by_video_ids([VIDEO])
        self.assertTrue(item["download_state"])  # still marked as unavailable beside "Downloaded"

    def test_a_moved_file_goes_by_its_history_row(self):
        self.manager.history.upsert_downloaded({
            "video_id": VIDEO, "title": TITLE, "author": "maker", "tags_json": '["dance"]',
            "raw_json": '{"id": "kept"}', "file_path": str(self.root / "gone.mp4")})
        done = self.repair(self.scan(WITH_ID["default"]))
        self.assertEqual(done["status"], "completed", done["message"])
        record = self.manager.history.get_record(VIDEO, include_raw=True)
        self.assertEqual((record["title"], record["tags_json"], record["raw_json"]),
                         (TITLE, '["dance"]', '{"id": "kept"}'))
        self.assertTrue(Path(record["file_path"]).is_file())

    def test_an_id_known_nowhere_stays_unknown(self):
        self.subscribe()
        item = self.scan(f"2024-05-06_Something Else Entirely_{OTHER}.mp4")
        self.assertEqual(item["status"], "not_found")
        fixed, = self.manager.resolve_repair_item([item], item["path"], OTHER, options=OPTIONS)
        self.assertEqual((fixed["status"], fixed["video_id"]), ("not_found", ""))
        self.assertIn(REFUSED, fixed["message"])

    def test_another_videos_row_does_not_lend_its_title(self):
        """The file's own row names another video than the file does, and the site shows neither."""
        folder = Path(tempfile.mkdtemp(dir=self.root))
        file = folder / f"Something Iwara ID {OTHER}.mp4"
        file.write_bytes(b"video")
        self.manager.history.upsert_downloaded({
            "video_id": VIDEO, "title": TITLE, "author": "maker", "slug": "midnight", "file_path": str(file)})
        item, = self.manager.scan_repair_folder(str(folder), filename_template=OPTIONS["filename_template"])
        self.assertEqual((item["status"], item["video_id"]), ("not_found", OTHER))

    def test_the_sites_own_details_come_first(self):
        self.subscribe()
        self.online[VIDEO] = {"id": VIDEO, "title": "Renamed Since", "createdAt": "2024-05-06T12:00:00.000Z",
                              "user": {"username": "maker", "name": "Maker"}}
        item = self.scan(WITH_ID["default"])
        self.assertEqual((item["status"], item["title"]), ("ready", "Renamed Since"))
        self.assertNotIn(REFUSED, item["message"])


if __name__ == "__main__":
    unittest.main()
