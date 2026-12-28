"""A restore that is interrupted or fails: the data is the one or the other, never some of both."""
from __future__ import annotations

import errno
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from app import bootstrap
from app.core import backup

ROOT = Path(__file__).resolve().parents[3]


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def _make_db(path, rows):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE downloaded (video_id TEXT PRIMARY KEY)")
    conn.executemany("INSERT INTO downloaded VALUES (?)", [(r,) for r in rows])
    conn.commit()
    conn.close()


def _rows(path):
    conn = sqlite3.connect(path)
    try:
        return sorted(r[0] for r in conn.execute("SELECT video_id FROM downloaded"))
    finally:
        conn.close()


class FailedRestoreTests(unittest.TestCase):
    """A restore that fails, at whatever step, leaves nothing that a later start would take for a whole one."""

    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.source, self.data = (os.path.join(self.root, name) for name in ("source", "data"))
        for folder, connections, row, tasks in ((self.source, 5, "old", '["backup"]'), (self.data, 1, "new", '["now"]')):
            os.makedirs(folder)
            _write(os.path.join(folder, "config.ini"), f"[General]\nauth_token={row}\nmax_concurrent={connections}\n")
            _make_db(os.path.join(folder, "history.db"), [f"{row}{number:05d}" for number in range(3000)])
            _write(os.path.join(folder, "tasks.json"), tasks)
        self.archive = os.path.join(self.root, "b.zip")
        backup.create_backup(self.source, self.archive)
        self.before = self.contents()

    def contents(self):
        found = {}
        for name in ("config.ini", "history.db", "tasks.json"):
            with open(os.path.join(self.data, name), "rb") as fh:
                found[name] = fh.read()
        return found

    def folders(self):
        return sorted(name for name in os.listdir(self.data) if os.path.isdir(os.path.join(self.data, name)))

    def assert_restored(self):
        self.assertEqual(_rows(os.path.join(self.data, "history.db"))[0], "old00000")
        with open(os.path.join(self.data, "config.ini"), encoding="utf-8") as fh:
            self.assertEqual(fh.read().split(), ["[General]", "auth_token=new", "max_concurrent=5"])
        self.assertEqual(self.contents()["tasks.json"], b'["backup"]')

    def members(self, **changed):
        with zipfile.ZipFile(self.archive) as archive:
            return {name: archive.read(name) for name in archive.namelist()} | changed

    def pack(self, members):
        path = os.path.join(self.root, "changed.zip")
        with zipfile.ZipFile(path, "w") as archive:
            for name, content in members.items():
                archive.writestr(name, content)
        return path

    @staticmethod
    def full_after(size):
        """``shutil.copyfileobj`` on a disk with room for ``size`` bytes of each file."""
        def copy(source, target, *_length):
            head = source.read(size)
            target.write(head)
            if len(head) == size:
                raise OSError(errno.ENOSPC, "No space left on device")
        return patch.object(shutil, "copyfileobj", copy)

    def test_a_full_disk_while_unpacking(self):
        for size in (1, 60, 20_000):  # in the first file, in the first or the second, in the database
            with self.subTest(size=size), self.full_after(size):
                with self.assertRaisesRegex(backup.BackupError, "No space left"):
                    backup.stage_restore(self.archive, self.data)
                self.assertFalse(backup.has_pending_restore(self.data))
                self.assertEqual((self.folders(), backup.apply_pending_restore(self.data)), ([], []))
                self.assertEqual(self.contents(), self.before)

    def test_a_failure_keeps_the_restore_staged_before(self):
        backup.stage_restore(self.archive, self.data)
        with self.full_after(20_000), self.assertRaises(backup.BackupError):
            backup.stage_restore(self.archive, self.data)
        self.assertEqual(self.folders(), [backup.PENDING_DIR_NAME])
        backup.stage_restore(self.archive, self.data)  # and a good one takes its place
        self.assertEqual(self.folders(), [backup.PENDING_DIR_NAME])
        backup.apply_pending_restore(self.data)
        self.assert_restored()

    def test_the_app_ends_while_it_unpacks(self):
        with patch.object(shutil, "rmtree"), self.full_after(20_000), self.assertRaises(backup.BackupError):
            backup.stage_restore(self.archive, self.data)  # nothing gets to tidy up
        self.assertEqual(self.folders(), ["restore_staging"])
        self.assertEqual(backup.apply_pending_restore(self.data), [])
        self.assertEqual((self.folders(), self.contents()), ([], self.before))

    def test_a_damaged_database_is_refused(self):
        database = self.members()["history.db"]
        middle = database[:8192] + b"\xff" * 4096 + database[12288:]
        for content in (database[:20_000], middle, b"", b"not a database, but text" * 9):
            with self.subTest(size=len(content)):
                with self.assertRaisesRegex(backup.BackupError, "history.db"):
                    backup.stage_restore(self.pack(self.members(**{"history.db": content})), self.data)
                self.assertEqual(self.folders(), [])

    def test_a_damaged_archive_is_refused(self):
        path = self.pack(self.members())  # stored, not packed
        with open(path, "rb") as fh:
            content = fh.read()
        with open(path, "wb") as fh:
            fh.write(content.replace(b'["backup"]', b'["bXckup"]'))
        with self.assertRaises(backup.BackupError):
            backup.stage_restore(path, self.data)
        self.assertEqual((self.folders(), self.contents()), ([], self.before))

    def test_what_an_older_version_left_half_done_is_dropped(self):
        whole = {name: content for name, content in self.members().items() if name != backup.MANIFEST_NAME}
        cut = whole["history.db"][:20_000]
        for left in ({"config.ini": whole["config.ini"], "history.db": cut}, {**whole, "tasks.json": b'["back'}):
            with self.subTest(left=list(left)):
                self.leave(left)
                with self.assertRaises(backup.DamagedRestore):
                    backup.apply_pending_restore(self.data)
                self.assertEqual((self.folders(), self.contents()), ([], self.before))
        self.leave(whole)  # staged by v1.6.7, applied after the update
        self.assertCountEqual(backup.apply_pending_restore(self.data), whole)
        self.assert_restored()

    def leave(self, files):
        folder = os.path.join(self.data, backup.PENDING_DIR_NAME)
        os.makedirs(folder)
        for name, content in files.items():
            with open(os.path.join(folder, name), "wb") as fh:
                fh.write(content)

    def test_a_file_that_cannot_be_swapped_takes_the_others_back(self):
        backup.stage_restore(self.archive, self.data)
        _write(os.path.join(self.data, "history.db-wal"), "live")
        replace, blocked = os.replace, os.path.join(self.data, "tasks.json")

        def refuse(source, target):
            if blocked in (source, target):
                raise PermissionError("in use")
            replace(source, target)

        with patch.object(os, "replace", refuse), self.assertRaises(PermissionError):
            backup.apply_pending_restore(self.data)
        self.assertEqual(self.contents(), self.before)
        self.assertTrue(os.path.exists(os.path.join(self.data, "history.db-wal")))
        self.assertEqual(self.folders(), [backup.PENDING_DIR_NAME])
        self.assertCountEqual(backup.apply_pending_restore(self.data), self.before)  # the next start gets it done
        self.assert_restored()

    def test_applying_needs_no_room_for_a_second_database(self):
        backup.stage_restore(self.archive, self.data)
        with patch.object(shutil, "copy2", side_effect=OSError(errno.ENOSPC, "full")), self.full_after(1):
            backup.apply_pending_restore(self.data)
        self.assert_restored()

    def test_a_login_in_the_archive_is_never_staged(self):
        path = self.pack(self.members(**{"config.ini": b"[General]\nauth_token=theirs\nmax_concurrent=5\n"}))
        backup.stage_restore(path, self.data)
        with open(os.path.join(self.data, backup.PENDING_DIR_NAME, "config.ini"), encoding="utf-8") as fh:
            self.assertNotIn("theirs", fh.read())
        backup.apply_pending_restore(self.data)
        self.assert_restored()

    def test_one_that_can_be_neither_finished_nor_undone_goes_on_at_the_next_start(self):
        backup.stage_restore(self.archive, self.data)
        replace, settings = os.replace, os.path.join(self.data, "config.ini")

        def refuse(source, target):
            if "tasks.json" in source or source == settings and target.endswith(os.path.join(backup.APPLYING_DIR_NAME, "config.ini")):
                raise PermissionError("in use")
            replace(source, target)

        with patch.object(os, "replace", refuse), patch.object(backup.time, "sleep"), \
                patch("app.paths.app_data_dir", return_value=self.data):
            for _start in range(2):
                with self.assertRaisesRegex(backup.UnfinishedRestore, "in use"):
                    bootstrap.restore_pending_backup()
        self.assertIsNone(bootstrap.take_restore_failure())
        self.assertEqual(backup.apply_pending_restore(self.data), ["tasks.json"])  # the second start got to it
        self.assert_restored()
        self.assertEqual(self.kept(), self.before)

    def test_the_app_ends_between_two_files(self):
        replace = os.replace
        for moves in range(6):  # config.ini, history.db and tasks.json: out, then in
            with self.subTest(moves=moves):
                self.setUp()
                backup.stage_restore(self.archive, self.data)
                done = []

                def ends(source, target):
                    if not source.endswith(".new"):
                        if len(done) == moves:
                            raise SystemExit
                        done.append(target)
                    replace(source, target)

                with patch.object(os, "replace", ends), self.assertRaises(SystemExit):
                    backup.apply_pending_restore(self.data)
                backup.apply_pending_restore(self.data)
                self.assert_restored()
                self.assertEqual(self.kept(), self.before)

    def kept(self):
        """The files from before, which one folder has to hold (a database's -wal says nothing without it)."""
        self.assertEqual(self.folders(), [backup.SAFETY_DIR_NAME])
        root = os.path.join(self.data, backup.SAFETY_DIR_NAME)
        folder, = os.listdir(root)
        found = {}
        for name in os.listdir(os.path.join(root, folder)):
            with open(os.path.join(root, folder, name), "rb") as fh:
                found[name] = fh.read()
        return found

    def test_the_app_ends_between_a_database_and_its_wal(self):
        backup.stage_restore(self.archive, self.data)
        _write(os.path.join(self.data, "history.db-wal"), "live")
        replace = os.replace

        def ends(source, target):
            if source == os.path.join(self.data, "history.db"):
                raise SystemExit
            replace(source, target)

        with patch.object(os, "replace", ends), self.assertRaises(SystemExit):
            backup.apply_pending_restore(self.data)
        backup.apply_pending_restore(self.data)
        self.assert_restored()
        self.assertEqual(self.kept(), self.before | {"history.db-wal": b"live"})

    def test_the_newer_of_two_restores_counts_wherever_the_app_ended(self):
        rename = os.rename
        newer = self.pack(self.members(**{"tasks.json": b'["newer"]'}))
        for ending in ("restore_pending", "restore_staging"):
            with self.subTest(ending=ending):
                self.setUp()
                backup.stage_restore(self.archive, self.data)

                def ends(source, target):
                    if source.endswith(ending):
                        raise SystemExit
                    rename(source, target)

                with patch.object(os, "rename", ends), self.assertRaises(SystemExit):
                    backup.stage_restore(newer, self.data)
                self.assertTrue(backup.has_pending_restore(self.data))
                backup.apply_pending_restore(self.data)
                self.assertEqual(self.contents()["tasks.json"], b'["newer"]')
                self.assertEqual(backup.apply_pending_restore(self.data), [])

    def test_a_replaced_restore_that_cannot_be_deleted_never_returns(self):
        backup.stage_restore(self.archive, self.data)
        with patch.object(shutil, "rmtree"):  # (it gives up without a word)
            backup.stage_restore(self.pack(self.members(**{"tasks.json": b'["newer"]'})), self.data)
            backup.apply_pending_restore(self.data)
        self.assertIn(backup.REPLACED_DIR_NAME, self.folders())
        for _start in range(2):
            self.assertEqual(backup.apply_pending_restore(self.data), [])
        self.assertEqual(self.folders(), [backup.SAFETY_DIR_NAME])  # and goes once it can
        self.assertEqual(self.contents()["tasks.json"], b'["newer"]')

    def test_files_that_cannot_be_looked_at_are_not_taken_for_swapped(self):
        backup.stage_restore(self.archive, self.data)
        with patch.object(backup, "_swap", side_effect=SystemExit), self.assertRaises(SystemExit):
            backup.apply_pending_restore(self.data)
        applying, listdir = os.path.join(self.data, backup.APPLYING_DIR_NAME), os.listdir

        def refuse(folder):
            if folder == applying:
                raise PermissionError("no access")
            return listdir(folder)

        with patch.object(os, "listdir", refuse), self.assertRaisesRegex(backup.UnfinishedRestore, "no access"):
            backup.apply_pending_restore(self.data)
        backup.apply_pending_restore(self.data)
        self.assert_restored()

    def test_a_folder_that_keeps_its_name_ends_the_start(self):
        backup.stage_restore(self.archive, self.data)
        replace = os.replace

        def refuse(source, target):
            if "tasks.json" in source or source.endswith(backup.APPLYING_DIR_NAME):
                raise PermissionError("in use")
            replace(source, target)

        with patch.object(os, "replace", refuse), patch.object(backup.time, "sleep"), self.assertRaises(backup.UnfinishedRestore):
            backup.apply_pending_restore(self.data)  # else a login changed now would be undone at the next start
        backup.apply_pending_restore(self.data)
        self.assert_restored()

    def test_two_programs_that_start_together(self):
        backup.stage_restore(self.archive, self.data)
        code = "import sys; from app.core import backup; print(len(backup.apply_pending_restore(sys.argv[1])))"
        with backup._one_at_a_time(self.data):
            both = [subprocess.Popen([sys.executable, "-c", code, self.data], cwd=ROOT, stdout=subprocess.PIPE, text=True)
                    for _program in range(2)]
            with self.assertRaises(subprocess.TimeoutExpired):
                both[0].wait(1)
            self.assertEqual(self.contents(), self.before)
        self.assertEqual(sorted(program.communicate(timeout=60)[0].strip() for program in both), ["0", "3"])
        self.assert_restored()

    def test_a_drive_without_locks_and_one_that_fails(self):
        import_name = "msvcrt.locking" if os.name == "nt" else "fcntl.flock"
        backup.stage_restore(self.archive, self.data)
        with patch(import_name, side_effect=OSError(errno.EIO, "drive failed")), self.assertRaisesRegex(OSError, "drive failed"):
            backup.apply_pending_restore(self.data)
        self.assertEqual(self.contents(), self.before)
        with patch(import_name, side_effect=OSError(errno.ENOLCK, "no locks")):
            backup.apply_pending_restore(self.data)
        self.assert_restored()

    def test_a_folder_in_place_of_a_file_is_damage(self):
        backup.stage_restore(self.archive, self.data)
        tasks = os.path.join(self.data, backup.PENDING_DIR_NAME, "tasks.json")
        os.remove(tasks)
        os.mkdir(tasks)
        with self.assertRaisesRegex(backup.DamagedRestore, "tasks.json"):
            backup.apply_pending_restore(self.data)
        self.assertEqual((self.folders(), self.contents()), ([], self.before))

    def test_a_data_folder_that_is_not_there_yet(self):
        fresh = os.path.join(self.root, "not", "yet")
        backup.stage_restore(self.archive, fresh)
        self.assertCountEqual(backup.apply_pending_restore(fresh), self.before)

    def test_another_program_that_never_lets_go(self):
        backup.stage_restore(self.archive, self.data)
        with backup._one_at_a_time(self.data), patch.object(backup, "LOCK_SECONDS", 0.2), \
                patch.object(backup, "_threads", threading.Lock()):
            with self.assertRaisesRegex(backup.UnfinishedRestore, "Another IwaraTool"):
                backup.apply_pending_restore(self.data)

    def test_a_database_that_cannot_be_read_just_now_is_kept(self):
        backup.stage_restore(self.archive, self.data)
        busy = sqlite3.OperationalError("disk I/O error")
        busy.sqlite_errorcode = sqlite3.SQLITE_IOERR_READ
        with patch.object(backup.sqlite3, "connect", side_effect=busy):
            with self.assertRaises(sqlite3.OperationalError):
                backup.apply_pending_restore(self.data)
            with self.assertRaisesRegex(backup.BackupError, "disk I/O error"):
                backup.stage_restore(self.archive, self.data)
        self.assertEqual((self.folders(), self.contents()), ([backup.PENDING_DIR_NAME], self.before))
        backup.apply_pending_restore(self.data)
        self.assert_restored()

    def test_a_cut_list_is_refused_and_not_backed_up(self):
        with self.assertRaisesRegex(backup.BackupError, "tasks.json"):
            backup.stage_restore(self.pack(self.members(**{"tasks.json": b'["back'})), self.data)
        self.assertEqual(self.folders(), [])
        _write(os.path.join(self.source, "tasks.json"), '["back')
        self.assertEqual(backup.create_backup(self.source, self.archive), ["config.ini", "history.db"])
        backup.stage_restore(self.archive, self.data)
        backup.apply_pending_restore(self.data)
        self.assertEqual(self.contents()["tasks.json"], self.before["tasks.json"])

    def test_no_settings_yet_and_what_an_older_version_staged(self):
        os.remove(os.path.join(self.data, "config.ini"))
        self.leave({"config.ini": b"[General]\nauth_token=theirs\nmcp_enabled=true\nmax_concurrent=5\n"})
        backup.apply_pending_restore(self.data)
        self.assertEqual(self.contents()["config.ini"].split(), [b"[General]", b"max_concurrent=5"])

    @unittest.skipIf(os.name == "nt", "folders decide who may read a file there")
    def test_the_settings_stay_the_users_alone(self):
        backup.stage_restore(self.archive, self.data)
        backup.apply_pending_restore(self.data)
        self.assertEqual(os.stat(os.path.join(self.data, "config.ini")).st_mode & 0o777, 0o600)

    def test_the_app_starts_all_the_same_and_tells_once(self):
        self.leave({"history.db": b"cut"})
        with patch("app.paths.app_data_dir", return_value=self.data), self.assertLogs("iwaratool.bootstrap", "ERROR"):
            bootstrap.restore_pending_backup()
        self.assertIsInstance(bootstrap.take_restore_failure(), backup.DamagedRestore)
        self.assertIsNone(bootstrap.take_restore_failure())
        self.assertEqual(self.contents(), self.before)


if __name__ == "__main__":
    unittest.main()
