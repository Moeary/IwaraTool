"""history.db schema steps (core/db): baseline v1.2.3, then one small step per version."""

import os
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.core.db import migrate as db_migrate
from app.core.db.migrate import check_steps, latest_version, migrate, schema_version
from app.core.db.migrations import STEPS, Step
from app.core.db.migrations.baseline import columns
from app.core.db.migrations.baseline import downloaded, items, sources


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="iwaratool-migrate-")
        self.path = os.path.join(self._tmp, "history.db")

    def tearDown(self):
        shutil.rmtree(self._tmp, ignore_errors=True)

    def connect(self):
        return closing(sqlite3.connect(self.path))

    def assert_current(self, conn):
        self.assertEqual(schema_version(conn), latest_version())
        self.assertTrue(set(downloaded.LATER_COLUMNS) <= columns(conn, "downloaded"))
        self.assertTrue(set(sources.LATER_COLUMNS) | {"site"} <= columns(conn, "sources"))
        self.assertTrue(set(items.LATER_COLUMNS) <= columns(conn, "items"))
        indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        self.assertIn("downloaded_by_date", indexes)
        self.assertIn("downloaded_by_site", indexes)
        self.assertTrue({"source_site", "native_id"} <= columns(conn, "downloaded"))

    def test_v3_gains_empty_local_lists_without_reclassifying_downloads_or_subscriptions(self):
        with self.connect() as conn:
            migrate(conn, STEPS[:3])
            conn.execute("INSERT INTO downloaded(video_id, source_site) VALUES ('hanime1-27', 'hanime1')")
            conn.commit()
            migrate(conn)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM video_bookmarks").fetchone(), (0,))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM creator_bookmarks").fetchone(), (0,))
            conn.executemany("INSERT INTO creator_bookmarks(site, creator) VALUES (?, 'Same')", [("hanime1",), ("tv",)])
            conn.commit()
            migrate(conn)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM creator_bookmarks").fetchone(), (2,))
            self.assertEqual(conn.execute("SELECT video_id FROM downloaded").fetchone(), ("hanime1-27",))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM sources").fetchone(), (0,))

    def test_v4_bookmarks_survive_the_addition_of_iwara_author_handles_and_ratings(self):
        with self.connect() as conn:
            migrate(conn, STEPS[:4])
            conn.execute("""INSERT INTO video_bookmarks VALUES
                (7, 'hanime1', 'hanime1-7', 'Old title', 'Studio', '', '', 10, 20, NULL, 98, 1)""")
            conn.execute("INSERT INTO creator_bookmarks(site, creator) VALUES ('hanime1', 'Studio')")
            migrate(conn)
            self.assert_current(conn)
            saved = conn.execute("SELECT sequence, video_id, creator, username, rating FROM video_bookmarks").fetchone()
            self.assertEqual(saved, (7, "hanime1-7", "Studio", "", ""))
            self.assertEqual(conn.execute("SELECT creator FROM creator_bookmarks").fetchone(), ("Studio",))

    def test_v6_adds_an_empty_play_history_and_keeps_bookmarks(self):
        with self.connect() as conn:
            migrate(conn, STEPS[:5])
            conn.execute("INSERT INTO creator_bookmarks(site, creator) VALUES ('iwara', 'Someone')")
            migrate(conn)
            self.assert_current(conn)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM play_history").fetchone(), (0,))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM creator_bookmarks").fetchone(), (1,))

    def test_v9_adds_the_subtitle_choices_and_keeps_the_time_marks(self):
        with self.connect() as conn:
            migrate(conn, STEPS[:8])
            before = conn.execute("SELECT sql FROM sqlite_master WHERE name='time_marks'").fetchone()
            self.assertIsNotNone(before)
            migrate(conn)
            self.assert_current(conn)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM subtitle_choices").fetchone(), (0,))
            self.assertEqual(conn.execute("SELECT sql FROM sqlite_master WHERE name='time_marks'").fetchone(), before)

    def test_v10_adds_the_backdrops_and_keeps_the_subtitle_choices(self):
        with self.connect() as conn:
            migrate(conn, STEPS[:9])
            conn.execute("INSERT INTO subtitle_choices(key, file_id, shift_ms) VALUES ('asmr-7-1', '4', -500)")
            migrate(conn)
            self.assert_current(conn)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM work_backdrops").fetchone(), (0,))
            self.assertEqual(conn.execute("SELECT * FROM subtitle_choices").fetchall(), [("asmr-7-1", "4", -500)])

    def test_v11_adds_the_translations_and_keeps_the_backdrops(self):
        with self.connect() as conn:
            migrate(conn, STEPS[:10])
            conn.execute("INSERT INTO work_backdrops VALUES ('asmr-1', 'none', '', 5, 10)")
            migrate(conn)
            self.assert_current(conn)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM subtitle_translations").fetchone(), (0,))
            self.assertEqual(conn.execute("SELECT * FROM work_backdrops").fetchall(), [("asmr-1", "none", "", 5, 10)])

    def test_v2_media_sites_are_backfilled_without_changing_ids_paths_dates_or_tags(self):
        with self.connect() as conn:
            migrate(conn, STEPS[:2])
            conn.executemany(
                "INSERT INTO downloaded(video_id, source_url, raw_json, file_path, watched_at, tags_json) "
                "VALUES (?, ?, ?, '/videos/same.mp4', 'yesterday', '[]')",
                [("42", "https://www.iwara.tv/video/42", ""),
                 ("hanime1-42", "https://hanime1.me/watch?v=42&extra=private", ""),
                 ("other", "https://www.iwara.ai/video/other", ""),
                 ("legacy", "", '{"siteId":"iwara_ai"}'), ("oldest", "", "{bad json")])
            migrate(conn)
            self.assert_current(conn)
            before = conn.total_changes
            migrate(conn)
            self.assertEqual(conn.total_changes, before)
            records = conn.execute("SELECT video_id, source_site, native_id FROM downloaded ORDER BY rowid").fetchall()
            self.assertEqual(records, [("42", "tv", "42"), ("hanime1-42", "hanime1", "42"),
                                       ("other", "ai", "other"), ("legacy", "ai", "legacy"),
                                       ("oldest", "tv", "oldest")])
            self.assertEqual(conn.execute("SELECT DISTINCT file_path, watched_at, tags_json FROM downloaded").fetchall(),
                             [("/videos/same.mp4", "yesterday", "[]")])
            self.assertEqual(conn.execute("SELECT source_url FROM downloaded WHERE video_id='hanime1-42'").fetchone(),
                             ("https://hanime1.me/watch?v=42",))

    def test_steps_are_numbered_without_gaps(self):
        check_steps(STEPS)
        self.assertEqual(STEPS[0].version, 1)
        with self.assertRaises(ValueError):
            check_steps((STEPS[0], Step(3, "skips two", lambda conn: None)))

    def test_new_file(self):
        with self.connect() as conn:
            self.assertEqual(migrate(conn), latest_version())
            self.assert_current(conn)

    def test_v0_1_file_is_caught_up_and_keeps_its_rows(self):
        with self.connect() as conn:
            conn.execute("CREATE TABLE downloaded (video_id TEXT PRIMARY KEY, downloaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
            conn.executemany("INSERT INTO downloaded(video_id) VALUES (?)", [("a",), ("b",)])
            conn.commit()
            migrate(conn)
            self.assert_current(conn)
            rows = conn.execute("SELECT video_id, title, storage FROM downloaded ORDER BY video_id").fetchall()
            self.assertEqual(rows, [("a", "", "local"), ("b", "", "local")])

    def test_sources_without_site_are_rebuilt_keeping_ids(self):
        with self.connect() as conn:
            conn.execute(
                "CREATE TABLE sources (id INTEGER PRIMARY KEY AUTOINCREMENT, source_type TEXT NOT NULL, "
                "source_key TEXT NOT NULL, title TEXT DEFAULT '', remote_id TEXT DEFAULT '', enabled INTEGER DEFAULT 1, "
                "updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, last_checked_at TEXT DEFAULT '', "
                "UNIQUE(source_type, source_key))"
            )
            conn.execute("INSERT INTO sources(id, source_type, source_key, title) VALUES (7, 'user', 'alice', 'Alice')")
            conn.execute("INSERT INTO sources(id, source_type, source_key) VALUES (9, 'feed', 'me')")
            conn.execute("CREATE TABLE items (source_id INTEGER NOT NULL, video_id TEXT NOT NULL, is_new INTEGER DEFAULT 1, "
                         "PRIMARY KEY(source_id, video_id))")
            conn.execute("INSERT INTO items(source_id, video_id) VALUES (7, 'v1')")
            conn.commit()
            migrate(conn)
            self.assert_current(conn)
            rows = conn.execute("SELECT id, source_key, site, source_origin FROM sources ORDER BY id").fetchall()
            self.assertEqual(rows, [(7, "alice", "tv", "local"), (9, "me", "tv", "account")])
            self.assertEqual(conn.execute("SELECT source_id, stats_known FROM items").fetchall(), [(7, 0)])
            # The same author can now be followed on the other site.
            conn.execute("INSERT INTO sources(source_type, source_key, site) VALUES ('user', 'alice', 'ai')")

    def test_v1_2_3_file_only_gets_the_new_steps(self):
        with self.connect() as conn:
            for part in (downloaded, sources, items):
                part.create_or_catch_up(conn)  # what v1.2.3 left: the tables, no version
            conn.execute("INSERT INTO downloaded(video_id, title) VALUES ('x', 'kept')")
            conn.commit()
            migrate(conn)
            self.assert_current(conn)
            self.assertEqual(conn.execute("SELECT title FROM downloaded").fetchone(), ("kept",))

    def test_running_again_changes_nothing(self):
        with self.connect() as conn:
            migrate(conn)
            before = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
            migrate(conn)
            self.assertEqual(conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall(), before)

    def test_failed_step_rolls_back_and_resumes_later(self):
        def broken(conn):
            conn.execute("CREATE TABLE half_done (x)")
            raise RuntimeError("disk full")

        steps = (STEPS[0], Step(2, "broken", broken))
        with self.connect() as conn:
            with self.assertRaises(RuntimeError):
                migrate(conn, steps)
            self.assertEqual(schema_version(conn), 1)  # the baseline stays applied
            self.assertNotIn("half_done", {r[0] for r in conn.execute("SELECT name FROM sqlite_master")})
            self.assertEqual(migrate(conn), latest_version())

    def test_file_from_a_newer_build_is_left_alone(self):
        with self.connect() as conn:
            migrate(conn)
            conn.execute(f"PRAGMA user_version={latest_version() + 5}")
            conn.commit()
            self.assertEqual(migrate(conn), latest_version() + 5)

    def test_stores_open_through_the_steps(self):
        from app.core.history import DownloadHistory
        from app.core.subscription.store import SubscriptionStore

        db_migrate._done.discard(self.path)
        DownloadHistory(self.path)
        SubscriptionStore(self.path, legacy_db_path="")
        with self.connect() as conn:
            self.assert_current(conn)
        os.remove(self.path)  # removed while running: the next use recreates it
        DownloadHistory(self.path).is_downloaded("x")
        with self.connect() as conn:
            self.assert_current(conn)


if __name__ == "__main__":
    unittest.main()
