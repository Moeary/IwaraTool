"""The built-in player's volume hand-over (no window)."""
from __future__ import annotations

import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import patch

HAS_FLET = importlib.util.find_spec("flet") is not None


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class VolumeTests(unittest.TestCase):
    def setUp(self):
        from app.ui.components import player

        self.player, self.page = player, SimpleNamespace()
        self.config = SimpleNamespace(playback_volume=100)
        self.enterContext(patch.object(player, "app_config", self.config))
        self.enterContext(patch.dict(player._VOLUME, clear=True))

    def test_the_mini_player_starts_at_the_volume_set_on_the_video_page(self):
        """Turned down to 50% on the page, the corner player came back at 100%."""
        self.assertEqual(self.player._start_volume(self.page), 100)
        self.player._volume_changed(self.page, 50.0)
        self.player._volume_changed(self.page, "oops")
        self.assertEqual(self.player._start_volume(self.page), 50)
        self.player._keep_volume(self.page)  # the page's player closes before the mini player opens
        self.assertEqual(self.config.playback_volume, 50)

    def test_a_mute_is_handed_on_but_not_remembered_for_later_sessions(self):
        self.player._volume_changed(self.page, 0)
        self.player._keep_volume(self.page)
        self.assertEqual((self.player._start_volume(self.page), self.config.playback_volume), (0, 100))
        self.player._volume_changed(self.page, 250)
        self.assertEqual(self.player._start_volume(self.page), 100)

    def test_each_page_has_its_own_volume(self):
        """In server mode one browser's mute reached every other listener."""
        other = SimpleNamespace()
        self.assertEqual(self.player._start_volume(other), 100)
        self.player._volume_changed(self.page, 20)
        self.player._keep_volume(self.page)
        self.assertEqual((self.player._start_volume(self.page), self.player._start_volume(other)), (20, 100))
        self.player._volume_changed(other, 100.0)  # its player's first report: nothing was changed there
        self.player._keep_volume(other)
        self.assertEqual(self.config.playback_volume, 20)


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class VolumeEventTests(unittest.TestCase):
    def test_flet_resolves_the_volume_event_payload(self):
        """A postponed annotation left a string Flet cannot resolve: the event crashed the session."""
        from flet.controls.control_event import Event, get_event_field_type

        from app.ui.components.player_controls import PlayerVideo

        kind = get_event_field_type(PlayerVideo(playlist=[]), "on_volume_change")
        self.assertIs(getattr(kind, "__origin__", kind), Event)


if __name__ == "__main__":
    unittest.main()
