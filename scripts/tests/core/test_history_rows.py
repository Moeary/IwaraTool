"""The history's rows: files in folders of their owner's, rows written in place of others, a deleted database."""
import os
import tempfile
import unittest

from app.config import app_config
from app.core.asmr.subtitle_choices import SubtitleChoice, SubtitleChoices
from app.core.history import DownloadHistory
from app.core.play_history import PlayHistory
from app.core.time_marks import TimeMarks
from app.presentation.history.record_state import compute_record_state


class HistoryRowTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.db = os.path.join(self.folder, "history.db")
        self.history = DownloadHistory(self.db)

    def file(self, *parts: str) -> str:
        path = os.path.join(self.folder, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as stream:
            stream.write(b"x")
        return path

    def test_a_file_in_its_owners_folder_is_neither_moved_nor_cleaned_away(self):
        kept, outside, gone = self.file("mine", "a.mp3"), self.file("mine", "b.mp3"), os.path.join(self.folder, "no.mp3")
        self.history.import_records([
            {"video_id": "asmr-1-1", "file_path": kept, "storage": "linked"},
            {"video_id": "asmr-1-2", "file_path": outside},
            {"video_id": "asmr-1-3", "file_path": gone, "storage": "linked"}])
        states = {key: compute_record_state(row)[1] for key, row in
                  self.history.get_records(["asmr-1-1", "asmr-1-2", "asmr-1-3"]).items()}
        self.assertEqual(states, {"asmr-1-1": "ok", "asmr-1-2": "moved", "asmr-1-3": "moved"})
        counts = self.history.sync_with_download_folder(os.path.join(self.folder, "downloads"))
        self.assertEqual(counts, {"kept": 1, "removed": 2, "missing": 1, "outside": 1})
        self.assertEqual(self.history.all_ids(), ["asmr-1-1"])
        self.history.update_file_paths("asmr-1-1", file_path=outside)
        self.assertEqual(self.history.get_record("asmr-1-1")["storage"], "linked")

    def test_a_row_takes_the_place_of_another_with_what_was_kept_for_it(self):
        marks, choices = TimeMarks(PlayHistory(self.db)), SubtitleChoices(PlayHistory(self.db))
        self.history.import_records([
            {"video_id": "asmr-7-900", "title": "old", "downloaded_at": "2026-01-02 03:04:05", "watched_at": "2026-02-03"},
            {"video_id": "asmr-8-900", "title": "another work"}])
        for work in ("7", "8"):
            marks.add(f"asmr-{work}-900", 5_000, "here")
            choices.save(f"asmr-{work}-900", SubtitleChoice("900", 250))
        row = {**self.history.get_record("asmr-7-900", include_raw=True), "video_id": "asmr-7-41", "native_id": "",
               "title": "new", "storage": "linked"}
        self.history.replace_records([("asmr-7-900", row)])
        self.assertIsNone(self.history.get_record("asmr-7-900"))
        fresh = self.history.get_record("asmr-7-41")
        self.assertEqual((fresh["title"], fresh["downloaded_at"], fresh["watched_at"], fresh["storage"], fresh["native_id"]),
                         ("new", "2026-01-02 03:04:05", "2026-02-03", "linked", "7-41"))
        self.assertEqual([mark.note for mark in marks.of(["asmr-7-41"])], ["here"])
        self.assertEqual(choices.get("asmr-7-41"), SubtitleChoice("41", 250))
        self.assertEqual(choices.get("asmr-8-900"), SubtitleChoice("900", 250))  # the same number of another work
        self.assertEqual(len(marks.of(["asmr-8-900"])), 1)

    def test_the_table_comes_back_when_the_database_is_deleted(self):
        self.history.add_downloaded("abc")
        self.assertTrue(self.history.is_downloaded("abc"))
        for name in os.listdir(self.folder):
            if name.startswith("history.db"):
                os.remove(os.path.join(self.folder, name))
        self.assertFalse(self.history.is_downloaded("abc"))
        self.assertEqual(self.history.list_records(), [])
        self.history.upsert_downloaded({"video_id": "def", "title": "t", "likes": None})
        self.assertIsNone(self.history.get_record("def")["likes"])

    def test_many_rows_are_read_and_removed_in_parts(self):
        ids = [f"video{index}" for index in range(1203)]
        self.assertEqual(self.history.import_records([{"video_id": key} for key in ids]), len(ids))
        self.assertEqual(len(self.history.get_records(ids)), len(ids))
        self.assertEqual(self.history.set_watched(ids), len(ids))
        self.assertEqual(self.history.remove_many(ids[:-1]), len(ids) - 1)
        self.assertEqual(self.history.all_ids(), ids[-1:])


class DownloadFolderTests(unittest.TestCase):
    def test_a_download_still_has_to_lie_in_the_download_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.mp4")
            open(path, "wb").close()
            before, app_config.download_dir = app_config.download_dir, folder
            try:
                self.assertEqual(compute_record_state({"file_path": path})[1], "ok")
                app_config.download_dir = os.path.join(folder, "other")
                self.assertEqual(compute_record_state({"file_path": path})[1], "moved")
            finally:
                app_config.download_dir = before


if __name__ == "__main__":
    unittest.main()
