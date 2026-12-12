"""The library keeps the running player and its available actions in sync."""
from __future__ import annotations

import importlib.util
import unittest
from types import SimpleNamespace
from unittest import mock

from app.core.download.locations import STORAGE_REMOTE, FileLocation
from app.presentation.media import video_actions as va


@unittest.skipUnless(importlib.util.find_spec("flet"), "Flet is not installed in this environment")
class LibraryActionsTests(unittest.IsolatedAsyncioTestCase):
    def test_playing_keeps_only_the_external_choice_and_preserves_utilities(self):
        from app.ui.pages.library.record import panel_actions

        for external in (True, False):
            with self.subTest(external=external), mock.patch(
                "app.ui.components.video_actions.video_player.opens_externally", return_value=external
            ):
                actions = va.video_actions(FileLocation(local_path="/tmp/video.mp4"), external_default=external,
                                           url="https://example.test/watch", download=False)
                buttons, more = panel_actions(actions, playing=False)
                label = va.play_external_label if external else va.play_builtin_label
                self.assertEqual(buttons[0].label, label(default=True))
                self.assertEqual(buttons[1].id, va.PLAY_BUILTIN if external else va.PLAY_EXTERNAL)
                self.assertEqual([a.id for a in more], [va.COPY_PATH, va.OPEN_BROWSER, va.COPY_LINK])
                self.assertCountEqual([a.id for a in actions], [a.id for a in buttons + more])

                active, utilities = panel_actions(actions, playing=True)
                self.assertEqual([a.label for a in active], [
                    va.play_external_label(), va.detail_label(), va.open_folder_label()])
                self.assertEqual(utilities, more)

    def test_nas_stream_has_no_extra_local_player(self):
        from app.ui.pages.library.record import panel_actions

        location = FileLocation(storage=STORAGE_REMOTE, remote_path="/mnt/movie.mp4", stream_url="https://example.test/movie")
        with mock.patch("app.ui.components.video_actions.video_player.opens_externally", return_value=False):
            actions = va.video_actions(location, download=False)
            buttons, _ = panel_actions(actions, playing=False)
            self.assertEqual(buttons[0].label, va.play_label(location))
            active, more = panel_actions(actions, playing=True)
            self.assertEqual([a.id for a in more], [va.COPY_NAS_PATH])
            self.assertIn(va.NAS_FOLDER, [a.id for a in active])
            self.assertNotIn(va.PLAY, [a.id for a in active])
            self.assertIn(va.DETAIL, [a.id for a in active])

    async def test_only_a_successful_handoff_of_the_same_video_stops_inline_playback(self):
        from app.ui.pages.library.record import record_menu

        shell = SimpleNamespace(page=object(), downloads=SimpleNamespace(manager=mock.Mock()))
        store = SimpleNamespace(state=SimpleNamespace(playing="v1"), stop=mock.Mock(), by_id={})
        card = SimpleNamespace(history_id="v1", kind="video")
        action = va.VideoAction(va.PLAY_EXTERNAL, "", va.GROUP_PLAY, "/tmp/video.mp4")
        menu = record_menu(shell, store)
        with mock.patch("app.ui.components.video_actions.notice") as notice, mock.patch(
                "app.ui.components.video_actions.video_player.open_local_video",
                side_effect=[(False, "error"), (True, ""), (True, "")]):
            await menu.run(card, action)
            notice.assert_called_once()
            store.stop.assert_not_called()
            shell.downloads.manager.set_videos_watched.assert_not_called()
            store.state.playing = "v2"
            await menu.run(card, action)
            store.stop.assert_not_called()
            store.state.playing = "v1"
            await menu.run(card, action)
            store.stop.assert_called_once_with()
            shell.downloads.manager.set_videos_watched.assert_called_with(["v1"], True)
