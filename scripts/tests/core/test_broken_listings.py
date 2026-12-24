"""An author's or a playlist's list that breaks off is never taken for the whole one."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import app_config
from app.core.api.client import IwaraAPI
from app.core.api.endpoints import ALT_BASE_API, FULL_PAGE
from app.core.download.manager import DownloadManager
from app.core.history import DownloadHistory
from app.core.search.models import SearchFilters
from app.core.search.service import PLAYLIST_SCREEN_PAGES, run_search
from app.core.subscription.store import SubscriptionStore
from app.presentation.downloads.staging import NOTICE_SUCCESS, NOTICE_WARNING, stage, staging_notice
from app.presentation.subscription.text import import_finished, refresh_finished
from app.signal_bus import signal_bus

GONE = "The line went dead"


class Site:
    """Answers like the site: at most ``FULL_PAGE`` rows, for /videos a count that only says "one more"."""

    def __init__(self, amount: int, fail_at: int | None = None):
        self.rows = [{"id": f"v{n:03}", "title": f"Sea {n}", "createdAt": f"2024-01-01T00:{n // 60:02}:{n % 60:02}Z",
                      "rating": "general", "user": {"username": "maker", "name": "Maker"}} for n in range(amount, 0, -1)]
        self.fail_at = fail_at  # a page's number
        self.asked: list[tuple[str, int]] = []
        self.api = api = object.__new__(IwaraAPI)
        api._get_json = self.answer

    def answer(self, url: str, *, params, **_kwargs):
        page, limit = int(params["page"]), min(FULL_PAGE, int(params.get("limit", 32)))
        self.asked.append((url, page))
        if page == self.fail_at:
            raise RuntimeError(GONE)
        rows = self.rows[page * limit:(page + 1) * limit]
        if url.endswith("/following"):
            rows = [{"user": {"id": row["id"], "username": row["id"]}} for row in rows]
        more = (page + 1) * limit < len(self.rows)
        count = (page + 1) * limit + 1 if url.endswith("/videos") and more else len(self.rows)
        return {"count": count, "limit": limit, "page": page, "results": rows}

    def call(self, method: str, *args, **kwargs):
        if method == "get_user_id":
            return "u-1", ""
        if method == "get_user_profile":
            return {"user": {"id": "u-1", "name": "Maker", "username": "maker"}}, ""
        return getattr(self.api, method)(*args, **kwargs)


def ids(rows) -> list[str]:
    return [row.get("id") or row.get("video_id") for row in rows]


class ApiTests(unittest.TestCase):
    def test_a_list_is_read_to_its_end_in_as_few_requests_as_the_site_allows(self):
        for method in ("get_user_videos", "get_playlist_videos"):
            for amount in (0, 7, FULL_PAGE, 166):
                with self.subTest(method, amount=amount):
                    site = Site(amount)
                    videos, error = getattr(site.api, method)("x")
                    self.assertEqual((ids(videos), error), (ids(site.rows), ""))
                    self.assertLessEqual(len(site.asked), amount // FULL_PAGE + 1)

    def test_what_was_read_before_the_break_comes_with_the_reason(self):
        for method in ("get_user_videos", "get_playlist_videos"):
            with self.subTest(method):
                site = Site(166, fail_at=2)
                videos, error = getattr(site.api, method)("x")
                self.assertEqual((ids(videos), error), (ids(site.rows)[:100], GONE))
                self.assertEqual(getattr(Site(166, fail_at=0).api, method)("x"), ([], GONE))

    def test_new_videos_are_read_up_to_the_first_known_one(self):
        site = Site(166)
        videos, error = site.api.get_user_videos("x", known_video_ids={"V100"})
        self.assertEqual((len(videos), error, len(site.asked)), (100, "", 2))

    def test_half_of_the_followed_authors_is_not_whom_one_follows(self):
        site = Site(80, fail_at=1)
        self.assertEqual(site.api.get_user_following("x"), ([], GONE))
        site.api._get_json = lambda url, **kwargs: (Site(80) if url.startswith(ALT_BASE_API) else site).answer(url, **kwargs)
        users, error = site.api.get_user_following("x")
        self.assertEqual((len(users), error), (80, ""))


class ManagerCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.multiple(type(app_config), download_dir=tmp.name, aria2_rpc_enabled=False,
                                         search_limit_enabled=False))
        self.manager = mgr = DownloadManager()
        self.addCleanup(mgr.shutdown, wait=True)
        mgr._watchdog_stop.set()
        mgr.history = DownloadHistory(str(Path(tmp.name) / "history.db"))
        mgr.subscriptions = SubscriptionStore(str(Path(tmp.name) / "subscriptions.db"))
        mgr._validate_subscription_unavailable_items = lambda *_a, **_k: 0
        mgr._subscription_incremental_refresh = lambda: True
        self.log: list[str] = []
        signal_bus.log_message.connect(self.log.append)
        self.addCleanup(signal_bus.log_message.disconnect, self.log.append)

    def online(self, site: Site) -> Site:
        self.manager._api_call = site.call
        return site


class RefreshTests(ManagerCase):
    def refresh(self, source: int) -> dict:
        return self.manager.refresh_subscription_source(source)

    def stored(self, source: int) -> int:
        return self.manager.subscriptions.count_items(source)

    def test_a_first_read_that_breaks_off_starts_again_instead_of_leaving_older_videos_out_for_good(self):
        source = self.manager.subscriptions.add_source("author", "maker", "Maker", "u-1", source_origin="account")
        site = self.online(Site(166, fail_at=2))
        summary = self.refresh(source)
        self.assertEqual((summary["error"], summary["new"], self.stored(source)), (GONE, 0, 0))
        self.assertTrue(any("Maker" in line and GONE in line for line in self.log))
        site.fail_at = None
        summary = self.refresh(source)
        self.assertEqual((summary["error"], summary["new"], self.stored(source)), ("", 166, 166))
        site.asked.clear()
        self.assertEqual(self.refresh(source)["new"], 0)
        self.assertEqual(len(site.asked), 1)  # one page: it holds videos known by now

    def test_a_source_that_is_read_in_full_each_time_keeps_what_came_and_says_so(self):
        for kind, key in (("author", "maker"), ("playlist", "list-1")):
            with self.subTest(kind):
                source = self.manager.subscriptions.add_source(kind, key, "Sea songs", "u-1" if kind == "author" else "")
                site = self.online(Site(166, fail_at=2))
                summary = self.refresh(source)
                self.assertEqual((summary["error"], summary["new"], self.stored(source)), (GONE, 100, 100))
                self.assertEqual(len(summary["new_video_ids"]), 100)
                site.fail_at = None
                self.assertEqual((self.refresh(source)["new"], self.stored(source)), (66, 166))
                site.fail_at = 0  # nothing at all: what is there stays
                summary = self.refresh(source)
                self.assertEqual((summary["error"], summary["total"], self.stored(source)), (GONE, 166, 166))

    def test_the_notice_names_a_source_the_reason_and_what_came_in(self):
        kind, _title, text = refresh_finished({"errors": [{"title": "Maker", "error": GONE}], "new": 0})
        self.assertEqual((kind, "Maker" in text and GONE in text), ("warning", True))
        many = refresh_finished({"errors": [{"title": "Maker", "error": GONE}] * 3, "new": 12})[2]
        self.assertTrue("12" in many and "3" in many and "Maker" in many and GONE in many, many)
        self.assertEqual(refresh_finished({"errors": [{"error": GONE}]})[2], GONE)
        self.assertIn("40", import_finished({"imported": 40, "error": GONE})[2])


class PreviewTests(ManagerCase):
    links = ("https://www.iwara.tv/profile/maker", "https://www.iwara.tv/playlist/list-1")

    def test_the_waiting_list_gets_what_was_read_and_the_notice_says_there_may_be_more(self):
        for link in self.links:
            with self.subTest(link):
                self.online(Site(120, fail_at=1))
                preview = self.manager.preview_listing(link)
                self.assertEqual((len(preview["items"]), preview["error"], preview["incomplete"]), (50, "", GONE))
                self.assertTrue(any(GONE in line for line in self.log))
                result = stage(self.manager, lambda: self.manager.preview_listing(link), direct_single=False)
                notice = staging_notice(result)
                self.assertEqual((notice.kind, notice.review), (NOTICE_WARNING, True))
                self.assertIn(GONE, notice.content)
                self.manager.discard_staged()
                self.online(Site(120))
                result = stage(self.manager, lambda: self.manager.preview_listing(link), direct_single=False)
                self.assertEqual((result["staged"], staging_notice(result).kind), (120, NOTICE_SUCCESS))
                self.manager.discard_staged()

    def test_no_answer_and_an_empty_list_are_told_apart(self):
        for link in self.links:
            with self.subTest(link):
                self.online(Site(0, fail_at=0))
                self.assertEqual(self.manager.preview_listing(link)["error"], GONE)
                self.online(Site(0))
                error = self.manager.preview_listing(link)["error"]
                self.assertTrue(error and GONE not in error)

    def test_a_selection_says_which_playlist_could_not_be_read(self):
        self.online(Site(3, fail_at=0))
        some = [{"id": "other", "title": "Other", "user": {"username": "maker"}}]
        preview = self.manager.preview_selection(some, [self.links[1]])
        self.assertEqual((ids(preview["items"]), preview["error"], preview["incomplete"]), (["other"], "", GONE))
        self.assertEqual(self.manager.preview_selection([], [self.links[1]])["error"], GONE)

    def test_links_that_are_queued_or_marked_at_once_say_so_in_the_log(self):
        for link in self.links:
            with self.subTest(link):
                self.online(Site(120, fail_at=1))
                self.log.clear()
                self.assertEqual(len(self.manager._items_to_mark(link)), 50)
                self.assertTrue(any(GONE in line for line in self.log))
        queued = []
        self.manager._enqueue_video_ids_bulk = lambda rows, **_kwargs: queued.append(len(rows))
        self.log.clear()
        self.manager._enqueue_user("maker")
        self.manager._enqueue_playlist("list-1")
        self.assertEqual((queued, sum(GONE in line for line in self.log)), ([50, 50], 2))


class SearchTests(ManagerCase):
    link = "https://www.iwara.tv/playlist/list-1"

    def test_a_long_playlist_goes_on_after_the_first_screen(self):
        self.online(Site(366))
        screen = FULL_PAGE * PLAYLIST_SCREEN_PAGES
        filters = SearchFilters(keyword=self.link, sort="date")
        first = run_search(filters, "playlists", 0, source="iwara", client=self.manager)
        self.assertEqual(first.error, "")
        self.assertEqual((len(first.videos), first.total, first.next_page, first.last_page), (screen, 366, 1, 1))
        rest = run_search(filters, "playlists", first.next_page, source="iwara", client=self.manager)
        self.assertEqual((len(rest.videos), rest.next_page, rest.current_page, rest.last_page), (366 - screen, None, 1, 1))
        self.assertEqual(len({v.video_id for v in (*first.videos, *rest.videos)}), 366)
        short = Site(12)
        self.online(short)
        only = run_search(filters, "playlists", 0, source="iwara", client=self.manager)
        self.assertEqual((len(only.videos), only.next_page, only.last_page, len(short.asked)), (12, None, 0, 1))

    def test_a_playlist_that_breaks_off_is_an_error_not_a_shorter_playlist(self):
        self.online(Site(166, fail_at=2))
        found = run_search(SearchFilters(keyword=self.link), "playlists", 0, source="iwara", client=self.manager)
        self.assertEqual((found.error, found.videos), (GONE, []))


if __name__ == "__main__":
    unittest.main()
