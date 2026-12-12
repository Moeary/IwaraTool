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

    def test_batch_keeps_grid_order_and_only_counts_new_saves(self):
        self.local.save(video(1), True)
        self.local.save(video(4), True)
        selection = [video(n) for n in (1, 2, 3)]
        self.assertEqual(self.local.save_many(selection, True), 2)
        self.assertEqual(self.local.save_many(selection, True), 0)
        self.assertEqual([v.title for v in self.local.saved(0).videos], ["Clip 2", "Clip 3", "Clip 4", "Clip 1"])
        self.assertEqual(self.local.save_many(selection, False), 3)
        self.assertEqual(self.local.save_many(selection, False), 0)
        self.assertEqual(self.local.index().videos, {"hanime1-4"})

    def test_batch_rejects_foreign_videos_and_rolls_back_failed_writes(self):
        self.local.save(video(1), True)
        for wanted in (True, False):
            with self.assertRaises(ValueError):
                self.local.save_many([video(1), SearchVideo("other", "Iwara"), video(3)], wanted)
            self.assertEqual(self.local.index().videos, {"hanime1-1"})
        broken = video(2)
        broken.views = 1 << 65
        with self.assertRaises(OverflowError):
            self.local.save_many([broken, video(3)], True)
        self.assertEqual(self.local.index().videos, {"hanime1-1"})

    def test_iwara_records_keep_the_exact_host_and_handle_after_restart(self):
        for key, name in (("tv", "one"), ("ai", "two")):
            local = Bookmarks(key, self.path)
            clip = SearchVideo("42", name, author_name="Same", author_username=name, rating="general",
                               source_url=f"https://www.iwara.{key}/video/42?tracking=ignored",
                               thumbnail_url="https://files.iwara.tv/image/original/ID/a.jpg?token=ignored")
            local.save(clip, True)
        for key, name in (("tv", "one"), ("ai", "two")):
            [saved] = Bookmarks(key, self.path).saved(0).videos
            self.assertEqual(saved.source_url, f"https://www.iwara.{key}/video/42")
            self.assertEqual((saved.title, saved.author_username, saved.author_name), (name, name, "Same"))
            self.assertEqual(saved.thumbnail_url, "https://i.iwara.tv/image/original/ID/a.jpg")
            self.assertEqual((saved.source_kind, saved.download_video_id, saved.rating), ("iwara", "42", "general"))
        self.assertEqual(self.local.index(), BookmarkIndex())

    def test_filter_content_before_paging_and_only_show_unknown_ratings_in_all(self):
        local = Bookmarks("tv", self.path)
        for n, rating in enumerate(("general", "general", "ecchi", "ecchi", "")):
            local.save(SearchVideo(str(n), "Post", rating=rating), True)
        first = local.saved(0, 1, rating="general")
        self.assertEqual([v.video_id for v in first.videos], ["1"])
        second = local.saved(first.next_page, 1, rating="general")
        self.assertEqual([v.video_id for v in second.videos], ["0"])
        self.assertIsNone(second.next_page)
        self.assertEqual([v.video_id for v in local.saved(0, rating="ecchi").videos], ["3", "2"])
        self.assertEqual(len(local.saved(0, rating="all").videos), 5)

    def test_search_is_literal_unicode_aware_and_applied_before_paging(self):
        local = Bookmarks("tv", self.path)
        local.save(SearchVideo("early", "Straße 100%", author_name="千鳥", author_username="one_a", rating="general"), True)
        local.save(SearchVideo("later", "STRASSE", author_name="千鳥", author_username="oneXa", rating="ecchi"), True)
        local.save(SearchVideo("recent", "Other"), True)

        def ids(query, page=0, rating=""):
            return [v.video_id for v in local.saved(page, 1, query=query, rating=rating).videos]

        self.assertEqual(ids("STRASSE"), ["later"])
        self.assertEqual(ids("  strasse  ", 1), ["early"])
        self.assertEqual(ids("千鳥", rating="general"), ["early"])
        for query in ("%", "@ONE_A", "EARLY", "_"):
            self.assertEqual(ids(query), ["early"])
        self.assertFalse(ids("' OR 1=1"))
        self.local.save(video(51), True)
        self.assertEqual(self.local.saved(0, query="ARTIST").videos[0].video_id, "hanime1-51")
        self.assertFalse(self.local.saved(0, query="STRASSE").videos)

    def test_iwara_lists_reject_unresolved_cards_and_mismatched_sites(self):
        local = Bookmarks("ai", self.path)
        for row in (video(), SearchVideo("42", "Wrong host", source_url="https://iwara.tv/video/42"),
                    SearchVideo("42", "External", source_kind="oreno3d"),
                    SearchVideo("42", "Other host", source_url="https://hanime1.me/watch?v=42"),
                    SearchVideo("a/b", "Bad ID")):
            self.assertFalse(local.accepts(row))
            with self.assertRaises(ValueError):
                local.save(row, True)
        local.save(SearchVideo("001", "Cover", thumbnail_url="https://i.iwara.tv@invalid.test/image/1.png"), True)
        self.assertFalse(local.saved(0).videos[0].thumbnail_url)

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
