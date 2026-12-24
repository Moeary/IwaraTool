"""ASMR.one downloads fold into one library row per work."""
import json
import os
import tempfile
import unittest

from app.presentation.history import asmr_works


def _record(file_id, path, **extra):
    return {"video_id": f"asmr-900104-{file_id}", "source_site": "asmr", "native_id": f"900104-{file_id}",
            "title": os.path.basename(path), "author": "Moonlit Room", "published_at": "2026-05-05",
            "file_path": path, "thumbnail_path": "", "downloaded_at": f"2026-12-14 10:0{file_id}",
            "watched_at": "", "storage": "local", **extra}


class AgeTests(unittest.TestCase):
    def test_an_all_ages_work_stays_all_ages_offline(self):
        files = [{"video_id": "asmr-1-2", "path": "01.mp3", "title": "01.mp3", "rating": "general"}]
        work, _nodes = asmr_works.work_and_nodes({"native_id": "1", asmr_works.FILES: files,
                                                  asmr_works.WORK: {"age": "general"}})
        self.assertFalse(work.adult)
        work, _nodes = asmr_works.work_and_nodes({"native_id": "1", asmr_works.FILES: files})
        self.assertFalse(work.adult)
        files[0]["rating"] = "ecchi"
        work, _nodes = asmr_works.work_and_nodes({"native_id": "1", asmr_works.FILES: files})
        self.assertTrue(work.adult)


class FoldTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.work = os.path.join(self.dir.name, "RJ900104 Tea House")
        os.makedirs(os.path.join(self.work, "MP3"))
        os.makedirs(os.path.join(self.work, "Images"))
        with open(os.path.join(self.work, "work.json"), "w", encoding="utf-8") as stream:
            json.dump({"work_id": 900104, "code": "RJ900104", "work_title": "Ear Cleaning at the Tea House",
                       "cover": "https://api.asmr-200.com/api/cover/900104.jpg"}, stream)
        self.records = [
            _record(1, os.path.join(self.work, "Images", "Cover.jpg")),
            _record(2, os.path.join(self.work, "MP3", "02 Ear cleaning.mp3"), watched_at="2026-12-14 11:00"),
            _record(3, os.path.join(self.work, "MP3", "01 Welcome.lrc")),
            _record(4, os.path.join(self.work, "MP3", "01 Welcome.mp3")),
            {"video_id": "abc123", "title": "an Iwara video", "file_path": "/x/a.mp4"},
        ]
        states = {r["video_id"]: ("正常", "ok", "", True) for r in self.records}
        states["asmr-900104-1"] = ("已移走", "moved", "", False)
        asmr_works.annotate(self.records, os.path.isfile)
        self.folded, self.states = asmr_works.fold(self.records, states)

    def tearDown(self):
        self.dir.cleanup()

    def test_a_work_is_one_record_with_its_files_in_order(self):
        self.assertEqual([r["video_id"] for r in self.folded], ["asmr-900104", "abc123"])
        work = self.folded[0]
        self.assertEqual(work["title"], "Ear Cleaning at the Tea House")
        self.assertEqual([f["path"] for f in work["files"]],
                         ["MP3/01 Welcome.mp3", "MP3/01 Welcome.lrc", "MP3/02 Ear cleaning.mp3", "Images/Cover.jpg"])
        self.assertEqual(work["file_path"], os.path.join(self.work, "MP3", "01 Welcome.mp3"))
        self.assertEqual(work["downloaded_at"], "2026-12-14 10:04")
        self.assertEqual(work["watched_at"], "")  # watched only when every file is
        self.assertTrue(asmr_works.is_work(work))
        self.assertEqual(sorted(asmr_works.file_ids(work)), [f"asmr-900104-{i}" for i in range(1, 5)])

    def test_a_partly_moved_work_still_counts_as_there(self):
        label, key, detail, present = self.states["asmr-900104"]
        self.assertEqual(key, "ok")
        self.assertTrue(present)
        self.assertIn("1", detail)

    def test_the_files_play_without_the_site(self):
        work, nodes = asmr_works.work_and_nodes(self.folded[0])
        self.assertEqual(work.work_id, 900104)
        self.assertEqual(work.code, "RJ900104")
        audio = [n for n in nodes if n.is_audio]
        self.assertEqual([n.title for n in audio], ["01 Welcome.mp3", "02 Ear cleaning.mp3"])
        self.assertEqual(audio[0].path, ("MP3",))
        from app.core.asmr import playback

        tracks, index = playback.queue(work.work_id, nodes, audio[1])
        self.assertEqual([t.key for t in tracks], ["asmr-900104-4", "asmr-900104-2"])
        self.assertEqual(index, 1)
        self.assertEqual(tracks[0].subtitle.title, "01 Welcome.lrc")


class WorkStatusTests(unittest.TestCase):
    def test_a_work_card_is_downloaded_when_a_file_is(self):
        from app.core.history import DownloadHistory
        from app.presentation.search.download_status import SearchDownloadStatus, query_download_statuses

        with tempfile.TemporaryDirectory() as folder:
            history = DownloadHistory(os.path.join(folder, "history.db"))
            track = os.path.join(folder, "01.mp3")
            open(track, "wb").close()
            history.upsert_downloaded({"video_id": "asmr-900104-4", "file_path": track, "title": "01.mp3"})
            history.upsert_downloaded({"video_id": "asmr-900105-1", "file_path": os.path.join(folder, "gone.mp3")})
            # a work whose number only starts the same must not count (asmr-90010 vs asmr-900104-…)
            statuses = query_download_statuses(history, ["asmr-900104", "asmr-900105", "asmr-90010", "asmr-900106"])
        self.assertEqual(statuses["asmr-900104"], SearchDownloadStatus.DOWNLOADED)
        self.assertEqual(statuses["asmr-900105"], SearchDownloadStatus.MOVED)
        self.assertEqual(statuses["asmr-90010"], SearchDownloadStatus.NOT_DOWNLOADED)
        self.assertEqual(statuses["asmr-900106"], SearchDownloadStatus.NOT_DOWNLOADED)


class TargetTests(unittest.TestCase):
    def test_only_public_https_hosts(self):
        from unittest.mock import patch

        from app.core.asmr import targets

        self.assertFalse(targets.allowed("http://example.com/a.mp3"))
        for url in ("https://127.0.0.1/a", "https://10.0.0.5/a", "https://192.168.1.2/a", "https://[::1]/a",
                    "https://169.254.169.254/latest", "https://localhost/a", "https://nas.local/a", "https://nas/a"):
            self.assertFalse(targets.allowed(url), url)
        self.assertTrue(targets.allowed("https://1.1.1.1/a.mp3"))

        def resolve(addresses):
            return lambda *_a, **_k: [(0, 0, 0, "", (address, 443)) for address in addresses]

        targets._cache.clear()
        with patch.object(targets.socket, "getaddrinfo", resolve(["192.168.1.9"])):
            self.assertFalse(targets.allowed("https://media.example.com/a.mp3"))  # a name for a LAN address
        targets._cache.clear()
        with patch.object(targets.socket, "getaddrinfo", resolve(["198.18.0.7"])):
            self.assertTrue(targets.allowed("https://cdn.example.com/a.mp3"))  # a proxy's fake-ip answer
        with patch.object(targets.socket, "getaddrinfo", resolve(["31.13.80.54", "2001::ae25:f355"])):
            self.assertTrue(targets.allowed("https://covers.example.com/a.jpg"))  # a false answer: the proxy knows better
            self.assertFalse(targets.allowed("https://[2001::ae25:f355]/a.jpg"))
        targets._cache.clear()


class SelectionTests(unittest.TestCase):
    def test_discs_keep_their_same_named_tracks_but_formats_do_not(self):
        from app.core.asmr import tree
        from app.core.asmr.models import AUDIO, Node

        def track(file_id, *path):
            return Node(kind=AUDIO, title=path[-1], path=tuple(path[:-1]), file_id=str(file_id))

        nodes = (track(1, "MP3", "Disc 1", "01.mp3"), track(2, "MP3", "Disc 2", "01.mp3"),
                 track(3, "WAV", "Disc 1", "01.wav"), track(4, "WAV", "Disc 2", "01.wav"))
        chosen = tree.default_selection(nodes, order=("mp3", "wav"), subtitles=False, texts=False, images=False)
        self.assertEqual(sorted(n.file_id for n in chosen), ["1", "2"])
        variants = (track(1, "SE有り", "01.wav"), track(2, "SE無し", "01.wav"))
        chosen = tree.default_selection(variants, order=("wav",), subtitles=False, texts=False, images=False)
        self.assertEqual(len(chosen), 1)

    def test_files_of_one_folder_share_its_shortened_name(self):
        from unittest.mock import patch

        from app.config import app_config
        from app.core.asmr import files
        from app.core.asmr.models import AUDIO, Node, Work

        work = Work(900104, "長" * 90, code="RJ900104")
        folder = ("フォルダ" * 30,)
        with patch.object(type(app_config), "download_dir", "/data/Downloads"):
            short = files.relative_path(work, Node(AUDIO, "01.mp3", folder, "1"))
            long = files.relative_path(work, Node(AUDIO, "長い名前" * 40 + ".mp3", folder, "2"))
        self.assertEqual(os.path.dirname(short), os.path.dirname(long))
        for part in long.split(os.sep):
            self.assertLessEqual(len(part.encode("utf-8")), 240, part)


class RemoteFoldTests(unittest.TestCase):
    def test_files_on_an_aria2_host_keep_their_folders(self):
        records = [
            {"video_id": "asmr-900104-4", "title": "01.mp3", "file_path": "", "storage": "remote",
             "remote_path": "/nas/ASMR/RJ900104 Tea/MP3/01.mp3"},
            {"video_id": "asmr-900104-5", "title": "01.lrc", "file_path": "", "storage": "remote",
             "remote_path": "/nas/ASMR/RJ900104 Tea/MP3/01.lrc"},
            {"video_id": "asmr-900104-9", "title": "a.png", "file_path": "", "storage": "remote",
             "remote_path": "/nas/ASMR/RJ900104 Tea/Images/a.png"},
        ]
        folded, _states = asmr_works.fold(records, {})
        self.assertEqual([f["path"] for f in folded[0]["files"]], ["MP3/01.mp3", "MP3/01.lrc", "Images/a.png"])
        self.assertEqual(folded[0]["duration"], 1)  # one track

    def test_file_metadata_carries_the_file_key(self):
        from app.core.asmr import files
        from app.core.asmr.models import AUDIO, Node, Work

        info = files.metadata(Work(900104, "Tea", code="RJ900104"), Node(AUDIO, "01.mp3", ("MP3",), "4"))
        self.assertEqual(info["id"], "asmr-900104-4")
        self.assertEqual(info["asmr"]["work_id"], 900104)


if __name__ == "__main__":
    unittest.main()
