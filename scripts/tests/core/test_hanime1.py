"""Offline public-page fixtures. No real videos, cookies, source tokens or account."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from app.config import app_config
from app.core import hanime1 as h, site
from app.core.download import media
from app.core.download.manager import DownloadManager
from app.core.download.task_queue import TaskQueueStore
from app.core.download.url_intake import normalized_link
from app.core.hanime1 import client, parsing
from app.core.hanime1.catalog import MAX_TAGS, Refinements
from app.core.history import DownloadHistory
from app.core.models import DownloadTask, TaskStatus
from app.core.nfo import build_nfo_text
from app.core.playback import positions, preview_stream
from app.core.remote import protocol
from app.core.repair.matching import format_repair_filename, parse_manual_video_link
from app.core.rules import default_rule_payload
from app.core.search.models import SearchFilters
from app.core.search.service import run_search
from app.presentation.clipboard_links import copied_link
from app.presentation.downloads.staging import video_payload
from app.presentation.downloads.task_text import task_meta_text
from app.presentation.history import library
from app.presentation.media.cards import video_card

KEY = "hanime1-42"
URL = "https://hanime1.me/watch?v=42"
COVER = "https://img.hanime1.me/cover.jpg?signature=temporary"
FILE = "https://vdownload.hembed.com/video.mp4?signature=temporary"
ALT = "https://vstream.hembed.com/low.mp4"


def card(link, title="A &amp; B"):
    return f"""
    <div class="video-item-container">
      <a class="video-link" href="{link}"><img class="main-thumb" data-src="{COVER}"></a>
      <div class="title">{title}</div><div class="subtitle"><a>Creator</a></div>
      <span class="duration">01:02:03</span><span class="stat-item">1.2萬</span>
      <span class="stat-item"><i>thumb_up</i> 97%</span><span class="subtitle-time">• 2個月前</span>
    </div>"""


FORM = """
<form id="hentai-form"><div class="modal-body">
<h5>属性</h5>
<label><input type="checkbox" name="tags[]" value="中文字幕">Translated</label>
<label><input type="checkbox" name="tags[]" value="音樂"></label>
<label><input type="checkbox" name="genre" value="MMD"></label>
<label><input type="hidden" name="tags[]" value="ignore"></label>
<h5>场景</h5>
<label><input type="checkbox" name="tags[]" value="音樂"></label>
<label><input type="checkbox" name="tags[]" value="教室"></label>
</div></form><div class="modal-body"><h5>Unrelated</h5>
<label><input type="checkbox" name="tags[]" value="ad"></label></div>"""
SEARCH = f"""
<div class="search-rows-wrapper">
  {card('/watch?v=42')}{card(URL)}{card('https://elsewhere.invalid/watch?v=6')}
  {card('/watch?v=99')}{card('/watch?v=4', '')}
</div>
<ul class="pagination"><li><a href="/search?page=2">2</a></li>
  <li><a href="?page=9">Last</a></li></ul>"""
DETAIL = f"""
<meta property="og:url" content="{URL}"><meta property="og:video:duration" content="3723">
<div id="shareBtn-title">A &amp; B</div><a id="video-artist-name">Creator</a>
<div class="video-description-panel"><div class="hidden-xs">9,012 views 2026-01-02</div></div>
<div class="video-caption-text">A description<script>ignore()</script></div>
<span id="video-like-btn">Like (123)</span>
<div class="single-video-tag"><a href="/search?tags%5B%5D=MMD">#MMD (18)</a></div>
<div class="single-video-tag"><a href="/search?tags[]=MMD">MMD</a></div>
<div class="single-video-tag" data-toggle="modal"><a>Add tag</a></div>
<div class="single-video-tag"><a href="https://ads.invalid/search?tags[]=ad">ad</a></div>
<video id="player" poster="{COVER}">
  <source size="480" src="{ALT}"><source size="1080p" src="{FILE}">
  <source size="2160" src="https://ads.invalid/link.mp4">
</video>
<div id="playlist-scroll">{card(URL)}{card('/watch?v=43')}</div>
<div id="related-tabcontent">{card('/watch?v=48')}</div>"""
DOWNLOAD = f"""<table>
<tr><td>1</td><td>1080p</td><td><a data-url="{FILE}">Save</a></td></tr>
<tr><td>2</td><td>480P</td><td><a href="{ALT}">Save</a></td></tr>
<tr><td>3</td><td>2160p</td><td><a href="https://elsewhere.invalid/ad.mp4"></a></td></tr>
</table>"""


class PageTests(unittest.TestCase):
    def test_strict_links_and_identity(self):
        for link in (URL, "http://www.hanime1.me/download?f=1&v=42#extra"):
            self.assertEqual(h.key_from_url(link), KEY)
            self.assertEqual(parse_manual_video_link(link), (KEY, ""))
        self.assertEqual(h.native_id(KEY), "42")
        self.assertEqual(site.video_url(KEY, "ai"), URL)
        self.assertIn("iwara.ai/video/42", site.video_url("42", "ai"))
        for value in ("42", "/watch?v=42", URL + "&v=8", URL + "x", "https://hanime1.me/watch?v=0",
                      "https://hanime1.me.example/watch?v=42", "https://user@hanime1.me/watch?v=42",
                      "https://hanime1.me:7777/watch?v=42", "https://hanime1.me/search?v=42"):
            self.assertEqual(h.key_from_url(value), "", value)
        self.assertEqual(h.filename_key("2026_Name_hanime1-42_1080"), KEY)
        self.assertEqual(h.filename_key("hanime1-42x"), "")
        self.assertEqual(h.filename_key("hanime1-42_hanime1-5"), "")

    def test_media_allowlist(self):
        self.assertEqual(h.media_url(FILE, video=True), FILE)
        self.assertEqual(h.media_url("//img.hanime1.me/art.jpg"), "https://img.hanime1.me/art.jpg")
        for value in ("file:///video.mp4", "http://hembed.com/a.mp4", "https://otherhembed.com/a.mp4",
                      "https://a.hembed.com:44/a.mp4", "https://a@hembed.com/v.mp4", COVER,
                      "https://hembed.com.evil.invalid/1.mp4", "https://127.0.0.1/v.mp4"):
            self.assertFalse(h.media_url(value, video=True), value)

    def test_search_pagination_and_card_fields(self):
        result = parsing.parse_search(SEARCH, 0)
        self.assertEqual([v.video_id for v in result.videos], [KEY, "hanime1-99"])
        video = result.videos[0]
        self.assertEqual((video.source_kind, video.source_url, video.download_video_id), ("hanime1", URL, KEY))
        self.assertEqual((video.title, video.duration, video.author_name, video.views), ("A & B", 3723, "Creator", 12000))
        self.assertEqual(video.thumbnail_url, COVER)
        self.assertEqual((video.approval_percent, video.likes, video.published_ago), (97, 0, "2個月前"))
        self.assertIn("97%", video_card(video).meta)
        self.assertEqual(video_card(video).subtitle, "Creator")
        self.assertIsNone(parsing.parse_search(SEARCH.replace("97%", "101%"), 0).videos[0].approval_percent)
        self.assertEqual((result.has_more, result.next_page, result.last_page), (True, 1, 8))
        self.assertFalse(parsing.parse_search(SEARCH, 8).has_more)

    def test_empty_result_is_distinct_from_changed_layout_or_challenge(self):
        self.assertEqual(parsing.parse_search('<div class="search-rows-wrapper"></div>', 0).videos, [])
        for fragment in ("<html>verification required</html>",
                         '<div class="search-rows-wrapper"><a href="/watch?v=1">changed</a></div>'):
            with self.assertRaises(h.HanimeError):
                parsing.parse_search(fragment, 0)
        with self.assertRaises(h.HanimeError):
            parsing.parse_detail(DETAIL, "hanime1-80")
        with self.assertRaises(h.HanimeError):
            parsing.parse_detail("<html></html>", KEY)

    def test_native_filters_and_reuse_of_form_without_an_additional_request(self):
        filters = Refinements(("中文字幕", " 音樂 ", "音樂"), True, "2025 年 2 月", "10 分鐘 +")
        with patch.object(client, "_page", return_value=FORM + SEARCH) as page, \
                patch.object(client, "_catalog", (0, ())), patch.object(client, "enabled", return_value=True):
            client.search(SearchFilters(genre="MMD", sort="watching", hanime=filters), 1)
            self.assertEqual(client.tag_groups(), (("属性", ("中文字幕", "音樂")), ("场景", ("教室",))))
            page.assert_called_once_with("/search", {"genre": "MMD", "sort": "他們在看", "tags[]": ["中文字幕", "音樂"],
                                                    "broad": "on", "date": "2025 年 2 月", "duration": "10 分鐘 +",
                                                    "page": 2})
            with patch.object(client, "enabled", return_value=False), self.assertRaises(h.HanimeError):
                client.tag_groups()
            page.assert_called_once()

    def test_catalog_retries_after_failure_and_ignores_invalid_conditions(self):
        with patch.object(client, "_page", side_effect=[SEARCH, FORM]) as page, \
                patch.object(client, "_catalog", (0, ())), patch.object(client, "enabled", return_value=True):
            with self.assertRaises(h.HanimeError):
                client.tag_groups()
            self.assertEqual(len(client.tag_groups()), 2)
            self.assertEqual(page.call_count, 2)
        for invalid in ("1989 年", "2025 年 0 月", "2025 年 13 月", "9999 年", "yesterday"):
            self.assertEqual(Refinements(("", "a\nb", "x" * 65), True, invalid, "90 minutes").params(), {})
        self.assertEqual(len(Refinements(tuple(map(str, range(400)))).tags), MAX_TAGS)
        self.assertEqual(Refinements(("B", "B", "A"), False, "1990 年").params(),
                         {"tags[]": ["B", "A"], "date": "1990 年"})

    def test_detail_playlist_related_and_stable_fields(self):
        d = parsing.parse_detail(DETAIL, KEY)
        self.assertEqual(d.video.tags, ("MMD",))
        self.assertEqual((d.video.published_at, d.video.views, d.video.likes), ("2026-01-02", 9012, 123))
        self.assertEqual(d.body, "A description")
        self.assertEqual([v.video_id for v in d.series], ["hanime1-43"])
        self.assertEqual([v.video_id for v in d.related], ["hanime1-48"])
        self.assertEqual(d.sources, {"1080": FILE, "480": ALT})
        self.assertNotIn("signature=", json.dumps(d.metadata()))
        self.assertEqual(d.metadata()["source_url"], URL)
        self.assertEqual(d.metadata()["file"], {"duration": 3723})

    def test_choose_an_actual_offered_quality(self):
        links = parsing.parse_downloads(DOWNLOAD)
        self.assertEqual(links, {"1080": FILE, "480": ALT})
        for choice in ("auto", "Source", "1080", "2160"):
            self.assertEqual(h.pick_quality(links, choice), (FILE, "1080"))
        for choice in ("720", "540", "480", "360"):
            self.assertEqual(h.pick_quality(links, choice), (ALT, "480"))
        with self.assertRaises(h.HanimeError):
            h.pick_quality({}, "Source")

    def test_opt_in_disabled_and_sfw_do_not_contact_the_site(self):
        with patch.object(type(app_config), "hanime1_enabled", False), patch.object(client.cloudscraper, "create_scraper") as make:
            with self.assertRaises(h.HanimeError):
                client.detail(KEY)
            self.assertIsNone(copied_link(URL))
            with self.assertRaises(ValueError):
                normalized_link(URL)
            make.assert_not_called()
        with patch.object(client, "search") as search:
            result = run_search(SearchFilters(rating="general"), "videos", 0, source=h.SOURCE, client=None)
            self.assertTrue(result.error)
            search.assert_not_called()

    @patch.object(client, "_page", return_value=SEARCH)
    def test_search_parameters_and_video_link(self, page):
        result = run_search(SearchFilters(keyword="  Q ", genre="MMD", sort="weekly"), "videos", 2,
                            source=h.SOURCE, client=None)
        self.assertFalse(result.error)
        page.assert_called_once_with("/search", {"query": "Q", "genre": "MMD", "sort": "本週排行", "page": 3})
        page.return_value = DETAIL
        self.assertEqual(client.search(SearchFilters(keyword=URL + "&tracking=1"), 0).videos[0].video_id, KEY)
        page.assert_called_with("/watch", {"v": "42"})
        with self.assertRaises(h.HanimeError):
            client.search(SearchFilters(keyword=h.ROOT + "/browse"), 0)

    def test_no_redirects_or_unexpected_content(self):
        for status, mime in ((302, "video/mp4"), (200, "text/html"), (206, "image/png")):
            response = Mock(status_code=status, headers={"Content-Type": mime})
            with patch.object(client, "_session") as session:
                session.return_value.get.return_value = response
                with self.assertRaises(h.HanimeError):
                    client.fetch_media(KEY, FILE, video=True)
            response.close.assert_called_once()

    def test_verification_response_is_not_an_empty_page_or_a_retry(self):
        with patch.object(client, "_session") as session:
            session.return_value.get.return_value.__enter__.return_value = SimpleNamespace(status_code=403, headers={})
            with self.assertRaises(h.HanimeError) as caught:
                client.detail(KEY)
            self.assertIn("Hanime1", str(caught.exception))
            session.return_value.get.assert_called_once()
            self.assertFalse(session.return_value.get.call_args.kwargs["allow_redirects"])


class DownloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.multiple(type(app_config), hanime1_enabled=True, download_dir=tmp.name,
                                         aria2_rpc_enabled=False, preferred_quality="Source", playback_resume_enabled=True))
        self.manager = mgr = DownloadManager()
        self.addCleanup(mgr.shutdown, wait=True)
        mgr._watchdog_stop.set()
        mgr.history = DownloadHistory(str(self.root / "test.db"))
        mgr._api_call = Mock(side_effect=AssertionError("unexpected Iwara API request"))
        mgr.api.scraper.get = Mock(side_effect=AssertionError("unexpected Iwara media request"))
        mgr._current_token = Mock(return_value="private-iwara-token")
        mgr._try_activate = Mock()
        mgr._start_downloading = Mock()
        self.rule = dict(default_rule_payload(), filename_template="{title}", download_video_file=True,
                         download_thumbnail=True, collect_nfo_info=True, record_to_history=True,
                         mark_submitted_as_downloaded=False, filter_enabled=False)
        mgr._rule_payload_for_id = Mock(return_value=self.rule)
        self.detail = parsing.parse_detail(DETAIL, KEY)
        self.pages = self.enterContext(patch.object(client, "_page", side_effect=lambda path, params: {
            "/watch": DETAIL, "/search": SEARCH, "/download": DOWNLOAD,
        }[path]))

    def tearDown(self):
        self.manager._api_call.assert_not_called()
        self.manager.api.scraper.get.assert_not_called()
        self.manager._current_token.assert_not_called()

    def test_paste_and_marks_do_not_send_a_url_to_iwara(self):
        mgr = self.manager
        with patch("app.presentation.clipboard_links.current_rating", return_value="all"):
            self.assertEqual(copied_link(URL + "&unrelated=1").key, KEY)
        with patch("app.presentation.clipboard_links.current_rating", return_value="general"):
            self.assertIsNone(copied_link(URL))
        for url in ("https://hanime1.me/watch", h.ROOT + "/search", "https://other.invalid/watch?v=42"):
            self.assertIsNone(mgr._items_to_mark(url))
            mgr._parse_and_enqueue(url)
        self.assertFalse(mgr.get_tasks())
        mgr._parse_and_enqueue(URL + "&tracking=1")
        task, = mgr.get_tasks()
        self.assertEqual((task.video_id, task.url), (KEY, URL))
        mgr._parse_and_mark_downloaded(h.ROOT + "/download?v=42")
        record = mgr.history.get_record(KEY, include_raw=True)
        self.assertEqual((record["title"], record["source_url"]), ("A & B", URL))
        self.assertNotIn("signature=", json.dumps(record))
        self.assertFalse(mgr.history.is_downloaded("42"))
        self.assertEqual(mgr._diagnosis_video_id(URL), (KEY, ""))
        self.assertEqual(mgr._diagnose_online(KEY, "", {})[0]["level"], "ok")

    def test_disabled_nas_rejects_staging_even_from_an_enabled_client(self):
        mgr = self.manager
        payload = video_payload(self.detail.video)
        preview = mgr.preview_videos([payload])
        with patch.object(type(app_config), "hanime1_enabled", False):
            self.assertTrue(mgr.preview_videos([payload])["error"])
            self.assertEqual(mgr.stage_preview(preview, direct_single=True)["staged"], 0)
            self.assertEqual(mgr.get_tasks(), [])

    def test_staging_transfer_history_and_nfo_are_scoped_to_source(self):
        mgr = self.manager
        mgr.history.add_downloaded("42")
        payload = video_payload(self.detail.video)
        preview = mgr.preview_selection([payload, payload], [])
        self.assertEqual(len(preview["items"]), 1)
        self.assertEqual(mgr.stage_preview(preview)["staged"], 1)
        self.assertEqual(mgr.confirm_staged()["queued"], 1)
        task, = mgr.get_tasks()
        mgr._resolve_task_impl(task.task_id)
        mgr._start_downloading.assert_called_once_with(task.task_id)
        self.assertEqual((task.download_url, task.quality, task.url), (FILE, "1080", URL))
        self.assertIn(KEY, task.filename)
        self.assertNotIn("signature=", json.dumps(protocol.encode(task)))
        store = TaskQueueStore(str(self.root / "tasks.json"))
        store.save([task])
        self.assertNotIn("signature=", Path(store.path).read_text())
        restored, = store.load()
        self.assertEqual((restored.video_id, restored.url, restored.download_url), (KEY, URL, ""))
        self.assertEqual(mgr._aria2_options("temp", video_id=KEY)["header"], ["Referer: " + URL])

        def get(url, **kwargs):
            self.assertEqual(kwargs["headers"], {"Referer": URL})
            self.assertFalse(kwargs["allow_redirects"])
            data, mime = {FILE: (b"sample video", "video/mp4"), COVER: (b"art", "image/jpeg")}[url]
            return Mock(status_code=200, headers={"Content-Type": mime, "Content-Length": str(len(data))},
                        iter_content=lambda chunk_size: iter([data]))

        with patch.object(client, "_session", return_value=SimpleNamespace(get=get)):
            mgr._download_task(task.task_id)
        self.assertEqual(task.status, TaskStatus.COMPLETED, task.error_msg)
        self.assertEqual(Path(task.file_path).read_bytes(), b"sample video")
        self.assertEqual(Path(task.thumbnail_path).read_bytes(), b"art")
        xml = ElementTree.parse(Path(task.file_path).with_suffix(".nfo"))
        self.assertEqual(xml.findtext("source"), "hanime1")
        self.assertEqual(xml.findtext("source_url"), URL)
        self.assertEqual(xml.find("uniqueid").attrib["type"], "hanime1")
        self.assertEqual(xml.findtext("uniqueid"), "42")
        self.assertIsNone(xml.find("iwaraid"))
        saved = mgr.history.get_record(KEY, include_raw=True)
        self.assertEqual((saved["source_site"], saved["native_id"]), ("hanime1", "42"))
        self.assertEqual(json.loads(saved["tags_json"]), ["MMD"])
        self.assertEqual((saved["source_url"], saved["quality"]), (URL, "1080"))
        restored_video = library.record_video(saved)
        self.assertEqual((restored_video.source_kind, restored_video.source_url), (h.SOURCE, URL))
        self.assertIn("Hanime1", library.record_line(saved))
        self.assertIn("Hanime1", library.record_title(saved))
        self.assertIn("Hanime1", task_meta_text(task))
        self.assertNotIn("signature=", json.dumps(saved))
        self.assertTrue(mgr.history.is_downloaded("42"))

    def test_quality_preferences_are_independent_of_each_other_and_of_iwara(self):
        proxy = Mock()
        proxy.register.return_value = "sample"
        with patch.multiple(type(app_config), hanime1_preview_quality="720", hanime1_download_quality="1080",
                            preferred_quality="360"), patch.object(preview_stream, "get_proxy", return_value=proxy):
            self.assertEqual(media.download_quality(KEY), "1080")
            self.assertEqual(media.download_quality("42"), "360")
            self.assertEqual(preview_stream.open_stream(None, KEY).quality, "480")
            self.assertEqual(preview_stream.open_stream(None, KEY, "1080").quality, "1080")

    def test_refreshed_signature_resumes_without_using_old_bytes_for_a_different_quality(self):
        from app.core.download.integrity import write_resume_meta

        mgr = self.manager
        mgr._parse_and_enqueue(URL)
        task, = mgr.get_tasks()
        mgr._resolve_task_impl(task.task_id)
        partial = self.root / "partial"
        partial.write_bytes(b"first")
        write_resume_meta(str(partial), mgr._resume_source(task), 10)
        with patch.object(client, "download", return_value=(FILE.replace("temporary", "renewed"), "1080")):
            mgr._resolve_task_impl(task.task_id)
        with patch("app.core.download.transfer.open_video") as fetch:
            _, offset = mgr._open_download_response(task, task.task_id, str(partial))
            self.assertEqual(offset, 5)
            self.assertEqual(fetch.call_args.args[-1], {"Range": "bytes=5-"})
            task.quality = "480"
            _, offset = mgr._open_download_response(task, task.task_id, str(partial))
            self.assertEqual(offset, 0)
            self.assertEqual(fetch.call_args.args[-1], {})
            self.assertFalse(partial.exists())

    def test_repair_finds_the_namespaced_key_and_retains_it_with_a_title_only_rule(self):
        from app.core.repair.candidate_index import RepairCandidateIndex

        path = self.root / "Sample_hanime1-42.mp4"
        path.write_bytes(b"media")
        mgr = self.manager
        self.assertEqual(mgr._find_existing_local_file(KEY), str(path))
        self.assertIsNone(mgr._find_existing_local_file("42"))
        item = mgr._scan_repair_file(str(path), record=None, candidate_index=RepairCandidateIndex([]),
                                     filename_template="{title}", output_root=str(self.root), move_to_output=False)
        self.assertEqual((item["video_id"], item["status"]), (KEY, "ready"))
        self.assertEqual(item["cached_meta"]["source_url"], URL)
        self.assertIn(KEY, format_repair_filename("{title}", item["cached_meta"], str(path)))
        repaired = format_repair_filename("{id}/{title}", item["cached_meta"], str(path))
        self.assertEqual(h.filename_key(Path(repaired).stem), KEY)
        self.assertNotIn("signature=", json.dumps(item))
        task = mgr._repair_task(KEY, item["metadata"], item["cached_meta"], URL, str(path))
        with patch("app.core.download.artifacts.open_cover") as fetch:
            fetch.return_value = Mock(status_code=200, iter_content=lambda chunk_size: iter([b"art"]))
            self.assertTrue(mgr._download_thumbnail(task))
            fetch.assert_called_once_with(mgr, KEY, COVER)

    def test_file_identity_survives_truncation_misleading_titles_and_duplicate_copies(self):
        manager = self.manager
        longest = h.PREFIX + "123456789012345678"
        title = "hanime1-99 " + "景色" * 140
        for template in ("{title}", "{id}/{title}", "{author}/{title}_{id}_{title}", "{id}_{title}"):
            name = manager._build_output_relative_path(
                title=title, author="Author" * 20, video_id=longest, published_at="2025-01-01", quality="720",
                likes=0, views=0, comments=0, duration=0, slug="", rating="ecchi", filename_template=template,
            )
            self.assertEqual(h.filename_keys(Path(name).stem), {longest})
            self.assertLessEqual(len(Path(name).name.encode()), 255)
            self.assertLessEqual(manager._windows_path_length(str(self.root / name)), 240)
        for filename in ("A_hanime1-42.mp4", "B_HANIME1-42.mp4", "hanime1-43_hanime1-44.mp4"):
            (self.root / filename).write_bytes(b"media")
        self.assertEqual(manager._get_existing_file_index()[KEY], "")
        self.assertIsNone(manager._find_existing_local_file(KEY))
        self.assertIsNone(manager._find_existing_local_file("hanime1-43"))

    def test_disabled_hanime_cannot_be_queued_through_quality_upgrade(self):
        path = self.root / "sample_hanime1-42.mp4"
        path.write_bytes(b"media")
        self.manager.history.upsert_downloaded({"video_id": KEY, "quality": "480", "file_path": str(path)})
        self.assertEqual(self.manager.upgradable_ids(), [KEY])
        with patch.object(h, "enabled", return_value=False):
            self.assertFalse(self.manager.upgradable_ids())
            result = self.manager.upgrade_quality([KEY], force=True)
            self.assertEqual((result["queued"], result["disabled"]), (0, 1))
        self.pages.assert_not_called()

    def test_segmented_and_single_requests_use_the_public_session(self):
        from .test_segmented_download import _Server, SIZE

        task = DownloadTask("t", URL, KEY, file_id="example", download_url=FILE, quality="1080",
                            status=TaskStatus.DOWNLOADING, file_path=str(self.root / "test.mp4"))
        self.manager._tasks["t"] = task
        self.manager._complete_task = Mock()
        server = _Server(b"x" * SIZE)

        def get(url, **kwargs):
            self.assertEqual(set(kwargs["headers"]) - {"Range"}, {"Referer"})
            self.assertEqual(kwargs["headers"]["Referer"], URL)
            response = server.get(url, **kwargs)
            response.headers["Content-Type"] = "video/mp4"
            return response

        with patch.object(client, "_session", return_value=SimpleNamespace(get=get)):
            self.manager._download_task_native("t", task.file_path, task.file_path + "_temp", connections=4)
        self.manager._complete_task.assert_called_once_with("t")
        self.assertEqual(len([r for r in server.requests if r]), 4)
        self.assertEqual(Path(task.file_path).read_bytes(), server.data)

    def test_preview_renews_in_the_same_session_without_credentials(self):
        from app.core.playback.stream_proxy import open_upstream

        proxy = Mock()
        proxy.register.return_value = "http://127.0.0.1:1234/s/example"
        api = SimpleNamespace(token="private-iwara-token")
        self.pages.side_effect = [DETAIL, DETAIL.replace("temporary", "renewed")]
        with patch.object(preview_stream, "get_proxy", return_value=proxy):
            stream = preview_stream.open_stream(api, KEY, "1080")
        source, = proxy.register.call_args.args
        self.assertEqual((stream.quality, stream.qualities), ("1080", ("1080", "480")))
        self.assertNotIn("signature=", stream.url)
        first = Mock(status_code=403, headers={})
        second = Mock(status_code=206, headers={"Content-Type": "video/mp4"})
        public = Mock()
        public.get.side_effect = [first, second]
        with patch.object(client, "_session", return_value=public):
            self.assertIs(open_upstream(None, source, "bytes=42-", False), second)
        first.close.assert_called_once()
        for call in public.get.call_args_list:
            self.assertEqual(call.kwargs["headers"], {"Range": "bytes=42-", "Referer": URL})
        self.assertIn("renewed", public.get.call_args.args[0])

    def test_cover_range_and_missing_library_cover(self):
        mgr = self.manager
        task = DownloadTask("t", URL, KEY, download_url=FILE)
        with patch.object(client, "_session") as session:
            session.return_value.get.return_value = Mock(status_code=206, headers={"Content-Type": "video/mp4"})
            media.open_video(mgr, task, {"Range": "bytes=2-", "Authorization": "ignore", "Cookie": "ignore"})
            self.assertEqual(session.return_value.get.call_args.kwargs["headers"], {"Range": "bytes=2-", "Referer": URL})
        self.assertEqual(mgr.cache_subscription_thumbnail(KEY, ""), "")
        with patch.object(mgr.search_image_cache, "get_or_fetch", return_value="art") as fetch:
            self.assertEqual(mgr.cache_search_image("video", KEY, COVER), "art")
            self.assertIsInstance(fetch.call_args.kwargs["session"], client.CoverSession)
            self.assertEqual(mgr.cache_search_image("video", KEY, "https://other.invalid/p.jpg"), "")

    def test_positions_and_quality_upgrades_do_not_confuse_sites(self):
        with patch.object(positions, "_cache", {}), patch.object(positions, "_path", return_value=str(self.root / "resume.json")):
            positions.remember(KEY, 45000, 300000)
            positions.remember("42", 90000, 300000)
            positions._cache = None  # Reopen the on-device file just as a new instance would.
            self.assertEqual(positions.resume_position("42"), 90000)
            self.assertEqual(positions.resume_position(KEY), 45000)
            positions.remember(KEY, 299000, 300000)
            positions._cache = None
            self.assertEqual(positions.resume_position("42"), 90000)
            self.assertEqual(positions.resume_position(KEY), 0)
        task = DownloadTask("t", URL, KEY, replace_path="/example", replace_quality="1080")
        self.assertTrue(self.manager._upgrade_not_better(task, "720"))
        self.assertFalse(self.manager._upgrade_not_better(task, "2160"))
        iwara = ElementTree.fromstring(build_nfo_text(DownloadTask("i", site.video_url("42"), "42"), []))
        self.assertEqual((iwara.findtext("source"), iwara.findtext("iwaraid")), ("iwara", "42"))
