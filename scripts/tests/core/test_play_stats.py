"""The sums of the plays logged."""
import datetime as dt
import os
import tempfile
import unittest

from app.core.play_history import PlayHistory
from app.core.play_stats import grouped, stats

DAY = dt.date(2026, 12, 20)


def at(day: dt.date, hour: int = 12) -> float:
    return dt.datetime.combine(day, dt.time(hour)).timestamp()


class StatsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.history = PlayHistory(os.path.join(folder.name, "history.db"))

    def play(self, key, site, day, minutes, author=""):
        self.history.started(key, site, title=key.upper(), author=author, now=at(day))
        self.history.progress(key, 1, 10**9, listened_ms=minutes * 60_000, now=at(day) + 60)

    def test_sums_by_day_site_item_and_author_within_the_span(self):
        self.play("a", "asmr", DAY, 30, "circle")
        self.play("b", "asmr", DAY - dt.timedelta(days=2), 20, "circle")
        self.play("a", "asmr", DAY - dt.timedelta(days=6), 5, "circle")
        self.play("v", "iwara", DAY - dt.timedelta(days=7), 60, "maker")
        week = stats(self.history, days=7, today=DAY)
        self.assertEqual((week.listened_ms, week.plays, week.items, week.active_days), (55 * 60_000, 3, 2, 3))
        self.assertEqual(len(week.days), 7)
        self.assertEqual(week.days[-1], (DAY.isoformat(), 30 * 60_000))
        self.assertEqual([(r.key, r.title, r.listened_ms, r.plays) for r in week.top_items],
                         [("a", "A", 35 * 60_000, 2), ("b", "B", 20 * 60_000, 1)])
        self.assertEqual([(r.title, r.listened_ms) for r in week.top_authors], [("circle", 55 * 60_000)])
        everything = stats(self.history, today=DAY)
        self.assertEqual(everything.sites, (("iwara", 60 * 60_000), ("asmr", 55 * 60_000)))
        self.assertEqual(len(everything.days), 8)
        self.assertEqual(stats(self.history, site="iwara", today=DAY).plays, 1)

    def test_nothing_played(self):
        empty = stats(self.history, days=30, today=DAY)
        self.assertEqual((empty.listened_ms, len(empty.days), empty.top_items), (0, 30, ()))

    def test_long_spans_group_into_weeks_then_months_without_losing_time(self):
        for length, most in ((31, 31), (120, 19), (900, 31)):
            days = tuple(((DAY - dt.timedelta(days=n)).isoformat(), n) for n in reversed(range(length)))
            bars = grouped(days)
            self.assertLessEqual(len(bars), most)
            self.assertEqual(sum(ms for _a, _b, ms in bars), sum(ms for _d, ms in days))
            self.assertEqual((bars[0][0], bars[-1][1]), (days[0][0], days[-1][0]))


if __name__ == "__main__":
    unittest.main()
