from __future__ import annotations

import errno
import os
import shutil
import sqlite3
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from app import bootstrap
from app.core import backup

CONFIG = (
    "[General]\n"
    "download_dir=D:/videos\n"
    "username=alice\n"
    "password=hunter2\n"
    "auth_token=tok123\n"
    "aria2_rpc_token=secret\n"
    "max_concurrent=5\n"
    "\n[ui]\n"
    "search_sort=date\n"
)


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


class CredentialHandlingTests(unittest.TestCase):
    def test_a_backup_does_not_carry_what_agents_may_do(self):
        text = backup.strip_sensitive("[General]\nmcp_enabled=true\nmcp_issue_reports=true\nmcp_port=9000\n")
        self.assertNotIn("true", text)
        self.assertIn("mcp_port=9000", text)

    def test_a_backup_does_not_say_that_an_api_key_is_kept(self):
        text = backup.strip_sensitive("[ui]\nai_key_kept=true\ntranslation_language=ja\n")
        self.assertEqual(text.split(), ["[ui]", "translation_language=ja"])

    def test_strip_sensitive_removes_only_credentials(self):
        stripped = backup.strip_sensitive(CONFIG)
        for secret in ("alice", "hunter2", "tok123", "secret"):
            self.assertNotIn(secret, stripped)
        self.assertIn("max_concurrent=5", stripped)
        self.assertIn("[ui]", stripped)

    def test_merge_keeps_current_login_over_restored_one(self):
        current = "[General]\nusername=bob\nauth_token=newtoken\nmax_concurrent=1\n"
        merged = backup.merge_credentials(backup.strip_sensitive(CONFIG), current)
        self.assertIn("username=bob", merged)
        self.assertIn("auth_token=newtoken", merged)
        self.assertIn("max_concurrent=5", merged)
        self.assertNotIn("max_concurrent=1", merged)
        self.assertNotIn("alice", merged)
        self.assertLess(merged.index("[General]"), merged.index("username=bob"))
        self.assertLess(merged.index("username=bob"), merged.index("[ui]"))


class RoundTripTests(unittest.TestCase):
    def test_backup_excludes_credentials_and_caches(self):
        with tempfile.TemporaryDirectory() as root:
            data = os.path.join(root, "data")
            os.makedirs(os.path.join(data, "img"))
            _write(os.path.join(data, "config.ini"), CONFIG)
            _write(os.path.join(data, "tasks.json"), "[]")
            _write(os.path.join(data, "img", "cover.jpg"), "x")
            _make_db(os.path.join(data, "history.db"), ["a1", "b2"])
            target = os.path.join(root, "out.zip")

            stored = backup.create_backup(data, target)

            self.assertEqual(sorted(stored), ["config.ini", "history.db", "tasks.json"])
            with zipfile.ZipFile(target) as archive:
                names = set(archive.namelist())
                self.assertIn(backup.MANIFEST_NAME, names)
                self.assertFalse(any(n.startswith("img") for n in names))
                self.assertNotIn("hunter2", archive.read("config.ini").decode())

    def test_stage_and_apply_restores_data_but_keeps_current_login(self):
        with tempfile.TemporaryDirectory() as root:
            source = os.path.join(root, "source")
            os.makedirs(source)
            _write(os.path.join(source, "config.ini"), CONFIG)
            _make_db(os.path.join(source, "history.db"), ["old1", "old2"])
            archive_path = os.path.join(root, "b.zip")
            backup.create_backup(source, archive_path)

            data = os.path.join(root, "data")
            os.makedirs(data)
            _write(os.path.join(data, "config.ini"), "[General]\nusername=bob\nauth_token=live\nmax_concurrent=1\n")
            _make_db(os.path.join(data, "history.db"), ["new1"])
            # A stale WAL from the live database must not shadow the restored file.
            _write(os.path.join(data, "history.db-wal"), "stale")

            staged = backup.stage_restore(archive_path, data)
            self.assertCountEqual(staged, ["config.ini", "history.db"])
            self.assertTrue(backup.has_pending_restore(data))

            applied = backup.apply_pending_restore(data)

            self.assertCountEqual(applied, ["config.ini", "history.db"])
            self.assertFalse(backup.has_pending_restore(data))
            self.assertEqual(_rows(os.path.join(data, "history.db")), ["old1", "old2"])
            self.assertFalse(os.path.exists(os.path.join(data, "history.db-wal")))
            with open(os.path.join(data, "config.ini"), encoding="utf-8") as fh:
                config = fh.read()
            self.assertIn("max_concurrent=5", config)
            self.assertIn("username=bob", config)
            self.assertNotIn("alice", config)
            safety_root = os.path.join(data, backup.SAFETY_DIR_NAME)
            kept = os.path.join(safety_root, os.listdir(safety_root)[0])
            self.assertEqual(_rows(os.path.join(kept, "history.db")), ["new1"])

    def test_apply_without_pending_is_a_noop(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(backup.apply_pending_restore(root), [])


class ValidationTests(unittest.TestCase):
    def _zip(self, root, members):
        path = os.path.join(root, "x.zip")
        with zipfile.ZipFile(path, "w") as archive:
            for name, content in members.items():
                archive.writestr(name, content)
        return path

    def test_rejects_non_backups_and_path_traversal(self):
        with tempfile.TemporaryDirectory() as root:
            data = os.path.join(root, "data")
            os.makedirs(data)
            plain = self._zip(root, {"config.ini": "x"})
            with self.assertRaises(backup.BackupError):
                backup.stage_restore(plain, data)

            evil = self._zip(root, {backup.MANIFEST_NAME: "m", "../evil.txt": "x"})
            with self.assertRaises(backup.BackupError):
                backup.stage_restore(evil, data)
            self.assertFalse(os.path.exists(os.path.join(root, "evil.txt")))

            empty = self._zip(root, {backup.MANIFEST_NAME: "m"})
            with self.assertRaises(backup.BackupError):
                backup.stage_restore(empty, data)

            junk = os.path.join(root, "junk.zip")
            _write(junk, "not a zip")
            with self.assertRaises(backup.BackupError):
                backup.stage_restore(junk, data)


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
        rename = os.rename

        def refuse(source, target):
            if source.endswith("restore_staging"):
                raise PermissionError("in use")
            rename(source, target)

        with patch.object(os, "rename", refuse), self.assertRaises(backup.BackupError):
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
        self.assertEqual(self.folders(), [backup.SAFETY_DIR_NAME, backup.PENDING_DIR_NAME])
        self.assertEqual(os.listdir(os.path.join(self.data, backup.SAFETY_DIR_NAME)), [])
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
            if "tasks.json" in source or source == settings and backup.APPLYING_DIR_NAME in target:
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
        self.assertEqual(self.folders(), [backup.SAFETY_DIR_NAME])
        kept = {name for _folder, _folders, names in os.walk(os.path.join(self.data, backup.SAFETY_DIR_NAME)) for name in names}
        self.assertEqual(kept, set(self.before))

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
                self.assertEqual(self.folders(), [backup.SAFETY_DIR_NAME])

    def test_the_app_ends_while_one_restore_takes_the_place_of_another(self):
        backup.stage_restore(self.archive, self.data)
        rename = os.rename

        def ends(source, target):
            if source.endswith("restore_staging"):
                raise SystemExit
            rename(source, target)

        with patch.object(os, "rename", ends), patch.object(backup, "_tidy"), self.assertRaises(SystemExit):
            backup.stage_restore(self.archive, self.data)
        self.assertEqual(self.folders(), ["restore_replaced", "restore_staging"])
        backup.apply_pending_restore(self.data)
        self.assert_restored()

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
