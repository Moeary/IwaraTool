"""ASMR.one keys, parsing, track choices, the client and the download queue (offline fixtures)."""
from __future__ import annotations

import json
import os
import posixpath
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.config import app_config
from app.core import asmr, media_sources, providers
from app.core.asmr import client, files, models, tree
from app.core.download.manager import DownloadManager
from app.core.download.task_queue import TaskQueueStore
from app.core.history import DownloadHistory
from app.core.media_identity import normalize_record, record_site
from app.core.models import TaskStatus
from app.core.rules import default_rule_payload

FIXTURES = Path(__file__).with_name("asmr_fixtures")


def fixture(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


WORK = models.parse_work(fixture("work"))
NODES = models.parse_tree(fixture("tracks"))


class KeyTests(unittest.TestCase):
    def test_work_and_file_keys(self):
        self.assertEqual(asmr.work_key(401391), "asmr-401391")
        self.assertEqual(asmr.file_key(401391, 1965843), "asmr-401391-1965843")
        self.assertEqual(asmr.parse_key("asmr-401391-1965843"), (401391, 1965843))
        self.assertEqual(asmr.parse_key("asmr-401391"), (401391, 0))
        for bad in ("asmr-0", "asmr-01", "asmr-1-", "hanime1-5", "abc", "asmr-1-2-3"):
            self.assertEqual(asmr.parse_key(bad), (0, 0), bad)
        self.assertEqual(asmr.work_of("asmr-401391-1965843"), "asmr-401391")
        self.assertEqual(asmr.native_key("asmr-401391-1965843"), "401391-1965843")

    def test_rj_codes_use_six_or_eight_digits(self):
        self.assertEqual(asmr.rj_code(401391), "RJ401391")
        self.assertEqual(asmr.rj_code(1683351), "RJ01683351")
        self.assertEqual(asmr.work_id_from_code("see rj01683351!"), 1683351)
        self.assertEqual(asmr.work_id_from_code("RJ1234"), 0)

    def test_links(self):
        self.assertEqual(asmr.key_from_url("https://asmr.one/work/RJ01683351"), "asmr-1683351")
        self.assertEqual(asmr.key_from_url("asmr-200.com/works/401391"), "asmr-401391")
        self.assertEqual(asmr.key_from_url("https://evil.example/work/RJ01683351"), "")
        self.assertEqual(asmr.watch_url("asmr-401391-5"), "https://asmr.one/work/RJ401391")
        self.assertEqual(asmr.cover_url("https://api.asmr-200.com/api/cover/1.jpg?type=main"),
                         "https://api.asmr-200.com/api/cover/1.jpg?type=main")
        self.assertEqual(asmr.cover_url("https://evil.example/api/cover/1.jpg"), "")
        self.assertEqual(asmr.https_url("http://api.asmr.one/x"), "")

    def test_sources_own_both_kinds_of_key(self):
        self.assertEqual(media_sources.source_for("asmr-401391-1965843").key, "asmr")
        self.assertEqual(media_sources.source_for("asmr-401391").key, "asmr")
        self.assertEqual(providers.media_site("asmr-401391").key, "asmr")


class ParsingTests(unittest.TestCase):
    def test_work_fields(self):
        self.assertEqual((WORK.work_id, WORK.code, WORK.age, WORK.adult), (401391, "RJ401391", "general", False))
        self.assertEqual(WORK.circle.name, "DLsite")
        self.assertEqual([va.name for va in WORK.vas], ["鬼頭明里"])
        self.assertTrue(WORK.cover.startswith("https://"))
        video = WORK.search_video()
        self.assertEqual((video.video_id, video.source_kind, video.rating), ("asmr-401391", "asmr", "general"))
        self.assertEqual(video.source_url, "https://asmr.one/work/RJ401391")
        self.assertIsNone(video.like_count)

    def test_bad_entries_are_skipped(self):
        self.assertIsNone(models.parse_work({"id": "x", "title": "t"}))
        self.assertIsNone(models.parse_work({"id": 5}))
        nodes = models.parse_tree([{"type": "audio", "title": "../a.mp3", "hash": "1/2",
                                    "mediaDownloadUrl": "http://insecure/a.mp3"},
                                   {"type": "folder", "title": "a/b", "children": [{"type": "audio", "title": "x"}]},
                                   "junk"])
        self.assertEqual(nodes[0].title, "..／a.mp3")
        self.assertEqual(nodes[0].download_url, "")
        self.assertEqual(nodes[1].title, "a／b")
        self.assertEqual(nodes[1].children, ())  # no hash, no file

    def test_tags_use_the_interface_language(self):
        tag = fixture("tags")[0]
        with patch("app.core.asmr.models.current_language", return_value="en"):
            self.assertEqual(models.parse_tag(tag).name, tag["i18n"]["en-us"]["name"])


class TreeTests(unittest.TestCase):
    def test_main_folder_prefers_most_tracks_then_format(self):
        self.assertEqual(tree.main_folder(NODES), tree.MainFolder("SE有り", 6))
        mp3 = models.Node("folder", "MP3", children=(
            models.Node("audio", "a.mp3", ("MP3",), "1"), models.Node("audio", "b.mp3", ("MP3",), "2")))
        wav = models.Node("folder", "WAV", children=(
            models.Node("audio", "a.wav", ("WAV",), "3"), models.Node("audio", "b.wav", ("WAV",), "4")))
        self.assertEqual(tree.main_folder((wav, mp3), ("mp3", "wav")).path, "MP3")
        self.assertEqual(tree.main_folder((wav, mp3), ("wav", "mp3")).path, "WAV")

    def test_default_selection_keeps_each_track_once_with_its_subtitle(self):
        chosen = tree.default_selection(NODES)
        audio = [node for node in chosen if node.is_audio]
        self.assertEqual(len(audio), 6)
        self.assertTrue(all(node.folder == "SE有り" for node in audio))
        self.assertEqual(len([node for node in chosen if node.is_subtitle]), 6)
        self.assertIn("用户投稿字幕，待认领.txt", [node.title for node in chosen])
        bare = tree.default_selection(NODES, subtitles=False, texts=False, images=False)
        self.assertEqual(len(bare), 6)

    def test_bonus_tracks_outside_the_main_folder_are_kept(self):
        main = models.Node("folder", "本編", children=tuple(
            models.Node("audio", f"{n}.mp3", ("本編",), str(n)) for n in (1, 2, 3)))
        bonus = models.Node("folder", "おまけ", children=(models.Node("audio", "extra.wav", ("おまけ",), "9"),))
        self.assertEqual([n.file_id for n in tree.default_selection((main, bonus))], ["1", "2", "3", "9"])

    def test_subtitles_match_by_name_in_the_same_folder_first(self):
        track = tree.tracks_in(NODES, "SE無し")[1]
        self.assertEqual(tree.subtitle_for(NODES, track).relative_path, "SE無し/" + track.title[:-4] + ".lrc")
        loose = (models.Node("audio", "01 Intro.mp3", ("mp3",), "1"), models.Node("text", "01 intro.mp3.vtt", (), "2"))
        self.assertEqual(tree.subtitle_for(loose, loose[0]).file_id, "2")
        self.assertEqual(tree.stem("Track01.wav.vtt"), tree.stem("track01.LRC"))

    def test_format_order_setting(self):
        self.assertEqual(tree.format_order("wav, FLAC,bogus,wav"), ("wav", "flac"))
        self.assertEqual(tree.format_order(""), tree.DEFAULT_ORDER)


def _response(status=200, data=None):
    return Mock(status_code=status, json=Mock(return_value=data))


class DiscSubtitleTests(unittest.TestCase):
    def test_subtitles_kept_apart_go_with_the_same_disc(self):
        nodes = (models.Node("audio", "Track01.mp3", ("Disc 1",), "1"), models.Node("audio", "Track01.mp3", ("Disc 2",), "2"),
                 models.Node("text", "Track01.lrc", ("Subtitles", "Disc 1"), "3"),
                 models.Node("text", "Track01.lrc", ("Subtitles", "Disc 2"), "4"))
        self.assertEqual(tree.subtitle_for(nodes, nodes[0]).file_id, "3")
        self.assertEqual(tree.subtitle_for(nodes, nodes[1]).file_id, "4")


class PeerTests(unittest.TestCase):
    def test_a_direct_connection_to_a_private_address_is_refused(self):
        import socket

        import requests

        from app.core.asmr import targets

        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        self.addCleanup(server.close)
        session = requests.Session()
        session.trust_env = False
        session.mount("https://", targets.public_only_adapter())
        with self.assertRaises(requests.ConnectionError) as caught:
            session.get(f"https://127.0.0.1:{server.getsockname()[1]}/", timeout=5)
        self.assertIn("non-public", str(caught.exception))


class VariantTests(unittest.TestCase):
    def test_content_folders_keep_same_named_tracks(self):
        nodes = (models.Node("audio", "01.mp3", ("本編",), "1"), models.Node("audio", "01.mp3", ("特典",), "2"),
                 models.Node("audio", "01.wav", ("WAV", "本編"), "3"), models.Node("audio", "01.mp3", ("SEなし", "特典"), "4"))
        picked = {node.file_id for node in tree.default_selection(nodes, order=("mp3", "wav"))}
        self.assertEqual(picked, {"1", "2"})
        discs = (models.Node("audio", "01.wav", ("Disc 1 WAV",), "1"), models.Node("audio", "01.wav", ("Disc 2 WAV",), "2"),
                 models.Node("audio", "01.mp3", ("Disc 1 MP3",), "3"))
        self.assertEqual({node.file_id for node in tree.default_selection(discs, order=("wav", "mp3"))}, {"1", "2"})

    def test_a_subtitle_of_another_disc_is_not_used(self):
        nodes = (models.Node("audio", "01.mp3", ("Disc 2",), "1"), models.Node("text", "01.lrc", ("Subtitles", "Disc 1"), "2"),
                 models.Node("audio", "02.mp3", ("Disc 2",), "3"), models.Node("text", "02.lrc", ("Subtitles",), "4"))
        self.assertIsNone(tree.subtitle_for(nodes, nodes[0]))
        self.assertEqual(tree.subtitle_for(nodes, nodes[2]).file_id, "4")


class DefaultQueueTests(unittest.TestCase):
    def test_each_track_plays_once_in_the_preferred_format_and_in_order(self):
        from app.core.asmr import playback

        nodes = (models.Node("audio", "01.mp3", ("MP3",), "1"), models.Node("audio", "02.mp3", ("MP3",), "2"),
                 models.Node("audio", "01.wav", ("WAV",), "3"), models.Node("audio", "02.wav", ("WAV",), "4"),
                 models.Node("audio", "03.wav", ("WAV",), "5"))
        with patch.object(tree, "format_order", return_value=("mp3", "wav")):
            tracks, index = playback.queue(1, nodes)
        self.assertEqual([t.title for t in tracks], ["01.mp3", "02.mp3", "03.wav"])
        self.assertEqual(index, 0)


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(type(app_config), "asmr_enabled", True))
        self.enterContext(patch.object(type(app_config), "asmr_api_base", ""))
        self.enterContext(patch.object(asmr, "available", return_value=True))
        client.clear_cache()
        client._preferred.clear()
        self.addCleanup(client.clear_cache)
        self.addCleanup(client._preferred.clear)

    def test_disabled_source_makes_no_request(self):
        with patch.object(type(app_config), "asmr_enabled", False), \
                patch.object(client, "_session", side_effect=AssertionError("request")):
            with self.assertRaises(asmr.AsmrError):
                client.works()

    def test_a_failing_mirror_moves_on_and_is_remembered(self):
        calls = []

        def request(method, url, **kwargs):
            calls.append(url)
            if url.startswith(asmr.MIRRORS[0]):
                raise ConnectionError("down")
            return _response(data=fixture("search"))

        session = SimpleNamespace(request=request)
        with patch.object(client, "_session", return_value=session):
            page = client.works()
            self.assertEqual(len(page.works), 2)
            self.assertEqual(page.total, 628)
            self.assertTrue(calls[1].startswith(asmr.MIRRORS[1]))
            self.assertEqual(client.mirrors()[0], asmr.MIRRORS[1])
            calls.clear()
            client.search("$age:general$ 耳かき", page=2)
            self.assertIn("/api/search/%24age%3Ageneral%24%20%E8%80%B3%E3%81%8B%E3%81%8D", calls[0])

    def test_a_401_logs_in_as_guest_once(self):
        seen = []

        def request(method, url, headers=None, **kwargs):
            seen.append(dict(headers or {}))
            return _response(401) if not headers else _response(data=fixture("work"))

        session = SimpleNamespace(request=request, post=Mock(return_value=_response(data={"token": "guest-token"})))
        with patch.object(client, "_session", return_value=session), patch.object(client, "_token", ""):
            self.assertEqual(client.work(401391).code, "RJ401391")
        self.assertEqual(seen[-1], {"Authorization": "Bearer guest-token"})
        session.post.assert_called_once()

    def test_a_mirror_refusing_its_guest_hands_over_to_the_next(self):
        def request(method, url, headers=None, **kwargs):
            return _response(401) if url.startswith(asmr.MIRRORS[0]) else _response(data=fixture("work"))

        session = SimpleNamespace(request=request, post=Mock(return_value=_response(data={"token": "guest-token"})))
        with patch.object(client, "_session", return_value=session), patch.object(client, "_token", ""):
            self.assertEqual(client.work(401391).code, "RJ401391")  # not "sign in again"

    def test_each_thread_has_its_own_sessions(self):
        import threading

        found = []
        thread = threading.Thread(target=lambda: found.append(client._session()))
        thread.start()
        thread.join()
        self.assertIsNot(found[0], client._session())

    def test_work_and_tracks_are_cached(self):
        request = Mock(side_effect=lambda method, url, **kw: _response(
            data=fixture("tracks") if "/tracks/" in url else fixture("work")))
        with patch.object(client, "_session", return_value=SimpleNamespace(request=request)):
            for _ in range(3):
                client.work(401391)
                client.tracks(401391)
        self.assertEqual(request.call_count, 2)

    def test_a_configured_mirror_or_server_is_the_only_one(self):
        with patch.object(type(app_config), "asmr_api_base", asmr.MIRRORS[2]):
            self.assertEqual(client.mirrors(), (asmr.MIRRORS[2],))
        with patch.multiple(type(app_config), asmr_api_base=asmr.CUSTOM, asmr_custom_server="http://kiko.lan:8888/admin"):
            self.assertEqual(client.mirrors(), ("http://kiko.lan:8888",))
        with patch.object(type(app_config), "asmr_api_base", "http://kiko.example"):  # not a mirror: automatic
            self.assertEqual(client.mirrors()[0], asmr.MIRRORS[0])


class FileTests(unittest.TestCase):
    def test_paths_keep_the_work_structure_and_agree_on_the_folder(self):
        with patch.object(type(app_config), "asmr_folder_template", "ASMR/{rjid} {title} [{circle}]"):
            paths = {files.relative_path(WORK, node) for node in tree.tracks_in(NODES, "SE有り")}
        folders = {os.path.dirname(os.path.dirname(path)) for path in paths}
        self.assertEqual(len(folders), 1)
        self.assertTrue(folders.pop().startswith(os.path.join("ASMR", "RJ401391 ")))

    def test_long_names_fit_windows_but_keep_one_work_folder(self):
        long = models.Work(1683351, "長" * 300, code="RJ01683351")
        nodes = [models.Node("audio", "曲" * 200 + f"{i}.wav", ("WAV", "x" * 150), str(i)) for i in range(3)]
        with patch.object(type(app_config), "download_dir", r"D:\Downloads\IwaraTool"):
            paths = [files.relative_path(long, node) for node in nodes]
            base = os.path.abspath(app_config.download_dir)
        self.assertEqual(len({p.split(os.sep)[1] for p in paths}), 1)
        for path in paths:
            self.assertLessEqual(len(os.path.join(base, path)), 240)
            self.assertTrue(path.endswith(".wav"))

    def test_stored_fields_give_the_same_path(self):
        node = tree.tracks_in(NODES, "SE有り")[0]
        info = files.metadata(WORK, node)
        self.assertEqual(files.path_from_info(info["asmr"]), files.relative_path(WORK, node))
        self.assertEqual(files.path_from_info({"path": "a.mp3"}), "")

    def test_names_made_safe_differently_stay_apart(self):
        names = ("Scene: 01.mp3", "Scene? 01.mp3", "Scene- 01.mp3")
        paths = {files.relative_path(WORK, models.Node("audio", name, ("MP3",), str(i))) for i, name in enumerate(names)}
        self.assertEqual(len(paths), 3)
        self.assertTrue(any(p.endswith(os.path.join("MP3", "Scene- 01.mp3")) for p in paths))  # a safe name is kept
        own = files.relative_path(WORK, models.Node("image", files.COVER_NAME, (), "9"))
        self.assertNotEqual(os.path.basename(own), files.COVER_NAME)
        inner = files.relative_path(WORK, models.Node("image", files.COVER_NAME, ("Art",), "8"))
        self.assertEqual(os.path.basename(inner), files.COVER_NAME)

    def test_names_that_differ_only_in_case_stay_apart(self):
        nodes = models.parse_tree([{"type": "audio", "title": "Track01.wav", "hash": "1/1"},
                                   {"type": "audio", "title": "track01.wav", "hash": "1/2"},
                                   {"type": "audio", "title": "Track02.wav", "hash": "1/3"}])
        paths = [files.relative_path(WORK, node) for node in nodes]
        self.assertEqual(len({path.casefold() for path in paths}), 3)
        self.assertTrue(paths[2].endswith("Track02.wav"))
        for node in nodes:  # what is stored gives the same path back
            self.assertEqual(files.path_from_info(files.metadata(WORK, node)["asmr"]), files.relative_path(WORK, node))

    def test_folders_that_differ_only_in_case_stay_apart(self):
        nodes = models.parse_tree([
            {"type": "folder", "title": "Voice", "children": [{"type": "audio", "title": "01.mp3", "hash": "1/1"}]},
            {"type": "folder", "title": "voice", "children": [{"type": "audio", "title": "01.mp3", "hash": "1/2"}]}])
        tracks = [node for node in models.files(nodes) if not node.is_folder]
        paths = [files.relative_path(WORK, node) for node in tracks]
        self.assertEqual(len({path.casefold() for path in paths}), 2)
        for node in tracks:
            self.assertEqual(files.path_from_info(files.metadata(WORK, node)["asmr"]), files.relative_path(WORK, node))

    def test_a_deep_work_fits_windows_with_room_for_the_temp_files(self):
        long = models.Work(1683351, "長" * 90, code="RJ01683351")
        folder = lambda n: {"type": "folder", "title": "階層" * 30 + str(n), "children": []}
        tree_data = [folder(1)]
        level = tree_data[0]
        for n in range(2, 6):
            child = folder(n)
            level["children"].append(child)
            level = child
        level["children"].append({"type": "audio", "title": "曲" * 80 + ".wav", "hash": "1/9"})
        node = next(n for n in models.files(models.parse_tree(tree_data)) if not n.is_folder)
        with patch.object(type(app_config), "download_dir", os.path.abspath(os.sep + "DL")):
            path = files.relative_path(long, node)
            base = os.path.abspath(app_config.download_dir)
            self.assertLessEqual(len(os.path.join(base, path)) + len("_temp.resume.json"), 240)
            self.assertEqual(files.path_from_info(files.metadata(long, node)["asmr"]), path)

    def test_a_folder_has_one_name_at_any_depth(self):
        folder = "ず" * 120
        with patch.object(type(app_config), "download_dir", "D:\\" + "d" * 60):
            near = files.relative_path(WORK, models.Node("audio", "1.mp3", (folder,), "1"))
            deep = files.relative_path(WORK, models.Node("text", "1.vtt", (folder, "Sub", "JP"), "2"))
        self.assertEqual(near.split(os.sep)[2], deep.split(os.sep)[2])

    def test_bad_templates_fall_back(self):
        for value in ("", "/abs/{title}", "C:/x", "../.."):
            with patch.object(type(app_config), "asmr_folder_template", value):
                self.assertEqual(files.folder_template(), files.DEFAULT_FOLDER_TEMPLATE)


class DownloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.multiple(type(app_config), asmr_enabled=True, asmr_api_base="", download_dir=tmp.name,
                                         aria2_rpc_enabled=False, skip_existing_files=True))
        self.enterContext(patch.object(asmr, "available", return_value=True))
        from app.core.asmr import targets

        self.enterContext(patch.object(targets, "public_host", return_value=True))  # no DNS in tests
        client.clear_cache()
        self.addCleanup(client.clear_cache)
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
                         mark_submitted_as_downloaded=False, filter_enabled=True, filter_title_include="never")
        mgr._rule_payload_for_id = Mock(return_value=self.rule)
        self.enterContext(patch.object(client, "request", side_effect=lambda method, path, **kw: (
            fixture("tracks") if path.startswith("/api/tracks/") else fixture("work"))))

    def tearDown(self):
        self.manager._api_call.assert_not_called()
        self.manager.api.scraper.get.assert_not_called()
        self.manager._current_token.assert_not_called()

    def test_files_land_in_the_work_folder_with_cover_and_work_info(self):
        mgr = self.manager
        chosen = tree.default_selection(NODES, texts=False)[:2]  # Track01 .lrc and .wav
        preview = mgr.preview_videos(files.payloads(WORK, chosen))
        self.assertFalse(preview["error"])
        self.assertTrue(all(item["relative_path"].startswith(os.path.join("ASMR", "RJ401391"))
                            for item in preview["items"]))
        self.assertEqual(mgr.stage_preview(preview)["staged"], 2)
        self.assertEqual(mgr.confirm_staged()["queued"], 2)
        tasks = {task.title: task for task in mgr.get_tasks()}
        audio = tasks["Track01_夢の中で出会い.wav"]
        mgr._resolve_task_impl(audio.task_id)
        self.assertEqual(audio.status, TaskStatus.QUEUED_DOWNLOAD, audio.error_msg)  # rule filters do not apply
        self.assertEqual((audio.quality, audio.url), ("WAV", "https://asmr.one/work/RJ401391"))
        self.assertTrue(audio.file_path.endswith(os.path.join("SE有り", "Track01_夢の中で出会い.wav")))

        store = TaskQueueStore(str(self.root / "tasks.json"))
        store.save([audio])
        restored, = store.load()
        self.assertEqual((restored.video_id, restored.download_url), (audio.video_id, ""))

        payloads = {chosen[1].download_url: (b"RIFF audio", "audio/wav"), WORK.cover: (b"art", "image/jpeg")}

        def get(url, **kwargs):
            self.assertNotIn("Authorization", kwargs.get("headers") or {})
            data, mime = payloads[url]
            return Mock(status_code=200, url=url, headers={"Content-Type": mime, "Content-Length": str(len(data))},
                        iter_content=lambda chunk_size: iter([data]))

        with patch.object(client, "_session", return_value=SimpleNamespace(get=get)):
            mgr._download_task(audio.task_id)
        self.assertEqual(audio.status, TaskStatus.COMPLETED, audio.error_msg)
        self.assertEqual(Path(audio.file_path).read_bytes(), b"RIFF audio")
        work_dir = Path(audio.file_path).parent.parent
        self.assertEqual((work_dir / "folder.jpg").read_bytes(), b"art")
        self.assertFalse(Path(audio.file_path).with_suffix(".nfo").exists())
        info = json.loads((work_dir / files.WORK_INFO).read_text(encoding="utf-8"))
        self.assertEqual((info["code"], info["work_title"]), ("RJ401391", WORK.title))
        record = mgr.history.get_record(audio.video_id, include_raw=True)
        self.assertEqual((record["source_site"], record_site(record)), ("asmr", "asmr"))
        self.assertEqual(record["source_url"], "https://asmr.one/work/RJ401391")
        self.assertEqual(json.loads(record["raw_json"])["asmr"]["path"], "SE有り/Track01_夢の中で出会い.wav")

    def test_remote_aria2_gets_the_checked_address_and_the_work_folder_cover(self):
        mgr = self.manager
        chosen = tree.default_selection(NODES, texts=False)[1:2]  # Track01 .wav
        mgr._remote_copy_exists = Mock(return_value=False)  # no aria2 host in tests
        mgr._apply_aria2_global_speed_limit = Mock()
        with patch.multiple(type(app_config), aria2_rpc_enabled=True, aria2_rpc_url="http://nas:6800/jsonrpc",
                            aria2_remote_enabled=True, aria2_remote_dir="/volume1/dl", aria2_remote_mount_dir="",
                            download_proxy_enabled=False):
            mgr.stage_preview(mgr.preview_videos(files.payloads(WORK, chosen)))
            mgr.confirm_staged()
            audio, = mgr.get_tasks()
            mgr._resolve_task_impl(audio.task_id)
            self.assertEqual(audio.status, TaskStatus.QUEUED_DOWNLOAD, audio.error_msg)
            self.assertEqual(audio.storage, "remote")
            self.assertTrue(audio.remote_path.startswith("/volume1/dl/ASMR/RJ401391"))
            self.assertTrue(audio.remote_path.endswith("/SE有り/Track01_夢の中で出会い.wav"))

            final = "https://cdn.example/final.wav"

            def get(url, **kwargs):
                if url == chosen[0].download_url:  # the site redirects to its file host
                    return Mock(status_code=302, url=url, headers={"Location": final}, close=Mock())
                self.assertEqual(url, final)
                return Mock(status_code=206, url=url, headers={}, close=Mock())

            handed = []
            mgr._aria2_rpc_add_uri = lambda url, options: (handed.append((url, options)) or "gid1", "")
            mgr._follow_aria2_download = Mock()
            with patch.object(client, "_session", return_value=SimpleNamespace(get=get)):
                mgr._download_task(audio.task_id)
            self.assertEqual(handed[0][0], final)  # never the address that redirects
            self.assertEqual(handed[0][1]["out"], "Track01_夢の中で出会い.wav")

            handed.clear()
            mgr._cache_download_cover = Mock(return_value="")
            mgr._save_remote_artifacts(audio, self.rule)
            cover_url, options = handed[0]
            self.assertEqual(cover_url, WORK.cover)
            # The work's one cover, in the work folder on the host (not beside each file).
            self.assertEqual(options["out"], files.COVER_NAME)
            self.assertEqual(posixpath.join(options["dir"], options["out"]),
                             posixpath.dirname(posixpath.dirname(audio.remote_path)) + "/" + files.COVER_NAME)

        refused = []
        mgr._aria2_rpc_add_uri = lambda url, options: (refused.append(url) or "gid2", "")
        audio.status = TaskStatus.QUEUED_DOWNLOAD
        with patch.multiple(type(app_config), aria2_rpc_enabled=True, aria2_rpc_url="http://nas:6800/jsonrpc"), \
                patch.object(client, "_session", return_value=SimpleNamespace(get=lambda url, **kw: Mock(
                    status_code=302, url=url, headers={"Location": "https://10.0.0.5/x.wav"}, close=Mock()))), \
                patch("app.core.asmr.targets.public_host", side_effect=lambda host, **kw: host != "10.0.0.5"):
            mgr._download_task(audio.task_id)
        self.assertEqual(refused, [])  # a redirect inward is never handed over
        self.assertEqual(audio.status, TaskStatus.FAILED)

    def test_records_from_another_device_keep_their_file_identity(self):
        row = {"video_id": "asmr-401391-1965843", "source_url": "https://asmr.one/work/RJ401391"}
        normal = normalize_record(row)
        self.assertEqual((normal["source_site"], normal["native_id"]), ("asmr", "401391-1965843"))
        self.assertIsNone(normalize_record({**row, "source_url": "https://asmr.one/work/RJ01683351"}))

    def test_a_work_key_cannot_be_queued(self):
        mgr = self.manager
        mgr._parse_and_enqueue("https://asmr.one/work/RJ401391")
        task, = mgr.get_tasks()
        mgr._resolve_task_impl(task.task_id)
        self.assertEqual(task.status, TaskStatus.FAILED)


if __name__ == "__main__":
    unittest.main()
