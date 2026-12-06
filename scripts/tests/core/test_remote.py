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
        from app.core.remote.client import RemoteManager

        client = mock.Mock()
        client.call.return_value = ["ok"]
        client.absolute.side_effect = lambda path: "http://nas" + path + "?iwaratool_token=t" if path else ""
        manager = RemoteManager(client)
        self.assertEqual(manager.get_tasks(), ["ok"])
        client.call.assert_called_with("get_tasks")
        manager.history.get_record("v")
        client.call.assert_called_with("history.get_record", "v")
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
                mock.patch("app.core.remote.connection.RemoteClient.info", return_value={}):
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
                self.assertIsNone(connection.active())
                self.assertFalse(os.path.exists(os.path.join(folder, connection.FILE_NAME)))
            finally:
                connection._state["loaded"] = False


if __name__ == "__main__":
    unittest.main()
