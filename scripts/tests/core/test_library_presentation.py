"""Library (history) rules shared by both interfaces."""

from __future__ import annotations

import csv
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from app.presentation.history import library as lib
from app.presentation.history import library_text


def state_of(record):
    key = record.get("_state", "ok")
    return ({"ok": "OK", "moved": "Moved", "remote": "NAS"}[key], key, "")


RECORDS = [
    {"video_id": "a", "title": "Alpha", "author": "ann", "likes": 5, "downloaded_at": "2026-11-20 10:00:00"},
    {"video_id": "b", "title": "Beta", "author": "bob", "likes": 50, "downloaded_at": "2020-01-01 10:00:00",
     "watched_at": "2026-01-01", "_state": "moved"},
    {"video_id": "c", "title": "Gamma", "author": "ann", "likes": 7, "downloaded_at": "2026-11-21 10:00:00",
     "_state": "remote"},
]


class LibraryRulesTests(unittest.TestCase):
    def test_counts_and_filters(self):
        visible, counts = lib.filter_records(RECORDS, state_of=state_of, cutoff="2026-11-01 00:00:00")
        self.assertEqual(len(visible), 3)
        self.assertEqual((counts.ok, counts.moved, counts.remote, counts.unwatched), (1, 1, 1, 2))
        visible, _ = lib.filter_records(RECORDS, state_of=state_of, scope=lib.SCOPE_RECENT, cutoff="2026-11-01 00:00:00")
        self.assertEqual([r["video_id"] for r in visible], ["a", "c"])
        visible, _ = lib.filter_records(RECORDS, state_of=state_of, state_filter=lib.STATE_MOVED)
        self.assertEqual([r["video_id"] for r in visible], ["b"])
        visible, _ = lib.filter_records(RECORDS, state_of=state_of, scope=lib.SCOPE_AUTHOR, author="ann")
        self.assertEqual([r["video_id"] for r in visible], ["a", "c"])
        visible, _ = lib.filter_records(RECORDS, state_of=state_of, query="gam", field=lib.SEARCH_FIELDS.index("title"))
        self.assertEqual([r["video_id"] for r in visible], ["c"])

    def test_sorting(self):
        ordered = lib.sort_records(list(RECORDS), "likes", True, state_of=state_of)
        self.assertEqual([r["video_id"] for r in ordered], ["b", "c", "a"])
        ordered = lib.sort_records(list(RECORDS), "state", False, state_of=state_of)
        self.assertEqual(ordered[0]["video_id"], "a")
        self.assertIn("likes", lib.DESCENDING_FIRST)

    def test_authors_by_name_and_count(self):
        counts = {"file10": 1, "file2": 3, "Bob": 2, "": 4}
        self.assertEqual([n for n, _ in lib.sort_authors(counts, lib.AUTHOR_SORT_NAME, language="en")], ["Bob", "file2", "file10"])
        self.assertEqual(lib.sort_authors(counts, lib.AUTHOR_SORT_COUNT, language="en")[0], ("file2", 3))

    def test_csv_export(self):
        path = os.path.join(tempfile.mkdtemp(), "x.csv")
        lib.write_history_csv(path, RECORDS[:1])
        with open(path, encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(tuple(rows[0]), lib.HISTORY_CSV_FIELDS)
        self.assertTrue(rows[1][-1].endswith("/video/a"))

    def test_registered_media_keys_determine_the_link_and_export_even_for_a_stale_url(self):
        from unittest.mock import patch

        from app.core import providers, site

        keys = providers.MediaKeys(
            "example-", lambda key: key[8:] if key.startswith("example-") else "",
            lambda url: "", lambda url: False, lambda key: "https://example.invalid/view/" + key[8:],
        )
        added = providers.BrowseSite("other", "Other", "O", "other", media_keys=keys)
        row = {"video_id": "example-7", "source_url": "https://www.iwara.tv/video/7"}
        with patch.object(providers, "MEDIA_SITES", (*providers.MEDIA_SITES, added)), tempfile.TemporaryDirectory() as tmp:
            url = "https://example.invalid/view/7"
            self.assertEqual(site.video_url(row["video_id"]), url)
            video = lib.record_video(row)
            self.assertEqual((video.source_kind, video.source_url), ("other", url))
            path = os.path.join(tmp, "library.csv")
            lib.write_history_csv(path, [row])
            with open(path, encoding="utf-8-sig") as handle:
                record = next(csv.DictReader(handle))
            self.assertEqual((record["source_site"], record["native_id"], record["source_url"]), ("other", "7", url))

    def test_record_card_prefers_the_local_thumbnail(self):
        card = lib.record_card({"video_id": "abc", "title": "T", "thumbnail_path": "/t.jpg"})
        self.assertEqual((card.key, card.history_id, card.cover_local), ("record:abc", "abc", "/t.jpg"))

    def test_a_line_has_no_room_for_this_years_number(self):
        from app.presentation.formatting import short_date

        self.assertEqual([short_date(day, today="2026-12-24") for day in ("2026-11-20 10:00:00", "2025-11-20", "", None)],
                         ["11-20", "2025-11-20", "", ""])
        with patch("app.presentation.formatting.time.strftime", return_value="2026-12-24"):
            self.assertEqual(lib.record_line({**RECORDS[0], "quality": "Source"}, show_site=False), "ann · 11-20 · Source")
            self.assertEqual(lib.record_line({"author": "ann"}, show_site=False), "ann")

    def test_remove_prompt_lists_at_most_five(self):
        prompt = library_text.remove_prompt([f"t{i}" for i in range(7)])
        self.assertIn("t4", prompt)
        self.assertNotIn("t5", prompt)


@unittest.skipUnless(hasattr(time, "tzset"), "the time zone of this process cannot be changed here")
class LocalTimeTests(unittest.TestCase):
    """SQLite writes UTC; what people read is the time of their own clock."""

    def setUp(self):
        self.addCleanup(time.tzset)
        self.enterContext(patch.dict(os.environ, {"TZ": "Asia/Shanghai"}))
        time.tzset()

    def test_only_what_sqlite_wrote_is_moved(self):
        from app.core.sqlite_utils import local_time

        self.assertEqual(local_time("2026-12-23 20:30:05"), "2026-12-24 04:30:05")
        for other in ("2026-12-23", "2026-12-23 20:30", "2026-12-23T20:30:05", "2026-13-41 20:30:05", "", None):
            self.assertEqual(local_time(other), other or "", other)

    def test_the_library_shows_when_a_file_was_saved_by_the_clock_here(self):
        record = {"video_id": "abc", "author": "ann", "downloaded_at": "2026-12-23 20:30:05"}
        self.assertIn("12-24", lib.record_line(record))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "library.csv")
            lib.write_history_csv(path, [record])
            with open(path, encoding="utf-8-sig") as handle:
                self.assertEqual(next(csv.DictReader(handle))["downloaded_at"], "2026-12-24 04:30:05")

    def test_subscriptions_tell_the_day_of_the_last_check_here(self):
        from app.presentation.subscription.text import source_stats_text

        self.assertIn("12-24", source_stats_text({"last_checked_at": "2026-12-23 20:30:05"}))


if __name__ == "__main__":
    unittest.main()
