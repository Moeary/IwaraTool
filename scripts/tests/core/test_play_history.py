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
