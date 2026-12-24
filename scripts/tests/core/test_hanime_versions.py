"""Hanime1 films with several versions, and with a file for either Chinese subtitles."""
from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.config import app_config
from app.core import hanime1 as h
from app.core import nfo, site
from app.core.download.paths import DownloadPathMixin
from app.core.download.url_intake import normalized_link
from app.core.hanime1 import client, parsing, social
from app.core.html_dom import _parse_tree
from app.core.media_identity import normalize_record, record_site
from app.core.media_sources import source_for
from app.core.models import DownloadTask, TaskStatus
from app.core.repair.matching import parse_manual_video_link
from app.presentation.downloads.staging import video_payload
from scripts.tests.core import test_hanime_downloads
from scripts.tests.core.hanime_fixtures import (ALT, DETAIL, DOWNLOAD, DOWNLOAD_VERSIONS, FILE, KEY, MAIN_FILE, OTHER_ALT,
                                                OTHER_FILE, OTHER_KEY, OTHER_URL, SUBTITLED, URL, VERSIONED,
                                                VERSIONED_OTHER, switcher)


class KeyTests(unittest.TestCase):
    def test_a_version_has_the_sites_own_name_in_its_key_and_link(self):
        self.assertEqual(h.key_from_url(OTHER_URL), OTHER_KEY)
        self.assertEqual(h.watch_url(OTHER_KEY), OTHER_URL)
        self.assertEqual((h.native_id(OTHER_KEY), h.version(OTHER_KEY), h.film_key(OTHER_KEY)), ("42", "v1", KEY))
        self.assertEqual((h.version(KEY), h.film_key(KEY), h.film_key("42")), ("", KEY, ""))
        for link in (URL + "&var=main", URL + "&var=", URL + "&var=unknown", URL + "&var=v0"):
            self.assertEqual(h.key_from_url(link), KEY, link)  # the site shows the main one
        self.assertEqual(h.version_key(OTHER_KEY, "main"), KEY)
        self.assertEqual(h.version_key(KEY, "../v1"), "")
        self.assertEqual(h.native_id(KEY + "-v1x"), "")
        self.assertEqual(h.native_id(KEY + "-"), "")
        self.assertEqual(site.video_url(OTHER_KEY, "tv"), OTHER_URL)
        self.assertEqual(parse_manual_video_link(OTHER_URL), (OTHER_KEY, ""))
        self.assertEqual(source_for(OTHER_KEY).key, h.SOURCE)
        with patch.object(type(app_config), "hanime1_enabled", True):
            self.assertEqual(normalized_link("hanime1.me/watch?v=42&var=v1&list=9"), OTHER_URL)
            self.assertEqual(normalized_link(OTHER_KEY), OTHER_URL)

    def test_the_file_name_of_a_version_is_not_read_as_the_film(self):
        self.assertEqual(h.filename_key("2026_Name_hanime1-42-v1_1080"), OTHER_KEY)
        self.assertEqual(h.filename_key("hanime1-42-v1080"), KEY)
        self.assertEqual(h.keyed_stem("Name_hanime1-42", OTHER_KEY), "Name_hanime1-42-v1")
        self.assertEqual(h.keyed_stem("Name_hanime1-42-v1", KEY), "Name_hanime1-42")
        stats = dict(likes=0, views=0, comments=0, duration=0, slug="", rating="ecchi", quality="1080")
        for title in ("Same title", "Same title " * 40):
            names = [DownloadPathMixin()._build_output_relative_path(
                title=title, author="A", video_id=key, published_at="2026-01-02", filename_template="{title}", **stats)
                for key in (KEY, OTHER_KEY)]
            self.assertEqual([h.filename_key(name.removesuffix(".mp4")) for name in names], [KEY, OTHER_KEY])

    def test_records_of_two_versions_stay_apart(self):
        row = {"video_id": OTHER_KEY, "source_site": h.SOURCE, "native_id": "42", "source_url": OTHER_URL}
        self.assertEqual(normalize_record(row)["video_id"], OTHER_KEY)
        self.assertEqual(normalize_record(row)["source_url"], OTHER_URL)
        self.assertEqual(record_site(row), h.SOURCE)
        # A link to the film is the page the version is on; one to another version is not.
        self.assertEqual(normalize_record({**row, "source_url": URL})["source_url"], OTHER_URL)
        self.assertIsNone(normalize_record({**row, "source_url": URL + "&var=v2"}))
        self.assertIsNone(normalize_record({"video_id": KEY, "source_url": OTHER_URL}))
        self.assertIsNone(normalize_record({**row, "native_id": "43"}))

    def test_the_nfo_names_one_key(self):
        for key, url in ((KEY, URL), (OTHER_KEY, OTHER_URL)):
            text = nfo.build_nfo_text(DownloadTask("1", url, key, title="A & B"), [])
            self.assertEqual(nfo.parse_nfo_text(text).video_keys, (key,))


class PageTests(unittest.TestCase):
    def test_each_version_has_its_name_length_and_files(self):
        film = parsing.parse_detail(VERSIONED, KEY)
        self.assertEqual([(v.key, v.name, v.duration) for v in film.versions],
                         [(KEY, "通常版", 3723), (OTHER_KEY, "Side B", 60)])
        self.assertEqual((film.video.video_id, film.video.title, film.sources), (KEY, "A & B", {"1080": MAIN_FILE, "480": ALT}))
        self.assertNotIn("signature", repr(film.versions))
        for other in (parsing.parse_detail(VERSIONED_OTHER, OTHER_KEY), film.at(OTHER_KEY)):
            self.assertEqual(other.sources, {"1080": OTHER_FILE, "480": OTHER_ALT})  # nothing of another host
            video = other.video
            self.assertEqual((video.video_id, video.download_video_id, video.source_url, video.title, video.duration),
                             (OTHER_KEY, OTHER_KEY, OTHER_URL, "A & B - Side B", 60))
            self.assertEqual(other.metadata()["id"], OTHER_KEY)
            self.assertEqual([v.video_id for v in other.series], ["hanime1-43"])
            self.assertEqual(other.at(KEY).video, film.video)

    def test_a_film_with_one_version_is_read_as_before(self):
        film = parsing.parse_detail(DETAIL, KEY)
        self.assertEqual((film.versions, film.subtitles, film.title), ((), "", "A & B"))
        self.assertIs(film.at(OTHER_KEY), film)
        alone = [{"key": "main", "title": "Only", "qualities": {"1080": FILE}}]
        for script in (switcher(alone), "<script>var playbackVersions = [oops];</script>",
                       switcher([*alone, {"key": "v1", "qualities": {"1080": "https://ads.invalid/v.mp4"}}, 3])):
            film = parsing.parse_detail(DETAIL + script, KEY)
            self.assertEqual((film.versions, film.sources), ((), {"1080": FILE, "480": ALT}))

    def test_a_version_that_is_gone_says_so(self):
        for page in (DETAIL, VERSIONED):
            with self.assertRaises(h.HanimeError) as caught:
                parsing.parse_detail(page, KEY + "-v7")
            self.assertNotIn("signature", str(caught.exception))
        with self.assertRaises(h.HanimeError):
            parsing.parse_detail(VERSIONED, "hanime1-43-v1")

    def test_a_version_with_a_single_file(self):
        rows = [{"key": "main", "title": "", "qualities": {"720": FILE}},
                {"key": "v2", "title": "", "duration_text": "02:05", "sd": "https://a.hembed.com/42-v2-720p.mp4?x=1"},
                {"key": "v3", "sd": "https://a.hembed.com/unknown.mp4"}]
        found = parsing.parse_detail(DETAIL + switcher(rows), KEY).versions
        self.assertEqual([(v.key, v.name, v.duration, list(v.sources)) for v in found],
                         [(KEY, "main", 0, ["720"]), (KEY + "-v2", "v2", 125, ["720"])])

    def test_downloads_are_never_another_versions(self):
        self.assertEqual(parsing.parse_downloads(DOWNLOAD_VERSIONS, KEY), {"1080": MAIN_FILE})
        self.assertEqual(parsing.parse_downloads(DOWNLOAD_VERSIONS, OTHER_KEY), {"480": OTHER_ALT, "1080": OTHER_FILE})
        self.assertEqual(parsing.parse_downloads(DOWNLOAD, OTHER_KEY), {})
        renamed = DOWNLOAD.replace("/video.mp4", "/42-v2-1080p.mp4").replace("/low.mp4", "/42-v2-480p.mp4")
        self.assertEqual(set(parsing.parse_downloads(renamed, KEY)), {"1080", "480"})  # one version, however it is called

    def test_download_and_stream_ask_for_the_version_of_the_key(self):
        with patch.object(client, "_page", side_effect=[DOWNLOAD_VERSIONS, VERSIONED_OTHER]) as page:
            self.assertEqual(client.download(OTHER_KEY, "720"), (OTHER_ALT, "480"))
            page.assert_called_with("/download", {"v": "42", "var": "v1"})
            url, name, title, offered = client.stream(OTHER_KEY, "Source")
            page.assert_called_with("/watch", {"v": "42", "var": "v1"})
            self.assertEqual((url, name, title, offered), (OTHER_FILE, "1080", "A & B - Side B", ("1080", "480")))
        # A download page that does not tell them apart: the video page does.
        with patch.object(client, "_page", side_effect=[DOWNLOAD, VERSIONED]):
            self.assertEqual(client.download(OTHER_KEY, "Source"), (OTHER_FILE, "1080"))

    def test_the_account_acts_on_the_film(self):
        page = _parse_tree(f'<meta name="csrf-token" content="t"><meta property="og:url" content="{URL}">')
        self.assertEqual(social.watch_form(page, OTHER_KEY, "8").actions.options, ())
        with self.assertRaises(h.HanimeError):
            social.watch_form(page, "hanime1-43-v1", "8")


class DownloadTests(unittest.TestCase):
    """Two versions of one film through the queue, with the workshop of ``test_hanime_downloads``."""

    setUp = test_hanime_downloads.DownloadTests.setUp
    tearDown = test_hanime_downloads.DownloadTests.tearDown

    def test_two_versions_become_two_files_and_two_records(self):
        mgr = self.manager
        self.pages.side_effect = lambda path, params: (
            DOWNLOAD_VERSIONS if path == "/download" else VERSIONED_OTHER if params.get("var") else VERSIONED)
        film = parsing.parse_detail(VERSIONED, KEY)
        payloads = [video_payload(film.at(version.key).video) for version in film.versions]
        self.assertEqual(mgr.stage_preview(mgr.preview_videos(payloads))["staged"], 2)
        self.assertEqual(mgr.confirm_staged()["queued"], 2)
        bodies = {MAIN_FILE: b"main", OTHER_FILE: b"other version"}

        def get(url, **kwargs):
            data = bodies.get(url, b"art")
            return Mock(status_code=200, headers={"Content-Type": "video/mp4" if url in bodies else "image/jpeg",
                                                  "Content-Length": str(len(data))}, iter_content=lambda chunk_size: iter([data]))

        with patch.object(client, "_session", return_value=SimpleNamespace(get=get)):
            for task in mgr.get_tasks():
                mgr._resolve_task_impl(task.task_id)
                mgr._download_task(task.task_id)
                self.assertEqual(task.status, TaskStatus.COMPLETED, task.error_msg)
        found = {}
        for key in (KEY, OTHER_KEY):
            record = mgr.history.get_record(key)
            found[key] = (record["title"], record["source_url"], Path(record["file_path"]).read_bytes())
            self.assertEqual(h.filename_key(Path(record["file_path"]).stem), key)
            self.assertEqual(mgr._find_existing_local_file(key), record["file_path"])
        self.assertEqual(found, {KEY: ("A & B", URL, b"main"),
                                 OTHER_KEY: ("A & B - Side B", OTHER_URL, b"other version")})
        # Taking one off the library leaves the other there.
        self.assertEqual(mgr.remove_history_records([OTHER_KEY]), 1)
        self.assertTrue(mgr.history.is_downloaded(KEY))
        self.assertFalse(mgr.history.is_downloaded(OTHER_KEY))


class SubtitleTests(unittest.TestCase):
    def test_the_page_says_which_file_it_gave(self):
        self.assertEqual(parsing.parse_detail(SUBTITLED, KEY).subtitles, "zht")
        self.assertEqual(parsing.parse_detail(SUBTITLED.replace('"zht"', '"zhs"'), KEY).subtitles, "zhs")
        self.assertEqual(parsing.parse_detail(SUBTITLED.replace('"zht"', '"en"'), KEY).subtitles, "")

    def test_the_language_follows_the_interface_unless_chosen(self):
        for ui, chosen, wanted in (("zh_CN", "", "zhs"), ("en", "", ""), ("ja", "", ""), ("en", "zhs", "zhs"),
                                   ("zh_CN", "zht", "zht"), ("zh_CN", "oops", "zhs")):
            with patch.multiple(type(app_config), ui_language=ui, hanime1_subtitles=chosen):
                self.assertEqual(h.subtitle_language(), wanted, (ui, chosen))

    def test_only_the_two_pages_with_files_are_asked_in_it(self):
        with patch.object(client, "_session") as session, patch.object(type(app_config), "hanime1_subtitles", "zhs"):
            get = session.return_value.get
            get.return_value.__enter__.return_value = SimpleNamespace(status_code=200, headers={}, content=b"")
            for path, cookies in (("/watch", {"user_lang": "zhs"}), ("/download", {"user_lang": "zhs"}), ("/search", None)):
                client._page(path, {})
                self.assertEqual(get.call_args.kwargs["cookies"], cookies, path)


if __name__ == "__main__":
    unittest.main()
