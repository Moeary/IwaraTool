import os
import tempfile
import unittest

from app.core.play_history import KEEP, PlayHistory


class PlayHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.history = PlayHistory(os.path.join(self.tmp.name, "history.db"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_plays_count_and_move_to_the_top_keeping_known_fields(self):
        h = self.history
        h.started("a", "iwara", title="A", author="x", cover="c", now=1)
        h.started("b", "hanime1", title="B", now=2)
        h.started("a", "iwara", now=3)  # nothing new known: the title and cover stay
        entries = h.recent()
        self.assertEqual([e.key for e in entries], ["a", "b"])
        self.assertEqual((entries[0].title, entries[0].cover, entries[0].plays, entries[0].first_played), ("A", "c", 2, 1))
        self.assertEqual([e.key for e in h.recent(site="hanime1")], ["b"])
        self.assertEqual([e.key for e in h.recent(query="x")], ["a"])
        self.assertEqual(h.sites(), {"iwara": 1, "hanime1": 1})

    def test_progress_decides_resumable_and_finished(self):
        h = self.history
        h.started("v", "iwara", now=1)
        h.progress("v", 10_000, 600_000, now=2)
        self.assertFalse(h.get("v").resumable)  # not far enough in
        h.progress("v", 120_000, 600_000, listened_ms=5000, now=3)
        self.assertTrue(h.get("v").resumable)
        h.progress("v", 590_000, 600_000, listened_ms=5000, now=4)
        entry = h.get("v")
        self.assertTrue(entry.finished)
        self.assertFalse(entry.resumable)
        self.assertEqual(entry.listened_ms, 10_000)
        h.progress("missing", 1, 2)  # never started: nothing is made
        self.assertIsNone(h.get("missing"))

    def test_a_work_resumes_at_its_track(self):
        h = self.history
        h.started("asmr-1", "asmr", now=1)
        h.progress("asmr-1", 1000, 600_000, part=("asmr-1-f3", "Track 3", 2, 5), now=2)
        entry = h.get("asmr-1")
        self.assertTrue(entry.resumable)
        self.assertEqual((entry.part_key, entry.part_index, entry.part_count), ("asmr-1-f3", 2, 5))
        self.assertAlmostEqual(entry.share, (2 + 1000 / 600_000) / 5)
        # The end of an earlier track is not the end of the work.
        h.progress("asmr-1", 599_000, 600_000, part=("asmr-1-f3", "Track 3", 2, 5), now=3)
        self.assertFalse(h.get("asmr-1").finished)
        self.assertEqual([e.key for e in h.resumable()], ["asmr-1"])

    def test_delete_clear_and_the_oldest_go_past_the_limit(self):
        h = self.history
        for i in range(3):
            h.started(f"k{i}", "iwara" if i else "asmr", now=i)
        h.delete(["k1"])
        self.assertEqual(h.clear("asmr"), 1)
        self.assertEqual([e.key for e in h.recent()], ["k2"])
        self.assertEqual(h.clear(), 1)
        self.assertGreater(KEEP, 100)

    def test_memory_only_for_a_browser_session(self):
        h = PlayHistory(None)
        h.started("a", "iwara", now=1)
        self.assertEqual(len(h.recent()), 1)
        h.close()


if __name__ == "__main__":
    unittest.main()


class HistoryWordsTests(unittest.TestCase):
    def test_where_and_continue(self):
        from app.core.play_history import Entry
        from app.i18n import pinned_language
        from app.presentation import play_history as words

        with pinned_language("zh"):
            self._check(Entry, words)

    def _check(self, Entry, words):  # noqa: N803
        self.assertEqual(words.clock(754_000), "12:34")
        self.assertEqual(words.clock(3_754_000), "1:02:34")
        work = Entry("asmr-1", "asmr", part_index=2, part_count=12, position_ms=754_000)
        self.assertEqual(words.where_text(work), "第 3/12 轨 · 12:34")
        self.assertEqual(words.continue_label(work), "继续收听 · 第 3/12 轨 · 12:34")
        video = Entry("v", "iwara", position_ms=60_000, duration_ms=600_000)
        self.assertEqual(words.where_text(video), "1:00 / 10:00")
        self.assertEqual(words.where_text(Entry("v", "iwara", finished=True)), "已看完")

    def test_day_groups(self):
        import datetime as dt

        from app.presentation import play_history as words

        now = dt.datetime(2026, 12, 20, 15, 0).timestamp()
        at = lambda *args: dt.datetime(*args).timestamp()  # noqa: E731
        self.assertEqual(words.day_group(at(2026, 12, 20, 0, 1), now), words.TODAY)
        self.assertEqual(words.day_group(at(2026, 12, 19, 23, 0), now), words.YESTERDAY)
        self.assertEqual(words.day_group(at(2026, 12, 15, 9, 0), now), words.WEEK)
        self.assertEqual(words.day_group(at(2026, 11, 1, 9, 0), now), words.EARLIER)


class ExportTests(unittest.IsolatedAsyncioTestCase):
    async def test_items_and_plays_go_into_a_csv_with_their_pages(self):
        import csv
        import datetime as dt
        from pathlib import Path
        from types import SimpleNamespace

        from app.ui.stores.play_history import HistoryStore

        def at(*args) -> float:
            return dt.datetime(*args).timestamp()

        store = HistoryStore(SimpleNamespace(page=None), None)
        history = store.core
        history.started("abc", "iwara", title="Rain, \"again\"", author="x", now=at(2026, 12, 1, 9))
        history.progress("abc", 61_000, 600_000, listened_ms=60_500, now=at(2026, 12, 1, 9, 1))
        history.started("abc", "iwara", now=at(2026, 12, 2, 9))
        history.started("asmr-900100", "asmr", title="雨", now=at(2026, 12, 3, 9))
        history.progress("asmr-900100", 5000, 90_000, part=("asmr-900100-2", "二", 1, 4), now=at(2026, 12, 3, 9, 0, 5))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "list.csv"

            async def rows(**wanted) -> list[dict]:
                count = await store.export(str(path), **wanted)
                with open(path, encoding="utf-8-sig", newline="") as handle:
                    found = list(csv.DictReader(handle))
                self.assertEqual(len(found), count)
                return found

            work, video = await rows(plays=False)
            self.assertEqual((work["title"], work["track"], work["track_number"], work["track_count"]), ("雨", "二", "2", "4"))
            self.assertEqual((video["title"], video["plays"], video["position_seconds"], video["played_seconds"], video["track"]),
                             ('Rain, "again"', "2", "61", "60", ""))
            self.assertEqual((video["first_played"], video["finished"]), ("2026-12-01 09:00:00", "0"))
            self.assertRegex(video["url"], r"^https://www\.iwara\.(tv|ai)/video/abc$")
            self.assertIn("RJ", work["url"])
            plays = await rows(plays=True)
            self.assertEqual([play["started"][:10] for play in plays], ["2026-12-03", "2026-12-02", "2026-12-01"])
            self.assertEqual((plays[2]["ended"], plays[2]["title"]), ("2026-12-01 09:01:00", 'Rain, "again"'))
            self.assertEqual(len(await rows(plays=True, site="iwara")), 2)
            self.assertEqual(len(await rows(plays=False, query="雨")), 1)
        store.close()


class HistoryStoreTests(unittest.TestCase):
    def test_only_time_played_along_counts_and_left_out_sites_are_not_recorded(self):
        from unittest import mock

        from app.ui.stores import play_history as store_module

        class Page:
            def run_task(self, fn, *args, **kwargs):
                import asyncio

                asyncio.run(fn(*args, **kwargs))

        class Shell:
            page = Page()

        store = store_module.HistoryStore(Shell(), None)
        clock = [100.0]
        with mock.patch.object(store_module.time, "monotonic", lambda: clock[0]), \
                mock.patch.object(store_module, "recorded", lambda site: site != "hanime1"):
            store.started("abc", title="A")
            for position in (1000, 2000, 3000):  # played along, a second at a time
                clock[0] += 1
                store.progress("abc", position, 600_000)
            clock[0] += 1
            store.progress("abc", 300_000, 600_000)  # a seek: not listening
            store.stopped("abc")
            store.started("hanime1-5", title="H")
        entry = store.core.get("abc")
        self.assertEqual((entry.position_ms, entry.listened_ms, entry.plays), (300_000, 3000, 1))
        self.assertIsNone(store.core.get("hanime1-5"))


    def test_a_play_goes_on_in_another_player_but_another_version_is_a_play_of_its_own(self):
        import asyncio
        from types import SimpleNamespace

        from app.ui.stores.play_history import HistoryStore

        store = HistoryStore(SimpleNamespace(page=SimpleNamespace(run_task=lambda fn: asyncio.run(fn()))), None)
        store.started("abc", title="A", trail=())
        store.stopped("abc")
        self.assertTrue(store.continued("abc"))  # in the corner
        store.progress("abc", 90_000, 600_000)
        store.stopped("abc")
        store.anew("abd")
        self.assertEqual((store.continued("abd"), store.core.get("abd")), (False, None))  # nothing before it plays
        store.started("abd", title="B", trail=())
        self.assertTrue(store.continued("abd"))
        store.progress("abd", 95_000, 600_000)
        store.stopped("abd")
        self.assertEqual([(entry.key, entry.plays, entry.position_ms) for entry in store.core.recent()],
                         [("abd", 1, 95_000), ("abc", 1, 90_000)])
        store.close()

    def test_a_works_file_watched_as_a_video_is_kept_as_the_work_at_that_track(self):
        import asyncio
        from types import SimpleNamespace

        from app.ui.stores.play_history import HistoryStore

        store = HistoryStore(SimpleNamespace(page=SimpleNamespace(run_task=lambda fn: asyncio.run(fn()))), None)
        self.addCleanup(store.close)
        store.as_part("asmr-7-4", "asmr-7", ("asmr-7-4", "Track 1", 0, 3))
        store.started("asmr-7-4", title="Tea House", trail=())
        store.progress("asmr-7-4", 90_000, 600_000)
        store.stopped("asmr-7-4")
        entry, = store.core.recent()
        self.assertEqual((entry.key, entry.title, entry.part_key, entry.position_ms), ("asmr-7", "Tea House", "asmr-7-4", 90_000))
        store.started("asmr-7-4", trail=())
        store.progress("asmr-7-4", 599_000, 600_000)
        store.finished("asmr-7-4")
        self.assertFalse(store.core.get("asmr-7").finished)  # two tracks are left
        store.as_part("asmr-7-6", "asmr-7", ("asmr-7-6", "Track 3", 2, 3))
        store.started("asmr-7-6", trail=())
        store.progress("asmr-7-6", 1_000, 600_000)
        store.finished("asmr-7-6")
        entry, = store.core.recent()
        self.assertEqual((entry.finished, entry.part_key, entry.plays), (True, "asmr-7-6", 3))

    def test_a_paused_queue_leaves_the_work_to_the_video_that_went_on_with_it(self):
        import asyncio
        from types import SimpleNamespace
        from unittest import mock

        from app.ui.stores import play_history as store_module

        store = store_module.HistoryStore(SimpleNamespace(page=SimpleNamespace(run_task=lambda fn: asyncio.run(fn()))), None)
        self.addCleanup(store.close)
        clock, first, second = [100.0], ("asmr-7-1", "Track 1", 0, 3), ("asmr-7-2", "Track 2", 1, 3)
        with mock.patch.object(store_module.time, "monotonic", lambda: clock[0]):
            store.started("asmr-7", title="Tea House", trail=())
            store.progress("asmr-7", 5_000, 600_000, part=first)
            store.progress("asmr-7", 5_000, 600_000, playing=False, part=first)  # the video pauses it
            self.assertEqual(store.core.get("asmr-7").position_ms, 5_000)
            store.as_part("asmr-7-2", "asmr-7", second)
            store.started("asmr-7-2", trail=())
            store.progress("asmr-7-2", 40_000, 600_000)
            store.stopped("asmr-7-2")
            for _ in range(3):
                clock[0] += 20
                store.progress("asmr-7", 5_000, 600_000, playing=False, part=first)
            store.stopped("asmr-7")  # its bar is closed
        entry = store.core.get("asmr-7")
        self.assertEqual((entry.part_key, entry.position_ms), ("asmr-7-2", 40_000))

    def test_a_write_that_fails_is_made_up_for_and_a_video_still_opening_writes_nothing(self):
        import asyncio
        from types import SimpleNamespace
        from unittest import mock

        from app.ui.stores.play_history import HistoryStore

        store = HistoryStore(SimpleNamespace(page=SimpleNamespace(run_task=lambda fn: asyncio.run(fn()))), None)
        part = ("asmr-7-2", "Track 2", 1, 3)
        store.started("asmr-7", title="Tea House", trail=())
        store.progress("asmr-7", 90_000, 600_000, part=part)
        with mock.patch.object(store.core, "progress", side_effect=OSError("locked")), \
                self.assertLogs("iwaratool.ui.stores.play_history", "WARNING"):
            store.progress("asmr-7", 90_000, 600_000, playing=False, part=part)
        store.stopped("asmr-7")
        self.assertEqual(store.core.get("asmr-7").position_ms, 90_000)
        store.as_part("asmr-7-1", "asmr-7", ("asmr-7-1", "Track 1", 0, 3))
        store.started("asmr-7-1", trail=())  # and the window is closed before its first second is known
        core, store.core.close = store.core, lambda: None
        store.close()
        self.assertEqual((core.get("asmr-7").part_key, core.get("asmr-7").position_ms), ("asmr-7-2", 90_000))
        del core.close
        core.close()

    def test_what_plays_as_the_window_closes_is_kept_with_the_work(self):
        import asyncio
        from types import SimpleNamespace

        from app.ui.stores.play_history import HistoryStore

        store = HistoryStore(SimpleNamespace(page=SimpleNamespace(run_task=lambda fn: asyncio.run(fn()))), None)
        store.as_part("asmr-7-4", "asmr-7", ("asmr-7-4", "Track 1", 0, 3))
        store.as_part("asmr-7-9", "asmr-7", None)  # the audio player has no such track
        for key in ("asmr-7-4", "asmr-7-9"):
            store.started(key, title="Tea House", trail=())
            self.assertEqual(store.continued(key), True)
            store.progress(key, 72_000, 600_000)
        core, store.core.close = store.core, lambda: None
        store.close()
        entry, = core.recent()
        self.assertEqual((entry.key, entry.position_ms, entry.plays), ("asmr-7", 72_000, 1))
        del core.close
        core.close()


class SessionLogTests(unittest.TestCase):
    def test_each_play_is_logged_with_its_trail(self):
        h = PlayHistory(None)
        trail = (("/search", "搜索「城市」"), ("/detail/video/jellyfin-s", "城市之光"))
        h.started("jellyfin-e", "jellyfin", title="第 3 集", trail=trail, now=100)
        h.progress("jellyfin-e", 60_000, 600_000, listened_ms=60_000, now=160)
        h.started("jellyfin-e", "jellyfin", now=200)  # again later, from nowhere new: the way is kept
        found = h.sessions()
        self.assertEqual([(s.started, s.title) for s in found], [(200, "第 3 集"), (100, "第 3 集")])
        self.assertEqual(found[1].listened_ms, 60_000)
        self.assertEqual(found[0].trail, trail)
        self.assertEqual(h.get("jellyfin-e").trail, trail)
        h.delete(["jellyfin-e"])
        self.assertEqual(h.sessions(), [])
