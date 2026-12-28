"""The Flet launcher avoids the Nuitka build that flet_desktop would mistake for its client."""

from __future__ import annotations

import os
import plistlib
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from app.ui import dev_client, runner
from app.ui.runner import absolutize_path_variables, foreign_client_folder, prepare_environment


class DevelopmentIdentityTests(unittest.TestCase):
    def test_packaged_and_explicit_view_clients_keep_their_identity(self):
        for env in ({"FLET_PLATFORM": "windows"}, {"FLET_VIEW_PATH": "/chosen"}):
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(dev_client.sys, "platform", "win32"):
                dev_client.prepare()
                self.assertEqual(dict(os.environ), env)

    def test_windows_uses_project_icon_and_honours_explicit_app_id(self):
        with mock.patch.dict(os.environ, {"FLET_APP_USER_MODEL_ID": "custom"}, clear=True), \
                mock.patch.object(dev_client.sys, "platform", "win32"):
            dev_client.prepare()
            self.assertEqual(os.environ["FLET_APP_USER_MODEL_ID"], "custom")
            icon = Path(os.environ["FLET_APP_RELAUNCH_ICON"])
            self.assertEqual(icon.name, "icon.ico")
            self.assertTrue(icon.is_file())

    def test_macos_icon_is_cached_per_revision_without_editing_shared_flet(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "Flet.app"
            cache = Path(tmp) / "dev"
            info = source / "Contents/Info.plist"
            icon = Path(tmp) / "logo.png"
            icon.write_bytes(b"first")
            (source / "Contents/MacOS").mkdir(parents=True)
            (source / "Contents/Resources").mkdir()
            (source / "Contents/MacOS/flet").write_bytes(b"client")
            original = dict(CFBundleIdentifier="flet", CFBundleIconName="AppIcon", CFBundleExecutable="flet")
            info.write_bytes(plistlib.dumps(original))

            def make_icon(src, dest, _work):
                dest.write_bytes(src.read_bytes())

            # Exercise copytree (a clone can be unavailable on another filesystem).
            with mock.patch.object(dev_client.subprocess, "run", return_value=mock.Mock(returncode=1)), \
                    mock.patch.object(dev_client, "_mac_icon", side_effect=make_icon) as compile_icon:
                first = dev_client._mac_client(source, icon, cache)
                self.assertEqual(first, dev_client._mac_client(source, icon, cache))
                compile_icon.assert_called_once()
                contents = next(first.glob("*.app")) / "Contents"
                meta = plistlib.loads((contents / "Info.plist").read_bytes())
                self.assertNotIn("CFBundleIconName", meta)
                self.assertEqual(meta["CFBundleIdentifier"], "io.github.moeary.iwaratool.dev")
                self.assertEqual((contents / "Resources" / meta["CFBundleIconFile"]).read_bytes(), b"first")
                icon.write_bytes(b"second")
                self.assertNotEqual(first, dev_client._mac_client(source, icon, cache))
                self.assertEqual(plistlib.loads(info.read_bytes()), original)
                self.assertFalse(list((source / "Contents/Resources").iterdir()))


class ForeignClientTests(unittest.TestCase):
    def test_empty_or_missing_build_folders_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(foreign_client_folder(root))
            (root / "build" / "macos").mkdir(parents=True)
            self.assertIsNone(foreign_client_folder(root))

    def test_a_built_app_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "build" / "macos" / "IwaraTool.app").mkdir(parents=True)
            self.assertEqual(foreign_client_folder(root), root / "build" / "macos")

    def test_other_build_output_does_not_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "build" / "flet-src").mkdir(parents=True)
            self.assertIsNone(foreign_client_folder(root))


class PathVariableTests(unittest.TestCase):
    def test_relative_paths_become_absolute_and_others_stay(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp).resolve()
            env = {"IWARATOOL_DATA_DIR": "data-test", "IWARATOOL_DOWNLOAD_DIR": str(cwd / "dl"), "OTHER": "x"}
            absolutize_path_variables(cwd, env)
            self.assertEqual(env["IWARATOOL_DATA_DIR"], str(cwd / "data-test"))
            self.assertEqual(env["IWARATOOL_DOWNLOAD_DIR"], str(cwd / "dl"))
            self.assertEqual(env["OTHER"], "x")

    def test_unset_variables_stay_unset(self):
        env: dict[str, str] = {}
        absolutize_path_variables(Path.cwd(), env)
        self.assertEqual(env, {})


class PrepareEnvironmentTests(unittest.TestCase):
    """The data folder of v1.2 and earlier (app/paths.py), except on phones."""

    def test_source_checkout_keeps_data_beside_the_project(self):
        env: dict[str, str] = {}
        with mock.patch.object(runner.sys, "platform", "win32"):
            prepare_environment(Path("/repo"), env)
        self.assertEqual(env["IWARATOOL_DATA_DIR"], str(Path("/repo") / "data"))
        self.assertEqual(env["IWARATOOL_DOWNLOAD_DIR"], str(Path("/repo") / "download"))

    def test_macos_leaves_the_folder_to_paths(self):
        env = {"FLET_PLATFORM": "macos", "FLET_APP_STORAGE_DATA": "/store"}
        with mock.patch.object(runner.sys, "platform", "darwin"):
            prepare_environment(Path("/bundle"), env)
        self.assertNotIn("IWARATOOL_DATA_DIR", env)  # ~/Library/Application Support/IwaraTool

    def test_packaged_windows_app_keeps_data_beside_the_program(self):
        env = {"FLET_PLATFORM": "windows", "FLET_APP_STORAGE_DATA": "C:/store"}
        with mock.patch.object(runner.sys, "platform", "win32"), \
                mock.patch.object(runner, "host_executable", return_value=Path("D:/Tools/IwaraTool/IwaraTool.exe")):
            prepare_environment(Path("C:/bundle/app"), env)
        self.assertEqual(env["IWARATOOL_DATA_DIR"], str(Path("D:/Tools/IwaraTool") / "data"))
        self.assertEqual(env["IWARATOOL_DOWNLOAD_DIR"], str(Path("D:/Tools/IwaraTool") / "download"))

    def test_phones_use_flet_storage(self):
        env = {"FLET_PLATFORM": "android", "FLET_APP_STORAGE_DATA": "/store"}
        prepare_environment(Path("/bundle"), env)
        self.assertEqual(env["IWARATOOL_DATA_DIR"], str(Path("/store") / "IwaraTool"))

    def test_explicit_data_dir_wins(self):
        env = {"IWARATOOL_DATA_DIR": "/mine", "FLET_PLATFORM": "macos", "FLET_APP_STORAGE_DATA": "/store"}
        prepare_environment(Path("/repo"), env)
        self.assertEqual(env["IWARATOOL_DATA_DIR"], "/mine")


class EntryOrderTests(unittest.TestCase):
    def test_staged_restore_is_applied_before_the_settings_are_read(self):
        """Importing app.config reads config.ini; a restore applied after it would be written over."""
        source = (Path(__file__).resolve().parents[3] / "main.py").read_text(encoding="utf-8")
        # Only these may come first: none of them reads the settings (the browser page never gets past its own line).
        first = re.search(r"^ *(from app\.(?!ui\.runner\b|paths\b|browser\.boot\b)|from app import (?!(?:bootstrap|startup)\b)|import app\b)",
                          source, re.MULTILINE)
        self.assertIsNotNone(first)
        self.assertLess(source.index("bootstrap.restore_pending_backup()"), first.start())

    def test_opening_the_log_does_not_read_the_settings(self):
        with tempfile.TemporaryDirectory() as data:
            done = subprocess.run(
                [sys.executable, "-c", "import sys; from app import bootstrap, startup; startup.open_log(); "
                                       "print('app.config' in sys.modules, 'flet' in sys.modules)"],
                cwd=Path(__file__).resolve().parents[3], env=dict(os.environ, IWARATOOL_DATA_DIR=data),
                capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stdout.split(), ["False", "False"], done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
