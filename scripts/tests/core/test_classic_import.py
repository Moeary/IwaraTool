"""Importing the data of v1.2 or earlier (the Classic build; core/classic_import.py)."""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app.core import backup, classic_import


def _classic(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.ini").write_text("[General]\ndownload_dir = /x\npreferred_quality=Source\nauth_token = secret\n", encoding="utf-8")
    (folder / "rules.json").write_text("[]", encoding="utf-8")
    return folder


class ClassicImportTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_found_automatically_on_macos(self):
        _classic(self.root / "Library" / "Application Support" / "IwaraTool")
        self.assertTrue(classic_import.classic_data_dir(platform="darwin", home=self.root))
        new = self.root / "IwaraTool-v1.3.1"
        new.mkdir()
        self.assertEqual(classic_import.classic_data_dir(platform="win32", home=self.root, program_dir=new), "")

    def test_found_beside_the_program_on_windows(self):
        new = self.root / "IwaraTool-v1.3.1"
        own = _classic(new / "data")
        older = _classic(self.root / "IwaraTool-v1.2.2" / "data")
        old = _classic(self.root / "IwaraTool-v1.2.3" / "data")
        os.utime(older / "config.ini", (1, 1))
        found = classic_import.classic_data_dir(platform="win32", program_dir=new, own=str(own))
        self.assertEqual(found, str(old))  # the newest other copy, never this one

    def test_found_one_level_into_an_iwara_folder(self):
        new = self.root / "IwaraTool-v1.3.1"
        new.mkdir()
        nested = _classic(self.root / "IwaraTool_v1.2.3_win" / "IwaraTool" / "data")
        _classic(self.root / "unrelated" / "app" / "data")
        os.utime(nested / "config.ini", (1, 1))
        self.assertEqual(classic_import.classic_data_dir(platform="linux", program_dir=new), str(nested))

    def test_another_programs_data_folder_is_not_taken_for_iwaratool(self):
        new = self.root / "IwaraTool-v1.3.1"
        new.mkdir()
        other = self.root / "OtherApp" / "data"
        other.mkdir(parents=True)
        (other / "config.ini").write_text("[General]\nlanguage=en\n", encoding="utf-8")
        self.assertEqual(classic_import.classic_data_dir(platform="win32", program_dir=new), "")
        with closing(sqlite3.connect(other / "history.db")) as conn, conn:
            conn.execute("CREATE TABLE downloaded (video_id TEXT)")  # an old copy that never saved the setting
        self.assertEqual(classic_import.classic_data_dir(platform="win32", program_dir=new), str(other))

    def test_the_packaged_program_folder_comes_from_its_data_folder(self):
        # sys.argv[0] points into the bundled Python app; the data folder sits beside the executable.
        own = _classic(self.root / "IwaraTool-v1.3.2" / "data")
        old = _classic(self.root / "IwaraTool-v1.2.3" / "data")
        self.assertEqual(classic_import.classic_data_dir(platform="win32", own=str(own)), str(old))

    def test_looks_unused_until_something_is_downloaded_or_subscribed(self):
        data = self.root / "data"
        data.mkdir()
        self.assertTrue(classic_import.looks_unused(str(data)))
        with closing(sqlite3.connect(data / "history.db")) as conn, conn:
            conn.execute("CREATE TABLE downloaded (video_id TEXT)")
            conn.execute("CREATE TABLE sources (id INTEGER)")
        self.assertTrue(classic_import.looks_unused(str(data)))
        with closing(sqlite3.connect(data / "history.db")) as conn, conn:
            conn.execute("INSERT INTO sources VALUES (1)")
        self.assertFalse(classic_import.looks_unused(str(data)))

    def test_not_found_without_settings(self):
        (self.root / "Library" / "Application Support" / "IwaraTool").mkdir(parents=True)
        self.assertEqual(classic_import.classic_data_dir(platform="darwin", home=self.root), "")

    def test_picked_program_folder_or_data_folder(self):
        data = _classic(self.root / "IwaraTool" / "data")
        self.assertEqual(classic_import.find_data_dir(str(self.root / "IwaraTool")), str(data))
        self.assertEqual(classic_import.find_data_dir(str(data)), str(data))
        self.assertEqual(classic_import.find_data_dir(str(self.root)), "")
        self.assertEqual(classic_import.find_data_dir(""), "")

    def test_stages_a_restore_without_credentials(self):
        source = _classic(self.root / "classic")
        target = self.root / "flet"
        target.mkdir()
        staged = classic_import.stage_import(str(source), str(target))
        self.assertIn("config.ini", staged)
        self.assertTrue(backup.has_pending_restore(str(target)))
        applied = backup.apply_pending_restore(str(target))
        self.assertIn("rules.json", applied)
        config = (target / "config.ini").read_text(encoding="utf-8")
        self.assertIn("download_dir", config)
        self.assertNotIn("secret", config)

    def test_an_import_that_fails_half_way_leaves_nothing_to_apply(self):
        source, target = _classic(self.root / "classic"), self.root / "flet"
        target.mkdir()
        copy = shutil.copyfileobj

        def full(read, write, *length):  # (packing the older data goes to another folder, and has room)
            if str(target) in str(getattr(write, "name", "")):
                raise OSError("No space left on device")
            copy(read, write, *length)

        with patch.object(shutil, "copyfileobj", full):
            with self.assertRaisesRegex(backup.BackupError, "No space left"):
                classic_import.stage_import(str(source), str(target))
        self.assertEqual([entry.name for entry in target.iterdir()], [backup.LOCK_NAME])
        (source / "history.db").write_bytes(b"SQLite format 3\0" + b"cut off" * 9)
        with self.assertRaises((backup.BackupError, sqlite3.DatabaseError)):
            classic_import.stage_import(str(source), str(target))
        self.assertEqual(backup.apply_pending_restore(str(target)), [])

    def test_refuses_its_own_folder_and_non_data_folders(self):
        source = _classic(self.root / "same")
        with self.assertRaises(ValueError):
            classic_import.stage_import(str(source), os.path.join(str(source), "."))
        with self.assertRaises(ValueError):
            classic_import.stage_import(str(self.root), str(self.root / "flet"))


if __name__ == "__main__":
    unittest.main()
