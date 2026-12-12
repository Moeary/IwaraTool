"""Downloads on an IwaraTool server (app/core/remote): the wire format, the forwarding manager, the pairing."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock


class ProtocolTests(unittest.TestCase):
    def test_tasks_and_nfo_survive_the_trip(self):
        from app.core.models import DownloadTask, TaskStatus
        from app.core.nfo import NfoInfo
        from app.core.remote import protocol

        task = DownloadTask(task_id="t", url="u", video_id="v", status=TaskStatus.FAILED, raw_json="{...}")
        data = protocol.encode({"tasks": [task], "info": NfoInfo(title="x", tags=("a", "b")), "pair": ("p", 1)},
                               light_tasks=True)
        back = protocol.decode(data)
        self.assertEqual((back["tasks"][0].status, back["tasks"][0].raw_json), (TaskStatus.FAILED, ""))
        self.assertEqual(back["info"], NfoInfo(title="x", tags=("a", "b")))
        self.assertEqual(back["pair"], ["p", 1])
        self.assertEqual(protocol.decode(protocol.encode({"status": TaskStatus.COMPLETED})), {"status": "completed"})

    def test_only_listed_calls(self):
        from app.core.remote import protocol
        from app.server import api

        with self.assertRaises(LookupError):
            api.dispatch("apply_config", [], {})
        with self.assertRaises(LookupError):
            api.dispatch("history.delete_everything", [], {})
        self.assertNotIn("_open_system_path", protocol.MANAGER_METHODS)


class RemoteManagerTests(unittest.TestCase):
    def test_calls_forward_and_unknown_names_fail(self):
        from app.core.remote.client import LOOKUP_TIMEOUT, RemoteManager

        client = mock.Mock()
        client.call.return_value = ["ok"]
        client.absolute.side_effect = lambda path: "http://nas" + path + "?iwaratool_token=t" if path else ""
        manager = RemoteManager(client)
        self.assertEqual(manager.get_tasks(), ["ok"])
        client.call.assert_called_with("get_tasks")
        manager.history.get_record("v")  # a lookup a page waits for: a short time limit
        client.call_within.assert_called_with(LOOKUP_TIMEOUT, "history.get_record", "v")
        with self.assertRaises(AttributeError):
            manager.apply_config
        self.assertTrue(manager.remote)

    def test_library_snapshot_keeps_file_addresses(self):
        from app.core.remote.client import RemoteManager

        client = mock.Mock()
        client.call.return_value = {"records": [{"video_id": "v"}], "states": {"v": ["ok", "ok", "", True]},
                                    "tags": {"v": ["a"]}, "infos": {}, "media": {"/nas/v.mp4": "/media/f/x/v.mp4"}}
        client.absolute.side_effect = lambda path: "http://nas" + path
        manager = RemoteManager(client)
        records, states, tags, infos = manager.library_snapshot()
        self.assertEqual((records, states["v"], tags["v"]), ([{"video_id": "v"}], ("ok", "ok", "", True), ("a",)))
        self.assertEqual(manager.media_url("/nas/v.mp4"), "http://nas/media/f/x/v.mp4")
        self.assertEqual(manager.media_url("/elsewhere.mp4"), "")


class ConnectionTests(unittest.TestCase):
    def test_pairing_is_kept_and_forgotten(self):
        from app.core.remote import connection

        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"IWARATOOL_DATA_DIR": folder}), \
                mock.patch.object(connection, "pair", return_value={"token": "tok", "version": "1.4.0", "name": "nas"}), \
                mock.patch("app.core.remote.connection.RemoteClient.info", return_value={}), \
                mock.patch("app.core.remote.connection.RemoteClient.unpair", return_value=True) as unpair:
            connection._state["loaded"] = False
            try:
                self.assertIsNone(connection.active())
                found = connection.connect("192.168.1.2:8550", "pw", "phone")
                self.assertEqual((found.url, found.token, found.name), ("http://192.168.1.2:8550", "tok", "nas"))
                self.assertTrue(os.path.isfile(os.path.join(folder, connection.FILE_NAME)))
                connection._state["loaded"] = False  # a new start reads the file
                self.assertEqual(connection.backend(), found)
                self.assertIsNotNone(connection.active())
                connection.disconnect()
                unpair.assert_called_once()  # the NAS forgets this device too
                self.assertIsNone(connection.active())
                self.assertFalse(os.path.exists(os.path.join(folder, connection.FILE_NAME)))
            finally:
                connection._state["loaded"] = False

    def test_a_renamed_server_shows_its_new_name(self):
        from app.core.remote import connection

        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"IWARATOOL_DATA_DIR": folder}), \
                mock.patch.object(connection, "pair", return_value={"token": "tok", "version": "1.4.0",
                                                                    "name": "IwaraTool-15b712bd2567"}), \
                mock.patch("app.core.remote.connection.RemoteClient.info",
                           return_value={"version": "1.4.1", "name": "Home NAS"}):
            connection._state["loaded"] = False
            try:
                connection.connect("nas:8550", "pw", "phone")
                manager = connection.active()
                found = connection.refresh_info()
                self.assertEqual((found.name, found.version, found.token), ("Home NAS", "1.4.1", "tok"))
                self.assertIs(connection.active(), manager)
                connection._state["loaded"] = False
                self.assertEqual(connection.backend().name, "Home NAS")
            finally:
                connection._state["loaded"] = False


class LibraryImportTests(unittest.TestCase):
    def setUp(self):
        import threading
        from types import SimpleNamespace

        from app.core.history import DownloadHistory

        self.folder = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.folder.name, "downloads")
        os.makedirs(os.path.join(self.root, "author"))
        self.history = DownloadHistory(os.path.join(self.folder.name, "history.db"))
        self.index: dict[str, str] = {}
        self.manager = SimpleNamespace(
            history=self.history, _existing_file_index_lock=threading.Lock(), _existing_file_index_built_at=5,
            _get_existing_file_index=lambda: dict(self.index), _temporary_output_dirs=lambda root: set())

    def tearDown(self):
        self.folder.cleanup()

    def file(self, *parts: str) -> str:
        path = os.path.join(self.root, *parts)
        with open(path, "wb") as handle:
            handle.write(b"x")
        return path

    def test_records_follow_their_files_on_the_nas(self):
        from app.config import AppConfig
        from app.core.remote import library_import

        by_id = self.file("author", "Title [abcdefgh12].mp4")
        self.index["abcdefgh12"] = by_id
        by_name = self.file("author", "renamed by hand.mp4")
        cover = self.file("author", "renamed by hand.jpg")
        self.history.upsert_downloaded({"video_id": "known1234", "title": "NAS copy", "file_path": "/nas/k.mp4"})
        records = [
            {"video_id": "abcdefgh12", "title": "By id", "author": "a", "tags_json": '["x"]',
             "file_path": r"C:\\Users\\me\\Title [abcdefgh12].mp4", "downloaded_at": "2025-01-02 03:04:05",
             "watched_at": "2025-02-03 04:05:06", "likes": "7"},
            {"video_id": "byname5678", "title": "By name", "file_path": "/Users/me/IwaraTool/renamed by hand.mp4"},
            {"video_id": "nowhere999", "title": "Not copied", "file_path": "/Users/me/gone.mp4"},
            {"video_id": "known1234", "title": "Local copy", "watched_at": "2025-03-04 05:06:07"},
            {"title": "no id"},
        ]
        with mock.patch.object(AppConfig, "download_dir", self.root):
            counts = library_import.merge(self.manager, records)
        self.assertEqual(counts, {"added": 2, "already": 1, "missing": 1})
        self.assertEqual(self.manager._existing_file_index_built_at, 0)  # files copied just now count
        first = self.history.get_record("abcdefgh12", include_raw=True)
        self.assertEqual((first["file_path"], first["downloaded_at"], first["watched_at"], first["likes"], first["tags_json"]),
                         (by_id, "2025-01-02 03:04:05", "2025-02-03 04:05:06", 7, '["x"]'))
        second = self.history.get_record("byname5678")
        self.assertEqual((second["file_path"], second["thumbnail_path"], second["storage"]), (by_name, cover, "local"))
        self.assertIsNone(self.history.get_record("nowhere999"))
        known = self.history.get_record("known1234")
        self.assertEqual((known["title"], known["file_path"], known["watched_at"]), ("NAS copy", "/nas/k.mp4", "2025-03-04 05:06:07"))

    def test_one_import_scans_once_and_does_not_guess_between_same_named_files(self):
        from app.config import AppConfig
        from app.core.remote import library_import

        os.makedirs(os.path.join(self.root, "other"))
        self.file("author", "same name.mp4")
        self.file("other", "same name.mp4")
        unique = self.file("author", "only here.mp4")
        calls = []
        self.manager._get_existing_file_index = lambda: calls.append(1) or {}
        with mock.patch.object(AppConfig, "download_dir", self.root), \
                mock.patch.object(library_import, "_files_by_name", wraps=library_import._files_by_name) as scan:
            first = library_import.merge(self.manager, [{"video_id": "dupe00001", "file_path": "/x/same name.mp4"}], "imp1")
            second = library_import.merge(self.manager, [{"video_id": "uniq00002", "file_path": "/x/only here.mp4"}], "imp1")
            self.assertEqual((len(calls), scan.call_count), (1, 1))  # the second batch reused the first's scan
            late = self.file("author", "copied later.mp4")
            again = library_import.merge(self.manager, [{"video_id": "late00003", "file_path": "/x/copied later.mp4"}], "imp2")
        self.assertEqual(first, {"added": 0, "already": 0, "missing": 1})
        self.assertEqual(second, {"added": 1, "already": 0, "missing": 0})
        self.assertEqual(again, {"added": 1, "already": 0, "missing": 0})  # a new import scans again
        self.assertEqual(self.history.get_record("uniq00002")["file_path"], unique)
        self.assertEqual(self.history.get_record("late00003")["file_path"], late)

    def test_send_goes_in_batches(self):
        from app.core.remote import library_import

        client = mock.Mock()
        client.call.side_effect = lambda method, batch, import_id: {"added": len(batch), "already": 0, "missing": 0}
        seen = []
        counts = library_import.send(mock.Mock(client=client), [{"video_id": str(i)} for i in range(120)],
                                     progress=lambda done, total: seen.append((done, total)))
        self.assertEqual(counts["added"], 120)
        self.assertEqual(seen, [(50, 120), (100, 120), (120, 120)])
        self.assertEqual(client.call.call_args_list[0].args[0], "import_library")

    def test_older_nas_receives_only_iwara_rows_without_private_paths(self):
        from app.core.remote import library_import

        self.enterContext(mock.patch("app.core.hanime1.enabled", return_value=True))
        client = mock.Mock()
        client.info.return_value = {"downloads": True}
        client.call.return_value = {"added": 1}
        rows = [{"video_id": "42", "file_path": "/devices/A/clip.mp4", "thumbnail_path": "/devices/A/clip.jpg"},
                {"video_id": "hanime1-42", "title": "private", "file_path": "/devices/B/clip.mp4"},
                {"video_id": "45", "source_site": "hanime1", "source_url": "https://hanime1.me/watch?v=46"}]
        counts = library_import.send(mock.Mock(client=client), rows)
        self.assertEqual((counts["added"], counts["unsupported"], counts["conflicts"]), (1, 1, 1))
        client.call.assert_called_once()
        sent, = client.call.call_args.args[1]
        self.assertEqual((sent["file_path"], sent["video_id"], sent["source_site"]), ("clip.mp4", "42", "tv"))
        self.assertNotIn("/devices/", str(sent))
        self.assertEqual(rows[0]["file_path"], "/devices/A/clip.mp4")

    def test_optional_sites_need_an_explicit_list_with_exact_names(self):
        from app.core.remote import library_import

        remote = mock.Mock()
        wanted = {"tv", "ai", "hanime1", "unknown"}
        with mock.patch("app.core.hanime1.enabled", return_value=True):
            for info in ({}, {"library_sources": "hanime1"}, {"library_sources": {"hanime1": False}},
                         {"library_sources": ["other-hanime1"]}):
                remote.client.info.return_value = info
                self.assertEqual(library_import.supported_sites(remote, wanted), {"tv", "ai"})
            remote.client.info.return_value = {"library_sources": ["tv", "ai", "hanime1", "unknown"]}
            self.assertEqual(library_import.supported_sites(remote, wanted), {"tv", "ai", "hanime1"})
        remote.client.info.reset_mock()
        self.assertEqual(library_import.supported_sites(remote, ["tv", "ai"]), {"tv", "ai"})
        remote.client.info.assert_not_called()

    def test_a_disabled_client_never_sends_hanime_metadata_to_a_capable_nas(self):
        from app.core.remote import library_import

        remote = mock.Mock()
        remote.client.info.return_value = {"library_sources": ["tv", "ai", "hanime1"]}
        with mock.patch("app.core.hanime1.enabled", return_value=False):
            counts = library_import.send(remote, [{"video_id": "hanime1-42", "title": "Private title"}])
        self.assertEqual(counts["unsupported"], 1)
        remote.client.call.assert_not_called()
        remote.client.info.assert_not_called()

    def test_renamed_video_requires_a_matching_named_sidecar_and_rejects_contradictions(self):
        from app.config import AppConfig
        from app.core.remote import library_import

        def sidecar(name, value):
            with open(os.path.join(self.root, name + ".nfo"), "w", encoding="utf-8") as f:
                f.write(f'<movie><uniqueid type="hanime1">{value}</uniqueid></movie>')

        renamed = self.file("renamed.mp4")
        sidecar("movie", 42)
        row = {"video_id": "hanime1-42", "file_path": "renamed.mp4"}
        with mock.patch.object(AppConfig, "download_dir", self.root), \
                mock.patch("app.core.hanime1.enabled", return_value=True):
            self.assertEqual(library_import.merge(self.manager, [row])["conflicts"], 1)
            sidecar("renamed", 42)
            other = {"video_id": "42", "file_path": "renamed.mp4"}
            self.assertEqual(library_import.merge(self.manager, [other])["conflicts"], 1)
            self.assertEqual(library_import.merge(self.manager, [row])["added"], 1)
            self.assertEqual(self.history.get_record("hanime1-42")["file_path"], renamed)
            self.index["hanime1-43"] = self.file("name_hanime1-43.mp4")
            sidecar("name_hanime1-43", 44)
            self.assertEqual(library_import.merge(self.manager, [{"video_id": "hanime1-43"}])["conflicts"], 1)

    def test_filename_site_and_existing_path_claims_are_checked_before_import(self):
        from app.config import AppConfig
        from app.core.remote import library_import

        self.file("plain.mp4")
        self.file("hanime1-43.mp4")
        self.file("hanime1-44_hanime1-45.mp4")
        claimed = self.file("already used.mp4")
        self.history.upsert_downloaded({"video_id": "other", "file_path": claimed})
        rows = [{"video_id": "42", "source_site": "hanime1", "file_path": "plain.mp4"},
                {"video_id": "43", "source_site": "tv", "file_path": "hanime1-43.mp4"},
                {"video_id": "44", "file_path": "hanime1-44_hanime1-45.mp4"},
                {"video_id": "45", "file_path": "already used.mp4"},
                {"video_id": "hanime1-46", "native_id": "42"},
                {"video_id": "other", "source_site": "ai", "watched_at": "later"}]
        with mock.patch.object(AppConfig, "download_dir", self.root), \
                mock.patch("app.core.hanime1.enabled", return_value=True):
            result = library_import.merge(self.manager, rows)
            self.assertEqual((result["added"], result["conflicts"]), (0, len(rows)))
            self.assertFalse(self.history.get_record("other")["watched_at"])
            self.file("author", "clip_HANIME1-42.mp4")
            self.index["hanime1-42"] = ""
            duplicate = {"video_id": "42", "source_site": "hanime1", "file_path": "clip_HANIME1-42.mp4"}
            self.assertEqual(library_import.merge(self.manager, [duplicate])["conflicts"], 1)
            self.index.clear()
            result = library_import.merge(self.manager, [duplicate, duplicate])
            self.assertEqual(result, {"added": 1, "already": 1, "missing": 0})
            imported = self.history.get_record("hanime1-42")
            self.assertEqual((imported["native_id"], imported["source_url"]), ("42", "https://hanime1.me/watch?v=42"))
            self.assertIsNone(self.history.get_record("42"))



class NasDownloadStateTests(unittest.TestCase):
    """While connected, pages mark what the NAS downloaded or queued; this device's records are not mixed in."""

    def setUp(self):
        import threading

        from app.core.history import DownloadHistory
        from app.core.subscription.items import SubscriptionItemsMixin
        from app.core.subscription.sources import SubscriptionSourcesMixin
        from app.core.subscription.store import SubscriptionStore

        self.folder = tempfile.TemporaryDirectory()
        db = os.path.join(self.folder.name, "history.db")
        self.local_file = os.path.join(self.folder.name, "local.mp4")
        open(self.local_file, "wb").close()

        class Manager(SubscriptionItemsMixin, SubscriptionSourcesMixin):
            def _ensure_subscription_thumbnail_cache(self, *_args):
                return ""

        self.manager = Manager()
        self.manager.subscriptions = SubscriptionStore(db)
        self.manager.history = DownloadHistory(db)
        self.manager._lock = threading.Lock()
        self.manager._tasks = {}
        self.source = self.manager.subscriptions.add_source("author", "alice", "Alice")
        self.manager.subscriptions.upsert_items(self.source, [{"video_id": v, "title": v}
                                                              for v in ("local1", "nasdone", "nasmove", "nasqueue")])
        # Downloaded on this device before connecting.
        self.manager.history.upsert_downloaded({"video_id": "local1", "file_path": self.local_file})
        self.nas = mock.Mock()
        self.nas.download_states.return_value = {"nasdone": {"status": "downloaded", "task": ""},
                                                 "nasmove": {"status": "moved", "task": ""},
                                                 "nasqueue": {"status": "", "task": "pending"}}

    def tearDown(self):
        self.folder.cleanup()

    def states(self, connected: bool):
        from app.presentation.subscription.item_queries import item_state

        with mock.patch("app.core.remote.connection.active", return_value=self.nas if connected else None):
            items = self.manager.get_subscription_items(self.source)
            sources = self.manager.get_subscription_sources()
            recent = self.manager.get_subscription_recent_items(8, resolve_thumbnails=False)
        return ({i["video_id"]: item_state(i) for i in items}, sources[0]["downloaded_count"],
                {i["video_id"]: item_state(i) for i in recent[self.source]})

    def test_subscriptions_show_this_device_or_the_nas_never_both(self):
        local, local_count, local_recent = self.states(connected=False)
        self.assertEqual(local["local1"], "downloaded")
        self.assertNotIn(local["nasdone"], ("downloaded", "moved", "queued"))
        self.assertEqual(local_count, 1)
        self.assertEqual(local_recent, local)
        self.nas.download_states.assert_not_called()  # nothing of the NAS is read without a connection

        nas, nas_count, nas_recent = self.states(connected=True)
        self.assertNotIn(nas["local1"], ("downloaded", "moved"))
        self.assertEqual((nas["nasdone"], nas["nasmove"], nas["nasqueue"]), ("downloaded", "moved", "queued"))
        self.assertEqual(nas_count, 2)
        self.assertEqual(nas_recent, nas)

    def test_a_nas_that_does_not_answer_marks_nothing(self):
        from app.core.remote.client import RemoteError

        self.nas.download_states.side_effect = RemoteError("timed out")
        nas, count, _recent = self.states(connected=True)
        self.assertEqual(count, 0)
        self.assertFalse({"downloaded", "moved"} & set(nas.values()))

    def test_marking_downloaded_goes_to_the_nas(self):
        self.nas.mark_video_items_downloaded.return_value = 1
        self.nas.restore_subscription_items_downloaded.return_value = 0
        with mock.patch("app.core.remote.connection.active", return_value=self.nas):
            self.assertEqual(self.manager.mark_subscription_items_downloaded(["nasqueue"]), 1)
            self.manager.restore_subscription_items_downloaded(["nasmove"])
        self.assertIsNone(self.manager.history.get_record("nasqueue"))  # not in this device's records
        self.assertEqual(self.nas.mark_video_items_downloaded.call_args.args[0][0]["video_id"], "nasqueue")
        self.nas.restore_subscription_items_downloaded.assert_called_once_with(["nasmove"])

    def test_the_server_answers_from_its_own_records_and_tasks(self):
        from types import SimpleNamespace

        from app.core.models import TaskStatus
        from app.presentation.search.download_status import SearchDownloadStatus, statuses_from_states
        from app.server import api

        manager = SimpleNamespace(
            history=self.manager.history,
            get_tasks=lambda: [SimpleNamespace(video_id="Queued1", status=TaskStatus.QUEUED_META)])
        with mock.patch.object(api, "_manager", return_value=manager):
            states = api.dispatch("download_states", [["local1", "queued1", "unknown"]], {})
        self.assertEqual(states, {"local1": {"status": "downloaded", "task": ""},
                                  "queued1": {"status": "", "task": "queued_meta"}})
        self.assertEqual(statuses_from_states(states, ["local1", "unknown"]),
                         {"local1": SearchDownloadStatus.DOWNLOADED, "unknown": SearchDownloadStatus.NOT_DOWNLOADED})

    def test_an_older_server_answers_from_its_records(self):
        from app.core.remote.client import NotAvailable, RemoteManager

        client = mock.Mock()

        def call_within(_timeout, method, *args):
            if method == "download_states":
                raise NotAvailable("download_states is not available")
            return {"nasdone": {"video_id": "nasdone"}}

        client.call_within.side_effect = call_within
        self.assertEqual(RemoteManager(client).download_states(["nasdone", "other"]),
                         {"nasdone": {"status": "downloaded", "task": ""}})

    def test_playing_a_downloaded_copy_uses_the_nas_copy_while_connected(self):
        from app.core.playback import video_player

        self.nas.downloaded_media.return_value = "https://nas/media/v.mp4?t=1"
        with mock.patch("app.core.remote.connection.active", return_value=self.nas), \
                mock.patch.object(video_player, "downloaded_copy", return_value="/local/v.mp4") as local:
            self.assertEqual(video_player.downloaded_target("v", object()), "https://nas/media/v.mp4?t=1")
            local.assert_not_called()
        with mock.patch("app.core.remote.connection.active", return_value=None), \
                mock.patch.object(video_player, "downloaded_copy", return_value="/local/v.mp4"):
            self.assertEqual(video_player.downloaded_target("v", object()), "/local/v.mp4")
        self.nas.downloaded_media.assert_called_once_with("v")


class NasLibraryActionTests(unittest.TestCase):
    def test_a_nas_file_can_be_saved_to_this_device(self):
        from app.core.download.locations import FileLocation
        from app.presentation.media import video_actions as va

        location = FileLocation(file_path="/downloads/a/v.mp4", stream_url="https://nas:8550/media/f/sig/v.mp4")
        saves = [a for a in va.video_actions(location, save_to_device=True) if a.id == va.SAVE_TO_DEVICE]
        self.assertEqual([a.value for a in saves], ["/downloads/a/v.mp4"])
        self.assertFalse([a for a in va.video_actions(location, save_to_device=False) if a.id == va.SAVE_TO_DEVICE])


if __name__ == "__main__":
    unittest.main()
