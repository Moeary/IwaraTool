"""The library's file checks come from one listing per folder."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from app.core import nfo
from app.core.folder_listing import FolderListing
from app.presentation.history import snapshot


class FolderListingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.addCleanup(self.tmp.cleanup)

    def touch(self, name: str, text: str = "") -> str:
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_answers_like_the_file_system(self):
        video = self.touch("a/v1.mp4", "xx")
        os.makedirs(os.path.join(self.root, "a", "folder.mp4"))
        listing = FolderListing()
        self.assertTrue(listing.isfile(video))
        self.assertFalse(listing.isfile(os.path.join(self.root, "a", "gone.mp4")))
        self.assertFalse(listing.isfile(os.path.join(self.root, "a", "folder.mp4")))  # a folder is not a file
        self.assertFalse(listing.isfile(os.path.join(self.root, "missing", "v.mp4")))
        self.assertFalse(listing.isfile(""))
        self.assertEqual(listing.stat(video).st_size, 2)
        self.assertIsNone(listing.stat(os.path.join(self.root, "a", "gone.mp4")))

    def test_lists_each_folder_once(self):
        paths = [self.touch(f"a/v{i}.mp4") for i in range(20)]
        listing = FolderListing()
        with mock.patch("app.core.folder_listing.os.scandir", wraps=os.scandir) as scandir, \
                mock.patch("app.core.folder_listing.os.path.isfile", wraps=os.path.isfile) as isfile:
            self.assertTrue(all(listing.isfile(path) for path in paths))
            self.assertFalse(listing.isfile(os.path.join(self.root, "a", "other.mp4")))
        self.assertEqual(scandir.call_count, 1)
        self.assertEqual(isfile.call_count, 0)

    def test_snapshot_reads_states_and_nfo_through_the_listing(self):
        video = self.touch("lib/abc.mp4")
        self.touch("lib/abc.nfo", "<movie><title>T</title><tag>dance</tag></movie>")
        gone = os.path.join(self.root, "lib", "gone.mp4")

        class Manager:
            def get_history_records(self):
                return [{"video_id": "abc", "file_path": video}, {"video_id": "gone", "file_path": gone}]

            def get_history_tags(self):
                return {}

        with mock.patch("app.presentation.history.record_state.app_config") as config:
            config.download_dir = self.root
            records, states, tags, infos = snapshot.read(Manager())
        self.assertEqual(states["abc"][1], "ok")
        self.assertEqual(states["gone"][1], "moved")
        self.assertEqual(tags["abc"], ("dance",))
        self.assertEqual(infos["abc"].title, "T")

    def test_nfo_cache_matches_with_or_without_a_listing(self):
        video = self.touch("n/v.mp4")
        self.touch("n/v.nfo", "<movie><title>Same</title></movie>")
        first = nfo.nfo_for_video(video)
        with mock.patch.object(nfo, "read_nfo", side_effect=AssertionError("parsed again")):
            self.assertIs(nfo.nfo_for_video(video, FolderListing()), first)


if __name__ == "__main__":
    unittest.main()
