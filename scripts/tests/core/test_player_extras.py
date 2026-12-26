"""Built-in player extras: resume positions, saved frames and the Android build wiring."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as xml
from pathlib import Path
from unittest import mock

from app.config import app_config
from app.core.playback import positions, snapshots

TOOLS = Path(__file__).resolve().parents[3] / "scripts" / "tools"


class ResumePositionTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        patcher = mock.patch.object(positions, "_path", lambda: str(Path(self.folder.name) / positions.FILE_NAME))
        patcher.start()
        self.addCleanup(patcher.stop)
        positions._cache = None
        self.addCleanup(setattr, positions, "_cache", None)
        saved = app_config.playback_resume_enabled
        app_config.playback_resume_enabled = True
        self.addCleanup(setattr, app_config, "playback_resume_enabled", saved)

    def test_a_video_continues_where_it_stopped_after_a_restart(self):
        positions.remember("abc", 95_000, 600_000)
        positions._cache = None  # as if the app started again
        self.assertEqual(positions.resume_position("abc"), 95_000)

    def test_barely_started_or_finished_videos_start_over(self):
        positions.remember("abc", 95_000, 600_000)
        positions.remember("abc", 590_000, 600_000)
        self.assertEqual(positions.resume_position("abc"), 0)
        positions.remember("abc", 3_000, 600_000)
        self.assertEqual(positions.resume_position("abc"), 0)

    def test_the_setting_turns_resuming_off(self):
        positions.remember("abc", 95_000, 600_000)
        app_config.playback_resume_enabled = False
        self.assertEqual(positions.resume_position("abc"), 0)

    def test_only_the_most_recent_videos_are_kept(self):
        with mock.patch.object(positions, "KEEP", 2):
            for video_id in ("a", "b", "c"):
                positions.remember(video_id, 60_000, 600_000)
        self.assertEqual([positions.resume_position(v) for v in ("a", "b", "c")], [0, 60_000, 60_000])


class SnapshotTests(unittest.TestCase):
    def test_frames_go_to_a_screenshots_folder_beside_the_downloads(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(type(app_config), "download_dir", folder):
            path = snapshots.save_snapshot(b"png", "abc", 3_725_000)
            self.assertEqual(Path(path).parent, Path(folder) / snapshots.FOLDER)
            self.assertTrue(Path(path).name.startswith("abc_1-02-05_"))
            self.assertEqual(Path(path).read_bytes(), b"png")


class VideoWiringTests(unittest.TestCase):
    """The player patches against the flet-video that is installed: a moved anchor fails here, not in a build."""

    def setUp(self):
        sys.path.insert(0, str(TOOLS))
        self.addCleanup(sys.path.remove, str(TOOLS))

    def test_our_dart_controls_read_the_theme_the_client_is_built_on(self):
        """flutter/material's ``Theme`` is another one than the app's: a control reading it gets the defaults."""
        for path in sorted(TOOLS.glob("*.dart")):
            source = path.read_text(encoding="utf-8")
            for old in ("package:flutter/material.dart", "package:flutter/cupertino.dart"):
                self.assertNotIn(old, source, path.name)

    def test_every_player_patch_applies_to_the_installed_flet_video_once(self):
        import flet_build
        import flet_video

        installed = Path(flet_video.__file__).resolve().parents[1] / "flutter" / "flet_video"
        with tempfile.TemporaryDirectory() as folder:
            extension = Path(folder) / "flet_video"
            shutil.copytree(installed, extension)
            for _ in range(2):  # a second build over the same project
                flet_build.wire_player_gestures(extension)
                flet_build.wire_player_android(extension)
                flet_build.wire_player_order(extension)
            source = extension / "lib" / "src"
            video = (source / "video.dart").read_text(encoding="utf-8")
            tracks = (source / "utils" / "tracks.dart").read_text(encoding="utf-8")
            for wired in ("late PlayerGestures _gestures;", "playerShape(widget.control.getString(",
                          "listenToPlaylistIndex(_player, control, () => _arranging);",
                          'case "arrange_playlist":', 'case "enter_picture_in_picture":'):
                self.assertEqual(video.count(wired), 1, wired)
            self.assertEqual(tracks.count("if (!quiet()) control.triggerEvent('playlist_index_change'"), 1)
            self.assertTrue((source / "player_order.dart").is_file())


ACTIVITY = """package io.example.app

import io.flutter.embedding.android.FlutterFragmentActivity

class MainActivity : FlutterFragmentActivity()
"""
MANIFEST = """<manifest><application><activity
            android:name=".MainActivity"
            android:exported="true"></activity></application></manifest>"""


class AndroidWiringTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(TOOLS))
        self.addCleanup(sys.path.remove, str(TOOLS))

    def test_activity_bridge_service_and_picture_in_picture_are_installed_once(self):
        import flet_build

        with tempfile.TemporaryDirectory() as folder:
            android = Path(folder)
            kotlin = android / "app" / "src" / "main" / "kotlin" / "io" / "example" / "app"
            kotlin.mkdir(parents=True)
            (kotlin / "MainActivity.kt").write_text(ACTIVITY)
            manifest = android / "app" / "src" / "main" / "AndroidManifest.xml"
            manifest.write_text(MANIFEST)
            flet_build.install_android_playback(android)
            flet_build.install_android_playback(android)  # a later build over the same project
            self.assertEqual(sorted(p.name for p in kotlin.iterdir()),
                             ["Artwork.kt", "LyricsOverlay.kt", "MainActivity.kt", "PdfService.kt", "PlaybackBridge.kt",
                              "PlaybackService.kt", "SiteSignInActivity.kt", "WorkFiles.kt"])
            for file in kotlin.iterdir():
                self.assertTrue(file.read_text(encoding="utf-8").startswith("package io.example.app\n"), file.name)
            self.assertEqual(manifest.read_text(encoding="utf-8").count('android:supportsPictureInPicture="true"'), 1)
            self.assertEqual(manifest.read_text(encoding="utf-8").count('android:process=":site_login"'), 1)
            self.assertIn('android:exported="false"', manifest.read_text(encoding="utf-8"))
            # PDFs are drawn in a process that can reach nothing, and other apps get only the file opened with them.
            added = xml.fromstring(manifest.read_text(encoding="utf-8").replace("android:", "")).find("application")
            service, provider = added.findall("service"), added.findall("provider")
            self.assertEqual([(s.get("name"), s.get("isolatedProcess"), s.get("exported")) for s in service],
                             [(".PdfService", "true", "false")])
            self.assertEqual([(p.get("name"), p.get("exported")) for p in provider], [(".OpenedFiles", "false")])
            lent = xml.fromstring((android / "app/src/main/res/xml/opened_files.xml").read_bytes())
            self.assertEqual([(path.tag, path.get("path")) for path in lent], [("cache-path", "opened/")])

    def test_native_sign_in_is_registered_once_in_apk(self):
        import flet_build

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "lib").mkdir()
            dart = root / "lib/flet_generated.dart"
            dart.write_text("import 'package:flet/flet.dart';\nList<FletExtension> extensions = [\n];\n")
            flet_build.wire_android_login(root)
            flet_build.wire_android_login(root)
            self.assertTrue((dart.parent / "site_login.dart").is_file())
            self.assertEqual(dart.read_text().count("SiteLoginExtension(),"), 1)
            flet_build.wire_own_controls(root)  # beside it, in every client
            flet_build.wire_own_controls(root)
            self.assertTrue((dart.parent / "lyrics_view.dart").is_file())
            self.assertTrue((dart.parent / "backdrop_view.dart").is_file())
            for extension in ("SiteLoginExtension(),", "LyricsExtension(),", "import 'lyrics_view.dart';",
                              "BackdropExtension(),", "import 'backdrop_view.dart';"):
                self.assertEqual(dart.read_text().count(extension), 1)

    def test_flutters_errors_are_passed_on_by_every_flet_app_of_the_client(self):
        import flet_build

        with tempfile.TemporaryDirectory() as folder:
            main = Path(folder) / "lib/main.dart"
            main.parent.mkdir()
            main.write_text("import 'flet_generated.dart';\nvoid main() {\n  for (var ext in extensions) {\n  }\n}\n"
                            "Widget dev() {\n  return FletApp(\n  );\n}\nWidget app() {\n  return FletApp(\n  );\n}\n")
            flet_build.wire_client_errors(Path(folder))
            flet_build.wire_client_errors(Path(folder))  # a second build with the same project
            source = main.read_text()
            self.assertEqual((source.count("errorsHandler: clientErrors,"), source.count("watchClientErrors();"),
                              source.count("import 'client_errors.dart';")), (2, 1, 1))
            self.assertLess(source.index("watchClientErrors();"), source.index("for (var ext"))
            self.assertTrue((main.parent / "client_errors.dart").is_file())

    def test_an_unknown_activity_stops_the_build(self):
        import flet_build

        with tempfile.TemporaryDirectory() as folder:
            kotlin = Path(folder) / "app" / "src" / "main" / "kotlin" / "x"
            kotlin.mkdir(parents=True)
            (kotlin / "MainActivity.kt").write_text("package x\n\nclass MainActivity : FlutterActivity()\n")
            with self.assertRaises(SystemExit):
                flet_build.install_android_playback(Path(folder))

    def test_android_helpers_ask_the_activity_for_nothing_while_it_is_constructed(self):
        """A field reading a system service crashed the app at start: the activity makes these in its constructor."""
        folder = Path(__file__).resolve().parents[2] / "tools" / "android"
        for name in ("LyricsOverlay.kt", "PlaybackBridge.kt"):
            for line in (folder / name).read_text(encoding="utf-8").splitlines():
                if line.startswith(("    private val ", "    private var ", "    val ", "    var ")) and "activity." in line:
                    self.assertIn("by lazy", line, name)

    def test_the_lyrics_process_gets_a_clear_window_on_macos(self):
        import flet_build

        with tempfile.TemporaryDirectory() as folder:
            window = Path(folder) / "Runner" / "MainFlutterWindow.swift"
            window.parent.mkdir()
            window.write_text("    let flutterViewController = FlutterViewController()\n    let windowFrame = self.frame\n")
            flet_build.clear_macos_lyrics_window(Path(folder))
            flet_build.clear_macos_lyrics_window(Path(folder))
            self.assertEqual(window.read_text().count("backgroundColor = .clear"), 1)

    def test_the_build_declares_the_playback_service(self):
        import tomllib

        import build

        android = tomllib.loads(build.PYPROJECT.format(version="1.0"))["tool"]["flet"]["android"]
        self.assertTrue(android["permission"]["android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK"])
        self.assertTrue(android["permission"]["android.permission.SYSTEM_ALERT_WINDOW"])
        self.assertEqual(android["service"][".PlaybackService"]["foregroundServiceType"], "mediaPlayback")


if __name__ == "__main__":
    unittest.main()
