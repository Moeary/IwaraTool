"""A work's video files shown with their picture."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from app.core.asmr.models import AUDIO, FOLDER, OTHER, Node, Work
from app.presentation.history import asmr_works
from app.ui import routes
from app.ui.pages.detail import asmr_watch

FILM = Node(AUDIO, "02 Session.mp4", ("Main",), "2", stream_url="https://x/2")
OTHER_FILM = Node(OTHER, "making of.mkv", (), "9", stream_url="https://x/9")
NODES = (Node(FOLDER, "Main", children=(Node(AUDIO, "01 Welcome.mp3", ("Main",), "1", stream_url="https://x/1"), FILM)), OTHER_FILM)
WORK = Work(7, "Tea House", code="RJ000007")


class WatchTests(unittest.TestCase):
    def test_what_has_a_picture(self):
        named = lambda name: asmr_watch.has_picture(Node(AUDIO, name))  # noqa: E731
        self.assertTrue(named("a.MP4") and named("b.avi") and asmr_watch.has_picture(OTHER_FILM))
        self.assertFalse(named("a.mp3") or asmr_watch.has_picture(Node(FOLDER, "clips.mp4")))

    def test_the_history_gets_the_track_as_the_audio_player_would_give_it(self):
        self.assertEqual(asmr_watch.part_of(WORK, NODES, FILM), ("asmr-7-2", "02 Session", 1, 2))
        self.assertEqual(asmr_watch.part_of(WORK, NODES, OTHER_FILM)[:3], ("asmr-7-9", "making of.mkv", 0))

    def test_a_downloaded_file_needs_no_site(self):
        files = [{"video_id": f"asmr-7-{number}", "path": path, "title": path.rsplit("/", 1)[-1]}
                 for number, path in ((1, "Main/01 Welcome.mp3"), (2, "Main/02 Session.mp4"))]
        record = {"video_id": "asmr-7", "native_id": "7", "title": "Tea House", asmr_works.FILES: files}
        states = {"asmr-7-2": ("", "ok", "", True)}
        shell = SimpleNamespace(library=SimpleNamespace(record={"asmr-7": record}.get, states=states))
        work, nodes = asmr_watch.downloaded(shell, "asmr-7-2")
        self.assertEqual((work.key, [node.title for node in nodes if asmr_watch.has_picture(node)]), ("asmr-7", ["02 Session.mp4"]))
        self.assertIsNone(asmr_watch.downloaded(shell, "asmr-7-9"))  # the work's, but not downloaded
        self.assertIsNone(asmr_watch.downloaded(shell, "asmr-8-2"))
        states["asmr-7-2"] = ("", "moved", "", False)
        self.assertIsNone(asmr_watch.downloaded(shell, "asmr-7-2"))

    def test_its_page_lies_under_the_files_key(self):
        opened = []
        asmr_watch.watch(SimpleNamespace(open=opened.append), "asmr-7-2")
        self.assertEqual(routes.parse(opened[0]).parts, ("video", "asmr-7-2", "watch"))


if __name__ == "__main__":
    unittest.main()
