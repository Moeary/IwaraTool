"""Local choices are opt-in, scoped to the site and never account data."""
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app.core import hanime1, providers
from app.core.bookmarks import BookmarkIndex, Bookmarks
from app.core.search.models import SearchVideo


def video(n=1):
    return SearchVideo(
        f"hanime1-{n}", f"Clip {n}", author_name="An artist", source_kind=hanime1.SOURCE,
        thumbnail_url="https://img.hanime1.me/cover.jpg?test-query#test-fragment",
        source_url="https://example.invalid/private", raw={"file": "ignored"}, published_ago="yesterday",
        duration=131, views=53, likes_known=False, approval_percent=94,
    )


class BookmarkTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = str(Path(tmp) / "profile" / "history.db")
        self.local = Bookmarks(hanime1.SOURCE, self.path)

    def test_saved_card_is_safe_to_reopen_after_restart_and_is_not_a_download(self):
        self.local.save(video(), True)
        self.local.follow(" An artist ", True)
        self.local.close()
        other = Bookmarks(hanime1.SOURCE, self.path)
        self.assertEqual(other.index(), BookmarkIndex(frozenset(["hanime1-1"]), ("An artist",)))
        [card] = other.saved(0).videos
        self.assertEqual(card.source_url, hanime1.watch_url(card.video_id))
        self.assertEqual(card.thumbnail_url, "https://img.hanime1.me/cover.jpg")
        self.assertEqual((card.title, card.author_name, card.duration, card.views), ("Clip 1", "An artist", 131, 53))
        self.assertEqual((card.download_video_id, card.source_kind, card.rating), ("hanime1-1", "hanime1", "ecchi"))
        self.assertEqual((card.like_count, card.approval_percent, card.published_ago, card.raw), (None, 94, "", {}))
        with closing(sqlite3.connect(self.path)) as conn:
            for table in ("downloaded", "sources", "items"):
                self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone(), (0,))
            record = repr(conn.execute("SELECT * FROM video_bookmarks").fetchone())
            for unwanted in ("example.invalid", "test-query", "test-fragment", "ignored", "yesterday"):
                self.assertNotIn(unwanted, record)

    def test_no_duplicate_or_accidental_reorder_and_undo_removal(self):
        for i in (1, 2, 3, 1):
            self.local.save(video(i), True)
            self.local.follow(str(i), True)
        self.assertEqual(self.local.index().creators, ("3", "2", "1"))
        first = self.local.saved(0, size=2)
        self.assertEqual([v.video_id for v in first.videos], ["hanime1-3", "hanime1-2"])
        self.assertEqual(first.next_page, 1)
        self.assertIsNone(self.local.saved(first.next_page, size=2).next_page)
        self.local.save(video(1), False)
        self.local.follow("1", False)
        self.assertNotIn("hanime1-1", self.local.index().videos)
        self.assertNotIn("1", self.local.index().creators)
        self.local.save(video(1), True)
        self.assertEqual(self.local.saved(0).videos[0].video_id, "hanime1-1")

    def test_web_books_are_private_to_the_session_even_across_worker_threads(self):
        with closing(Bookmarks(hanime1.SOURCE, None)) as one, closing(Bookmarks(hanime1.SOURCE, None)) as two:
            with ThreadPoolExecutor(2) as pool:
                pool.submit(one.save, video(), True).result()
                pool.submit(one.follow, "Artist", True).result()
            self.assertEqual(len(one.saved(0).videos), 1)
            self.assertEqual(two.index(), BookmarkIndex())
            one.close()
            self.assertEqual(one.index(), BookmarkIndex())
        self.assertFalse(Path(self.path).exists())

    def test_site_is_part_of_the_key_even_for_matching_creator_names(self):
        item = providers.BrowseSite("other", "Test", "Test", "other",
                                    media_keys=providers.BROWSE_SITES[hanime1.SOURCE].media_keys)
        with patch.dict(providers.BROWSE_SITES, other=item):
            other = Bookmarks("other", self.path)
            self.local.save(video(), True)
            self.local.follow("Artist", True)
            self.assertEqual(other.index(), BookmarkIndex())
            other.follow("Artist", True)
            other.save(video(), True)
            self.local.save(video(), False)
            self.local.follow("Artist", False)
            self.assertEqual(other.index(), BookmarkIndex(frozenset(["hanime1-1"]), ("Artist",)))
            self.assertFalse(self.local.saved(0).videos)
        with self.assertRaises(ValueError):
            self.local.save(SearchVideo("42", "Iwara"), True)
        with self.assertRaises(ValueError):
            self.local.follow(" \n", True)

    def test_untrusted_covers_and_ids_are_checked_again_on_read(self):
        clip = video()
        clip.thumbnail_url = "https://img.hanime1.me/test.mp4?test-query"
        self.local.save(clip, True)
        self.assertFalse(self.local.saved(0).videos[0].thumbnail_url)
        self.local.save(video(2), True)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("UPDATE video_bookmarks SET cover='https://example.invalid/ads.jpg'")
            conn.execute("UPDATE video_bookmarks SET video_id='42' WHERE video_id='hanime1-2'")
        [restored] = self.local.saved(0).videos
        self.assertFalse(restored.thumbnail_url)
