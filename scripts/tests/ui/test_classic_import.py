"""The one-time offer to import the Classic build's data (ui/services/classic_import.py)."""
from __future__ import annotations

import asyncio
import importlib.util
import unittest
from types import SimpleNamespace
from unittest import mock

HAS_FLET = importlib.util.find_spec("flet") is not None


class _Config:
    app_data_dir = "/flet-data"

    def __init__(self):
        self.ui = {}

    def get_ui_value(self, key, default=""):
        return self.ui.get(key, default)

    def set_ui_value(self, key, value, *, sync=True):
        self.ui[key] = value

    def get_ui_flag(self, key, default=False):
        return str(self.ui.get(key, default)).lower() in ("true", "1", "yes")


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class OfferTests(unittest.TestCase):
    def _offer(self, config, *, found="/classic", pending=False, platform="darwin", unused=True):
        from app.ui.services import classic_import as service

        shown = []
        with mock.patch.object(service, "app_config", config), \
                mock.patch.object(service, "sys", SimpleNamespace(platform=platform)), \
                mock.patch.object(service.classic_import, "classic_data_dir", return_value=found), \
                mock.patch.object(service.classic_import, "looks_unused", return_value=unused), \
                mock.patch.object(service.backup, "has_pending_restore", return_value=pending), \
                mock.patch.object(service, "notice", lambda *a, **k: shown.append((a, k))):
            asyncio.run(service.offer_classic_import(SimpleNamespace(run_task=lambda *a: None)))
        return [k for _a, k in shown]

    def test_offered_once_when_found(self):
        config = _Config()
        first = self._offer(config)
        self.assertEqual(len(first), 1)
        self.assertTrue(first[0]["action"])
        self.assertEqual(self._offer(config), [])

    def test_not_offered_without_classic_data_or_with_a_pending_restore(self):
        self.assertEqual(self._offer(_Config(), found=""), [])
        config = _Config()
        self.assertEqual(self._offer(config, pending=True), [])
        self.assertNotIn("classic_import_offered", config.ui)  # still offered later

    def test_windows_fresh_copy_offers_to_pick_the_old_folder(self):
        """#41: a new version unpacked elsewhere starts empty; say where to import from."""
        config = _Config()
        first = self._offer(config, found="", platform="win32")
        self.assertEqual(len(first), 1)
        self.assertTrue(first[0]["action"])
        self.assertEqual(self._offer(config, found="", platform="win32"), [])

    def test_windows_copy_in_use_is_left_alone(self):
        self.assertEqual(self._offer(_Config(), platform="win32", unused=False), [])
        self.assertEqual(self._offer(_Config(), found="", platform="win32", unused=False), [])


if __name__ == "__main__":
    unittest.main()
