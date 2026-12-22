"""Hanime1 media identities, downloads, playback and library integration."""
from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from app.config import app_config
from app.core import hanime1 as h
from app.core import site
from app.core.download import media
from app.core.download.manager import DownloadManager
from app.core.download.task_queue import TaskQueueStore
from app.core.hanime1 import client, parsing
from app.core.history import DownloadHistory
from app.core.models import DownloadTask, TaskStatus
from app.core.nfo import build_nfo_text
from app.core.playback import positions, preview_stream
from app.core.remote import protocol
from app.core.repair.matching import format_repair_filename
from app.core.rules import default_rule_payload
from app.presentation.clipboard_links import copied_link
from app.presentation.downloads.staging import video_payload
from app.presentation.downloads.task_text import task_meta_text
from app.presentation.history import library
from scripts.tests.core.hanime_fixtures import COVER, DETAIL, DOWNLOAD, FILE, KEY, SEARCH, URL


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
        waiting = next(t for t in mgr.get_tasks() if t.status == TaskStatus.STAGED)
        self.assertEqual((mgr.cancel_all_active(), mgr.cancel_task(waiting.task_id)), (0, False))
        self.assertEqual(waiting.status, TaskStatus.STAGED)  # not "stopping" for ever, and queued by a restart
        self.assertEqual(mgr.confirm_staged()["queued"], 1)
        task, = mgr.get_tasks()
        mgr._resolve_task_impl(task.task_id)
        mgr._start_downloading.assert_called_once_with(task.task_id)
        self.assertEqual((task.download_url, task.quality, task.url), (FILE, "1080", URL))
        self.assertIn(KEY, task.filename)
        self.assertNotIn("signature=", json.dumps(protocol.encode(task)))
        store = TaskQueueStore(str(self.root / "tasks.json"))
        store.save([task])
        self.assertNotIn("signature=", Path(store.path).read_text(encoding="utf-8"))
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

    def test_missing_likes_stay_distinct_from_zero_in_downloads_history_and_export(self):
        from app.presentation.media.detail_info import meta_text

        missing = DETAIL.replace("Like (123)", "Like")
        zero = DETAIL.replace("Like (123)", "Like (0)")
        first = parsing.parse_detail(missing, KEY)
        second = parsing.parse_detail(zero, KEY)
        self.assertIsNone(first.metadata()["numLikes"])
        self.assertEqual(second.metadata()["numLikes"], 0)
        self.assertNotEqual(meta_text(first.video, "video"), meta_text(second.video, "video"))
        self.assertIsNone(video_payload(first.video)["numLikes"])
        self.pages.side_effect = lambda path, params: {"/watch": missing, "/download": DOWNLOAD}[path]
        mgr = self.manager
        mgr.stage_preview(mgr.preview_selection([video_payload(first.video)], []))
        mgr.confirm_staged()
        task, = mgr.get_tasks()
        mgr._resolve_task_impl(task.task_id)
        self.assertFalse(task.likes_known)
        queue = TaskQueueStore(str(self.root / "queue.json"))
        queue.save([task])
        self.assertFalse(queue.load()[0].likes_known)
        for key, count in [(KEY, None), ("hanime1-43", 0)]:
            mgr.history.upsert_downloaded({"video_id": key, "likes": count})
        nas = DownloadHistory(str(self.root / "nas.db"))
        self.assertEqual(nas.import_records(mgr.history.list_records()), 2)
        records = [nas.get_record(key) for key in (KEY, "hanime1-43")]
        self.assertEqual([library.record_video(row).like_count for row in records], [None, 0])
        self.assertEqual([library.count_text(row["likes"]) for row in records], ["—", "0"])
        path = self.root / "export.csv"
        library.write_history_csv(str(path), records)
        with path.open(encoding="utf-8-sig") as stream:
            self.assertEqual([row["likes"] for row in csv.DictReader(stream)], ["", "0"])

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
        from .test_segmented_download import SIZE, _Server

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
