"""The second search for files a repair scan could not match (core/repair/unmatched.py)."""

from __future__ import annotations

import os
import tempfile
import unittest

from app.core import site as sites
from app.core.repair import runs, unmatched
from app.core.repair.scanning import RepairScanningMixin


def _video(video_id, title, seconds, author="maker", site="tv"):
    return {"id": video_id, "title": title, "file": {"duration": seconds}, "user": {"username": author},
            "createdAt": "2024-01-01T00:00:00Z", "_only": site}


class Manager(RepairScanningMixin):
    def __init__(self, videos):
        self.videos, self.queries = videos, []

    def _repair_scan_api(self, _clients):
        return self._api_call

    def _api_call(self, method, *args, **kwargs):
        if method == "search_page":
            self.queries.append((sites.current_site(), args[1]["query"]))
            words = args[1]["query"].casefold()
            rows = [v for v in self.videos if v["_only"] == sites.current_site() and v["title"].casefold() in words]
            return [dict(v) for v in rows], len(rows), False, ""
        if method == "get_video_info":
            return next((dict(v) for v in self.videos if v["id"] == args[0]), None), ""
        raise AssertionError(method)

    def _resolve_repair_one(self, previous, path, video_id, link_site, options, *, api_call=None, video_info=None):
        return {**previous, "video_id": video_id, "site": link_site, "status": "ready", "choices": []}

    def preview_repair_files(self, items, *, options):
        return items


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def item(self, name, **values):
        path = os.path.join(self.folder.name, name)
        open(path, "wb").close()
        return {"path": path, "status": "not_found", "video_id": "", **values}

    def match(self, manager, items, seconds):
        return unmatched.match_unmatched(manager, items, options={}, length_of=lambda _p: seconds)

    def test_a_part_of_the_name_needs_the_same_length(self):
        videos = [_video("aaaaaaaa01", "Conqueror", 200), _video("aaaaaaaa02", "Conqueror", 95)]
        found = self.match(Manager(videos), [self.item("Some Person - Conqueror.mp4")], 95.3)
        self.assertEqual((found["matched"], found["items"][0]["video_id"]), (1, "aaaaaaaa02"))
        self.assertEqual(found["items"][0]["source"], "auto-length")
        for seconds in (0, 400):
            found = self.match(Manager(videos), [self.item("Some Person - Conqueror.mp4")], seconds)
            self.assertEqual((found["matched"], found["undecided"]), (0, 1), seconds)
            self.assertEqual({c["video_id"] for c in found["items"][0]["choices"]}, {"aaaaaaaa01", "aaaaaaaa02"})

    def test_a_length_the_search_did_not_give_is_asked_for(self):
        for details, matched in ((60, 1), (200, 0)):
            video = _video("aaaaaaaa04", "Very Long Dance Title", details)
            manager = Manager([video])
            search = manager._api_call

            def without_length(method, *args, **kwargs):
                answer = search(method, *args, **kwargs)
                return ([{**v, "file": {}} for v in answer[0]], *answer[1:]) if method == "search_page" else answer

            manager._api_call = without_length
            found = self.match(manager, [self.item("Very Long Dance Title.mp4")], 60)
            self.assertEqual(found["matched"], matched, details)

    def test_the_other_site_is_searched_too(self):
        found = self.match(Manager([_video("aaaaaaaa03", "Very Long Dance Title", 60, site="ai")]),
                           [self.item("Very Long Dance Title.mp4")], 60)
        self.assertEqual((found["matched"], found["items"][0]["site"]), (1, "ai"))

    def test_a_common_part_is_not_settled_by_length(self):
        videos = [_video(f"bbbbbbbb{i:02d}", "Ganyu", 60 + i * 10) for i in range(10)]
        found = self.match(Manager(videos), [self.item("[Ganyu] Unknown Work.mp4")], 60)
        self.assertEqual(found["matched"], 0)

    def test_identified_and_finished_files_are_left_alone(self):
        items = [self.item("a.mp4", status="ready", video_id="aaaaaaaa01"),
                 self.item("b.mp4", status="failed", video_id="aaaaaaaa09")]
        manager = Manager([])
        found = self.match(manager, items, 0)
        self.assertEqual((found["tried"], found["items"], manager.queries), (0, items, []))


class BusyTests(unittest.TestCase):
    def test_one_repair_at_a_time(self):
        class Slow:
            def repair_folder_files(self, items, *, options, progress_callback):
                with self.test.assertRaises(runs.RepairBusy):
                    runs.repair(self, [], options={})
                return {"items": []}

        manager = Slow()
        manager.test = self
        runs.repair(manager, [], options={})
        self.assertTrue(runs._repairing.acquire(blocking=False))
        runs._repairing.release()


if __name__ == "__main__":
    unittest.main()
