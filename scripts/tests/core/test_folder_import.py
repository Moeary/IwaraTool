"""Audio works in folders on this device: finding them, telling their files apart, and recording them."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import app_config
from app.core import asmr
from app.core.asmr import client, folder_import, local_works, models
from app.core.asmr import files as asmr_files
from app.core.asmr.local_works import Known, LocalFile, LocalWork
from app.core.cancellation import CancelToken, cancel_scope
from app.core.history import DownloadHistory
from app.core.play_history import PlayHistory
from app.core.playback import positions
from app.core.time_marks import TimeMarks
from app.presentation.history import asmr_works, snapshot

JPEG = b"\xff\xd8\xff" + b"\x00" * 64


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)

    def put(self, *parts: str, size: int = 100, data: bytes | None = None) -> str:
        path = os.path.join(self.root, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Path(path).write_bytes(b"\x00" * size if data is None else data)
        return path

    def scan(self, *parts: str):
        return local_works.scan(os.path.join(self.root, *parts)).works


class ScanTests(Folder):
    def test_a_folder_with_a_code_is_a_work_with_everything_below_it(self):
        self.put("Moonlit Room", "[RJ01234567][Moonlit Room] Rain at the Window", "MP3", "01 Rain.mp3")
        self.put("Moonlit Room", "[RJ01234567][Moonlit Room] Rain at the Window", "MP3", "01 Rain.lrc")
        self.put("Moonlit Room", "[RJ01234567][Moonlit Room] Rain at the Window", "booklet.pdf")
        self.put("Moonlit Room", "a loose track.mp3")
        self.put("RJ123456", "RJ123456_mp3", "1.mp3")
        self.put("rj222222_Tea House", "01.wav")
        self.put("rj222222_Tea House", "RJ333333 Bonus", "01.wav")
        self.put("RJ444444 Pictures only", "a.png")
        self.put("RJ555555 Empty", "01.mp3", size=0)
        works = {work.code: work for work in self.scan()}
        self.assertEqual({code: work.title for code, work in works.items()}, {
            "RJ01234567": "[Moonlit Room] Rain at the Window", "RJ123456": "RJ123456", "RJ222222": "Tea House",
            "RJ333333": "Bonus"})
        first = works["RJ01234567"]
        self.assertEqual([file.place for file in first.files],
                         [("booklet.pdf",), ("MP3", "01 Rain.lrc"), ("MP3", "01 Rain.mp3")])
        self.assertEqual((first.tracks, first.size), (1, 300))
        self.assertEqual(works["RJ123456"].files[0].place, ("RJ123456_mp3", "1.mp3"))
        self.assertEqual(len(works["RJ222222"].files), 1)  # the bonus is a work of its own

    def test_what_is_no_part_of_the_work_is_left_out(self):
        for name in ("01.mp3", ".DS_Store", "Thumbs.db", "02.mp3_temp", "02.mp3_temp.resume.json", "work.json", "folder.jpg"):
            self.put("RJ123456 Tea", name)
        self.put("RJ123456 Tea", "Art", "folder.jpg")
        self.put("RJ123456 Tea", ".cache", "x.mp3")
        self.assertEqual([file.place for file in self.scan("RJ123456 Tea")[0].files],
                         [("01.mp3",), ("Art", "folder.jpg")])

    def test_a_scan_tells_how_far_it_is_and_stops(self):
        for index in range(5):
            self.put(f"RJ{100001 + index} Tea", "01.mp3")
        heard = []
        token = CancelToken()

        def progress(folders, works):
            heard.append((folders, works))
            if folders == 3:
                token.cancel()

        with cancel_scope(token):
            result = local_works.scan(self.root, progress)
        self.assertEqual(heard, [(1, 0), (2, 1), (3, 2)])
        self.assertTrue(result.stopped)
        self.assertEqual(len(result.works), 2)

    def test_folders_that_cannot_be_read_are_counted(self):
        self.assertEqual(local_works.scan(os.path.join(self.root, "nowhere")).unreadable, 1)


def _file(*place: str, size: int = 0) -> LocalFile:
    return LocalFile("/x/" + "/".join(place), place[:-1], place[-1], size)


def _known(key: str, *place: str, size: int = 0) -> Known:
    return Known(key, (place,), size)


class MatchTests(unittest.TestCase):
    def pairs(self, files, known) -> dict[str, str]:
        return {path.removeprefix("/x/"): hit.key for path, hit in local_works.match(files, known).items()}

    def test_the_same_place_goes_first_whatever_the_case_and_unicode_form(self):
        found = local_works.match([_file("mp3", "01 カ\u3099.mp3"), _file("wav", "01 ガ.wav")],
                                  [_known("a", "MP3", "01 ガ.mp3"), _known("b", "WAV", "01 ガ.wav")])
        self.assertEqual({path: (hit.key, hit.exact) for path, hit in found.items()},
                         {"/x/mp3/01 カ\u3099.mp3": ("a", True), "/x/wav/01 ガ.wav": ("b", True)})

    def test_versions_of_a_track_are_told_apart_by_their_folders(self):
        known = [_known("on", "SE on", "MP3", "01.mp3"), _known("off", "SE off", "MP3", "01.mp3")]
        self.assertEqual(self.pairs([_file("Work", "SE on", "MP3", "01.mp3"), _file("Work", "SE off", "MP3", "01.mp3")], known),
                         {"Work/SE on/MP3/01.mp3": "on", "Work/SE off/MP3/01.mp3": "off"})
        # Out of their folders nothing says which version it is: neither is guessed …
        self.assertEqual(self.pairs([_file("01.mp3")], known), {})

    def test_a_size_tells_what_a_name_cannot(self):
        known = [_known("on", "SE on", "01.wav", size=7_000_001), _known("off", "SE off", "01.wav", size=7_000_002),
                 _known("on-text", "SE on", "01.lrc", size=900), _known("off-text", "SE off", "01.lrc", size=900)]
        # … unless the size does, and what lies beside it then follows.
        self.assertEqual(self.pairs([_file("01.wav", size=7_000_002), _file("01.lrc", size=900)], known),
                         {"01.wav": "off", "01.lrc": "off-text"})
        self.assertEqual(self.pairs([_file("Renamed.wav", size=7_000_001)], known), {"Renamed.wav": "on"})

    def test_names_other_programs_changed(self):
        known = [_known("a", "01.「おはよう」？.mp3"), _known("b", "02: Good night.mp3")]
        self.assertEqual(self.pairs([_file("01_おはよう_.mp3"), _file("02_ GOOD NIGHT.MP3")], known),
                         {"01_おはよう_.mp3": "a", "02_ GOOD NIGHT.MP3": "b"})
        self.assertEqual(self.pairs([_file("01_おはよう_.wav")], known), {})  # another format is another file

    def test_a_bonus_of_the_same_name_is_not_the_track(self):
        known = [_known("a", "Main", "01.mp3", size=50_000_000)]
        self.assertEqual(self.pairs([_file("Bonus", "01.mp3", size=3_000_000)], known), {})


NODES = models.parse_tree([
    {"type": "folder", "title": "MP3", "children": [
        {"type": "audio", "title": "01: Welcome?.mp3", "hash": "1234567/501", "duration": 61.5, "size": 90_000,
         "mediaDownloadUrl": "https://example.invalid/501.mp3"},
        {"type": "text", "title": "01: Welcome?.lrc", "hash": "1234567/502", "size": 40}]},
    {"type": "folder", "title": "WAV", "children": [
        {"type": "audio", "title": "01: Welcome?.wav", "hash": "1234567/503", "size": 990_000}]}])
WORK = models.parse_work({
    "id": 1234567, "title": "Rain at the Window", "source_id": "RJ01234567", "release": "2026-05-05",
    "circle": {"id": 7, "name": "Moonlit Room"}, "vas": [{"id": "u-1", "name": "Aoi"}], "tags": [{"id": 3, "name": "Rain"}],
    "age_category_string": "general", "mainCoverUrl": "https://api.asmr-200.com/api/cover/1234567.jpg", "dl_count": 12})


class ImportTests(Folder):
    def setUp(self):
        super().setUp()
        data = tempfile.TemporaryDirectory()
        self.addCleanup(data.cleanup)
        self.data = data.name
        self.history = DownloadHistory(os.path.join(self.data, "history.db"))
        self.manager = type("Manager", (), {
            "history": self.history, "get_history_records": lambda _self: self.history.list_records(),
            "get_history_tags": lambda _self: self.history.tags_by_id()})()
        for replaced in (patch.object(folder_import, "covers_folder", lambda: Path(self.data) / "covers"),
                         patch.object(positions, "_path", lambda: os.path.join(self.data, "positions.json")),
                         patch.object(positions, "_cache", None),
                         patch.object(client, "work", side_effect=lambda _id: WORK),
                         patch.object(client, "tracks", side_effect=lambda _id: NODES),
                         patch("app.core.asmr.playback.file_bytes", side_effect=lambda *_a, **_k: JPEG)):
            started = replaced.start()
            self.addCleanup(replaced.stop)
            if replaced.attribute == "work":
                self.asked = started

    def own_folder(self, name: str = "RJ01234567_Rain_At the window") -> LocalWork:
        self.put(name, "Work", "MP3", "01_ Welcome_.mp3", size=90_000)
        self.put(name, "Work", "MP3", "01_ Welcome_.lrc", size=40)
        self.put(name, "Work", "MP3", "99 My notes.txt", size=20)
        self.put(name, "Work", "Jacket.png", data=b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)
        return self.scan(name)[0]

    def state(self, work: LocalWork) -> str:
        return folder_import.review(self.history, [work])[0].state

    def row(self):
        records, states, _tags, _infos = snapshot.read(self.manager)
        folded, states = asmr_works.fold(records, dict(states))
        self.assertEqual(len(folded), 1)
        return folded[0], states[folded[0]["video_id"]]

    def listing(self) -> dict[str, int]:
        return {path: os.stat(path).st_mtime_ns for path in map(str, Path(self.root).rglob("*"))}

    def test_without_the_site_a_work_goes_by_its_folder(self):
        work = self.own_folder()
        before = self.listing()
        self.assertEqual(self.state(work), folder_import.NEW)
        outcome = folder_import.bring_in(self.history, work, ask_site=False)
        self.assertEqual((outcome.added, outcome.from_site), (4, False))
        self.asked.assert_not_called()
        self.assertEqual(self.listing(), before)  # nothing written beside the files
        row, state = self.row()
        self.assertEqual((row["title"], row["video_id"], state[1]), ("Rain_At the window", "asmr-1234567", "ok"))
        self.assertEqual([file["path"] for file in row["files"]],
                         ["Work/MP3/01_ Welcome_.mp3", "Work/MP3/01_ Welcome_.lrc", "Work/MP3/99 My notes.txt",
                          "Work/Jacket.png"])
        self.assertEqual(asmr_works.info_folder(row), work.folder)
        self.assertTrue(row["thumbnail_path"].endswith("Jacket.png"))
        self.assertEqual({file["storage"] for file in row["files"]}, {"linked"})
        found, nodes = asmr_works.work_and_nodes(row)
        self.assertTrue(found.adult)  # nothing says it is for all ages
        self.assertEqual([node.title for node in nodes if node.is_audio], ["01_ Welcome_.mp3"])
        self.assertEqual(self.state(work), folder_import.PLAIN)
        self.assertEqual(folder_import.bring_in(self.history, work, ask_site=False), folder_import.Outcome())

    def test_the_site_gives_its_details_and_the_keys_of_its_files(self):
        work = self.own_folder()
        before = self.listing()
        outcome = folder_import.bring_in(self.history, work, ask_site=True)
        self.assertEqual((outcome.added, outcome.from_site), (4, True))
        self.assertEqual(self.listing(), before)
        row, _state = self.row()
        self.assertEqual((row["title"], row["author"], row["published_at"]), ("Rain at the Window", "Moonlit Room", "2026-05-05"))
        keys = {file["path"]: file["video_id"] for file in row["files"]}
        self.assertEqual(keys["Work/MP3/01_ Welcome_.mp3"], "asmr-1234567-501")
        self.assertEqual(keys["Work/MP3/01_ Welcome_.lrc"], "asmr-1234567-502")
        self.assertGreaterEqual(asmr.parse_key(keys["Work/MP3/99 My notes.txt"])[1], 900_000_000_000)
        track = self.history.get_record("asmr-1234567-501")
        self.assertEqual((track["title"], track["duration"], track["quality"], track["rating"], track["likes"]),
                         ("01_ Welcome_.mp3", 61, "MP3", "general", None))  # by the names in the folder, as its subtitle
        self.assertEqual(Path(row["thumbnail_path"]).name, "asmr-1234567.jpg")
        self.assertEqual(Path(row["thumbnail_path"]).read_bytes(), JPEG)
        self.assertEqual(self.history.tags_by_id()["asmr-1234567-501"], ["Rain"])
        self.assertEqual(self.state(work), folder_import.KNOWN)
        found, nodes = asmr_works.work_and_nodes(row)
        self.assertFalse(found.adult)
        from app.core.asmr import playback

        tracks, _index = playback.queue(found.work_id, nodes)
        self.assertEqual([(track.key, track.subtitle.title) for track in tracks], [("asmr-1234567-501", "01_ Welcome_.lrc")])
        self.history.remove_many([file["video_id"] for file in row["files"]])
        folder_import.forget_covers(self.history)
        self.assertFalse(os.path.exists(row["thumbnail_path"]))

    def test_the_site_completes_what_was_added_without_it(self):
        work = self.own_folder()
        folder_import.bring_in(self.history, work, ask_site=False)
        row, _state = self.row()
        old = next(file["video_id"] for file in row["files"] if file["path"].endswith(".mp3"))
        self.history.set_watched([old])
        marks = TimeMarks(PlayHistory(os.path.join(self.data, "history.db")))
        marks.add(old, 20_000, "the rain starts")
        positions.remember(old, 20_000, 61_000)
        added = self.history.get_record(old)["downloaded_at"]
        outcome = folder_import.bring_in(self.history, work, ask_site=True)
        self.assertEqual((outcome.added, outcome.completed, outcome.relinked), (0, 4, 0))
        self.assertIsNone(self.history.get_record(old))
        fresh = self.history.get_record("asmr-1234567-501")
        self.assertEqual((fresh["author"], fresh["downloaded_at"]), ("Moonlit Room", added))
        self.assertTrue(fresh["watched_at"])
        self.assertEqual([mark.note for mark in marks.of(["asmr-1234567-501"])], ["the rain starts"])
        self.assertEqual(positions.snapshot()["asmr-1234567-501"].position_ms, 20_000)
        self.assertEqual(len(self.history.all_ids()), 4)
        self.assertEqual(self.state(work), folder_import.KNOWN)

    def test_a_work_the_site_does_not_have_is_asked_for_once(self):
        work = self.own_folder()
        folder_import.bring_in(self.history, work, ask_site=False)
        with patch.object(client, "work", side_effect=asmr.AsmrError("ASMR.one HTTP 404", 404)):
            outcome = folder_import.bring_in(self.history, work, ask_site=True)
        self.assertEqual((outcome.from_site, outcome.completed, outcome.added), (False, 0, 0))
        self.assertEqual(self.state(work), folder_import.KNOWN)
        self.assertEqual(self.row()[0]["title"], "Rain_At the window")

    def test_nothing_is_recorded_when_the_site_cannot_be_reached(self):
        with patch.object(client, "tracks", side_effect=asmr.AsmrError("no connection")), self.assertRaises(asmr.AsmrError):
            folder_import.bring_in(self.history, self.own_folder(), ask_site=True)
        self.assertEqual(self.history.all_ids(), [])

    def test_a_folder_that_moved_is_found_again(self):
        work = self.own_folder()
        folder_import.bring_in(self.history, work, ask_site=True)
        keys = sorted(self.history.all_ids())
        self.history.set_watched(keys[:1])
        os.makedirs(os.path.join(self.root, "New disk"))
        os.rename(work.folder, os.path.join(self.root, "New disk", "RJ01234567"))
        moved = self.scan("New disk")[0]
        self.assertEqual(self.row()[1][1], "moved")
        self.assertEqual(self.state(moved), folder_import.MOVED)
        self.asked.reset_mock()
        outcome = folder_import.bring_in(self.history, moved, ask_site=False)
        self.assertEqual((outcome.added, outcome.relinked), (0, 4))
        row, state = self.row()
        self.assertEqual((sorted(self.history.all_ids()), state[1]), (keys, "ok"))
        self.assertEqual((row["title"], asmr_works.info_folder(row)), ("Rain at the Window", moved.folder))
        self.assertEqual(self.state(moved), folder_import.KNOWN)

    def test_a_second_copy_adds_only_what_the_library_lacks(self):
        folder_import.bring_in(self.history, self.own_folder(), ask_site=True)
        self.put("RJ01234567 WAV", "WAV", "01_ Welcome_.wav", size=990_000)
        self.put("RJ01234567 WAV", "MP3", "01_ Welcome_.mp3", size=90_000)
        second = self.scan("RJ01234567 WAV")[0]
        self.assertEqual(self.state(second), folder_import.ELSEWHERE)
        outcome = folder_import.bring_in(self.history, second, ask_site=True)
        self.assertEqual((outcome.added, outcome.skipped), (1, 1))
        self.assertEqual(self.state(second), folder_import.KNOWN)
        row, _state = self.row()
        self.assertIn("WAV/01_ Welcome_.wav", [file["path"] for file in row["files"]])
        self.assertEqual(len(row["files"]), 5)

    def test_new_files_in_a_known_folder(self):
        work = self.own_folder()
        folder_import.bring_in(self.history, work, ask_site=False)
        self.put(os.path.basename(work.folder), "Work", "MP3", "02 Later.mp3")
        again = self.scan()[0]
        candidate = folder_import.review(self.history, [again])[0]
        self.assertEqual((candidate.state, candidate.fresh, candidate.title), (folder_import.MORE, 1, "Rain_At the window"))
        self.assertEqual(folder_import.bring_in(self.history, again, ask_site=False).added, 1)

    def test_new_files_added_without_the_site_go_by_what_it_said_before(self):
        work = self.own_folder()
        folder_import.bring_in(self.history, work, ask_site=True)
        self.put(os.path.basename(work.folder), "Work", "A Extra.mp3")
        self.put("RJ01234567 WAV", "02 Other disk.wav")
        self.asked.reset_mock()
        for again in self.scan():
            self.assertEqual(folder_import.bring_in(self.history, again, ask_site=False).added, 1)
        self.asked.assert_not_called()
        rows = self.history.get_records(self.history.all_ids(), include_raw=True).values()
        new = [row for row in rows if row["title"] in ("A Extra.mp3", "02 Other disk.wav")]
        self.assertEqual([(row["author"], row["rating"], row["published_at"]) for row in new],
                         [("Moonlit Room", "general", "2026-05-05")] * 2)
        self.assertEqual({tuple(self.history.tags_by_id()[row["video_id"]]) for row in new}, {("Rain",)})
        self.assertEqual({asmr_files.stored_info(row["raw_json"])["work_title"] for row in rows}, {"Rain at the Window"})
        # What the site says of these files themselves can still follow.
        outcome = folder_import.bring_in(self.history, self.scan(os.path.basename(work.folder))[0], ask_site=True)
        self.assertEqual((outcome.added, outcome.completed), (0, 1))

    def test_a_reinstalled_app_takes_its_own_downloads_back(self):
        from app.core.asmr import files

        self.addCleanup(setattr, app_config, "download_dir", app_config.download_dir)
        app_config.download_dir = self.root
        for node in models.files(NODES):
            self.put(*files.relative_path(WORK, node).split(os.sep), size=node.size)
        folder = os.path.join(self.root, *files.work_folder(WORK))
        Path(folder, "folder.jpg").write_bytes(JPEG)
        Path(folder, "work.json").write_text(json.dumps({
            "source": "asmr.one", "work_id": 1234567, "work_title": "Rain at the Window", "circle": "Moonlit Room",
            "circle_id": "7", "vas": ["Aoi"], "age": "general", "release": "2026-05-05"}), encoding="utf-8")
        work = self.scan()[0]
        self.assertEqual(len(work.files), 3)
        folder_import.bring_in(self.history, work, ask_site=False)
        row, state = self.row()
        self.assertEqual((row["title"], row["author"], state[1]), ("Rain at the Window", "Moonlit Room", "ok"))
        self.assertEqual({file["storage"] for file in row["files"]}, {"local"})
        self.assertEqual(row["thumbnail_path"], os.path.join(folder, "folder.jpg"))
        folder_import.bring_in(self.history, work, ask_site=True)
        self.assertEqual(sorted(self.history.all_ids()), [f"asmr-1234567-{number}" for number in (501, 502, 503)])
        # At the places this app gives them, they keep the site's names.
        self.assertEqual(self.history.get_record("asmr-1234567-501")["title"], "01: Welcome?.mp3")

    def test_the_picture_that_looks_like_a_cover(self):
        for name in (("scan", "p1.jpg"), ("RJ01234567.jpg",), ("big.png",)):
            self.put("RJ01234567", *name, size=500 if name[-1] == "big.png" else 90)
        self.put("RJ01234567", "01.mp3")
        self.assertTrue(folder_import.own_picture(self.scan()[0]).endswith("RJ01234567.jpg"))
        os.remove(os.path.join(self.root, "RJ01234567", "RJ01234567.jpg"))
        self.assertTrue(folder_import.own_picture(self.scan()[0]).endswith("big.png"))


if __name__ == "__main__":
    unittest.main()
