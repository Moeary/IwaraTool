"""Flet's pinned build command with the player's native additions wired in.

* the mobile gesture callbacks (``player_gestures.dart``);
* Android picture-in-picture, background playback and portrait fullscreen
  (``player_android.dart`` and the Kotlin files in ``android/``);
* Android: a work's PDF as pictures, and files opened in another app (``site_login.dart``, ``android/WorkFiles.kt``);
* the audio player's subtitle panel and the picture behind it, controls of our own (``lyrics_view.dart``,
  ``backdrop_view.dart``);
* another order for a playlist that plays (``arrange_playlist``, ``player_order.dart``), without the gap
  of opening it anew: the audio player's shuffled queue;
* Flutter's own errors reach ``page.on_error``, as with Flet's stock client (``client_errors.dart``);
* the WebAssembly page measures its texts again when a font arrives (``app/server/page.py``).
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

from flet_cli.commands.build import Command

sys.path.append(str(Path(__file__).resolve().parents[2]))
from app.server import page as web_page  # noqa: E402

_DART = Path(__file__).with_name("player_gestures.dart")
_ANDROID_DART = Path(__file__).with_name("player_android.dart")
_ORDER_DART = Path(__file__).with_name("player_order.dart")
_LOGIN_DART = Path(__file__).with_name("site_login.dart")
_LYRICS_DART = Path(__file__).with_name("lyrics_view.dart")
_BACKDROP_DART = Path(__file__).with_name("backdrop_view.dart")
_ERRORS_DART = Path(__file__).with_name("client_errors.dart")
_KOTLIN = Path(__file__).with_name("android")
_FLET_ACTIVITY = "class MainActivity : FlutterFragmentActivity()"
_PIP_ATTRIBUTE = 'android:supportsPictureInPicture="true"'


def _replace_once(text: str, old: str, new: str, what: str) -> str:
    if text.count(old) != 1:
        raise SystemExit(f"The pinned {what} changed near {old!r}; review the player integration")
    return text.replace(old, new)


def wire_player_gestures(extension: Path) -> None:
    source_path = extension / "lib" / "src" / "video.dart"
    theme_path = source_path.parent / "utils" / "video.dart"
    pubspec = extension / "pubspec.yaml"
    gesture_path = source_path.with_name(_DART.name)
    if not source_path.is_file():
        raise SystemExit(f"Flet did not stage the video extension at {extension}")
    source = source_path.read_text(encoding="utf-8")
    if "late PlayerGestures _gestures;" in source:  # second APK build can reuse staged site-packages
        return

    def replace(text: str, old: str, new: str) -> str:
        if text.count(old) != 1:
            raise SystemExit(f"The pinned flet-video source changed near {old!r}; review the gesture integration")
        return text.replace(old, new)

    for old, new in (
        ("import 'utils/video.dart';", "import 'player_gestures.dart';\nimport 'utils/video.dart';"),
        ("  late Player _player;", "  late Player _player;\n  late PlayerGestures _gestures;"),
        ("    _player = Player(configuration: playerConfig);", """    _player = Player(configuration: playerConfig);
    final gestures = _gestures = PlayerGestures(_player);
    unawaited(gestures.initialize().then((_) {
      if (mounted && identical(_gestures, gestures)) setState(() {});
    }));"""),
        ("    _player.dispose();", "    unawaited(_gestures.dispose());\n    _player.dispose();"),
        ("      controls: parseVideoControls(controls),", """      controls: _gestures.ready
          ? parseVideoControls(controls)
          : (_) => const SizedBox.shrink(),"""),
        ("wrapVideoControlsTheme(video, controls, Theme.of(context));",
         "wrapVideoControlsTheme(video, controls, Theme.of(context), _gestures.bind);"),
        # The volume set with the player's own button, a gesture or a key: Python hands it on to the next player.
        ("  StreamSubscription<Duration>? _durationSub;",
         "  StreamSubscription<Duration>? _durationSub;\n  StreamSubscription<double>? _volumeSub;"),
        ("""    if (control.hasEventHandler("duration_change")) {""",
         """    if (control.hasEventHandler("volume_change")) {
      _volumeSub = _player.stream.volume.listen((volume) {
        control.triggerEvent("volume_change", volume);
      });
    }

    if (control.hasEventHandler("duration_change")) {"""),
        ("    _durationSub?.cancel();\n    _durationSub = null;",
         "    _durationSub?.cancel();\n    _durationSub = null;\n    _volumeSub?.cancel();\n    _volumeSub = null;"),
    ):
        source = replace(source, old, new)

    theme = theme_path.read_text(encoding="utf-8")
    theme = replace(theme, "Widget wrapVideoControlsTheme(Widget child, dynamic value, ThemeData theme) {", """
Widget wrapVideoControlsTheme(Widget child, dynamic value, ThemeData theme,
    MaterialVideoControlsThemeData Function(MaterialVideoControlsThemeData) bind) {
  MaterialVideoControlsThemeData mobile(dynamic value) =>
      bind(parseMaterialVideoControlsThemeData(value, theme));""".lstrip())
    start = theme.index("Widget wrapVideoControlsTheme(")
    end = theme.index("dynamic _materialVideoControlsThemeValue(", start)
    wrapper = theme[start:end]
    wrapper, count = re.subn(r"(normal|fullscreen): parseMaterialVideoControlsThemeData\(\s*(.*?), theme\)",
                             r"\1: mobile(\2)", wrapper)
    if count != 6:
        raise SystemExit("The pinned flet-video theme changed; review the gesture integration")
    theme = theme[:start] + wrapper + theme[end:]
    dependencies = replace(pubspec.read_text(encoding="utf-8"), "  media_kit_video: 2.0.1\n",
                           "  media_kit_video: 2.0.1\n  screen_brightness_platform_interface: ^2.1.2\n")

    shutil.copyfile(_DART, gesture_path)
    pubspec.write_text(dependencies, encoding="utf-8")
    theme_path.write_text(theme, encoding="utf-8")
    source_path.write_text(source, encoding="utf-8")


def wire_player_android(extension: Path) -> None:
    """Picture-in-picture, background playback and portrait fullscreen in flet-video (after the gestures)."""
    source_path = extension / "lib" / "src" / "video.dart"
    source = source_path.read_text(encoding="utf-8")
    if "PlayerSession? _android;" in source:
        return
    for old, new in (
        ("import 'player_gestures.dart';", "import 'player_android.dart';\nimport 'player_gestures.dart';"),
        ("  late PlayerGestures _gestures;", "  late PlayerGestures _gestures;\n  PlayerSession? _android;"),
        ("""    _controller =
        VideoController(_player, configuration: videoControllerConfiguration);""",
         """    _controller =
        VideoController(_player, configuration: videoControllerConfiguration);
    _android = PlayerAndroid.supported
        ? PlayerAndroid.instance.attach(_player, _controller)
        : null;"""),
        ("    unawaited(_gestures.dispose());", "    _android?.dispose();\n    _android = null;\n    unawaited(_gestures.dispose());"),
        # flet-video turns a phone's screen by the video's shape; the player's choice may force one.
        ("        () => (_player.state.width, _player.state.height),",
         "        () => playerShape(widget.control.getString('fullscreen_orientation', 'auto')!,\n"
         "            _player.state.width, _player.state.height),"),
        ("""      default:
        throw Exception("Unknown Video method: $name");""",
         """      case "enter_picture_in_picture":
        return await _android?.enterPictureInPicture() ?? false;
      case "floating_lyrics_allowed":
        return await _android?.overlayAllowed(args["ask"] == true) ?? false;
      case "reset_floating_lyrics":
        await _android?.resetOverlay();
        return null;
      default:
        throw Exception("Unknown Video method: $name");"""),
        ("Theme.of(context), _gestures.bind);",
         "Theme.of(context), _gestures.bind);\n    _android?.configure(widget.control, context);"),
    ):
        source = _replace_once(source, old, new, "flet-video source")
    shutil.copyfile(_ANDROID_DART, source_path.with_name(_ANDROID_DART.name))
    source_path.write_text(source, encoding="utf-8")


_ARRANGE = """  /// The playlist is being put in another order: the places it reports on the way mean nothing.
  bool _arranging = false;

  /// Puts the playlist's entries in another order while the one that plays goes on; where that one is then,
  /// or -1 when nothing plays.  The "playlist" property follows (see [_updatePlaylist]).
  Future<int> _arrangePlaylist(List<int> order) async {
    await _openFuture;
    final player = _player.platform;
    if (!_initialized ||
        player is! NativePlayer ||
        !isArrangement(order, _player.state.playlist.medias.length)) {
      return -1;
    }
    _arranging = true;
    try {
      await arrangePlaylist(order, _player.move);
      // media_kit hears from mpv where the entry that plays went, a little later.
      var place = -1;
      for (var tries = 0; tries < 100; tries++) {
        place = int.tryParse(await player.getProperty("playlist-playing-pos")) ?? -1;
        if (place < 0 || place == _player.state.playlist.index) break;
        await Future.delayed(const Duration(milliseconds: 10));
      }
      await Future.delayed(Duration.zero); // what the stream still has to tell of it
      return place;
    } finally {
      _arranging = false;
    }
  }

"""


def wire_player_order(extension: Path) -> None:
    """``arrange_playlist`` on flet-video's ``Video`` (after the other player wiring)."""
    source_path = extension / "lib" / "src" / "video.dart"
    source = source_path.read_text(encoding="utf-8")
    if 'case "arrange_playlist":' in source:
        return
    update = "  /// Applies an updated [playlist] by issuing a single `add` or `remove` when\n"
    for old, new in (
        ("import 'player_gestures.dart';", "import 'player_gestures.dart';\nimport 'player_order.dart';"),
        (update, _ARRANGE + update),
        ("""    if (previousPlaylist is List && playlist is List) {
      // add
""", """    if (previousPlaylist is List && playlist is List) {
      // The same entries in another order: "arrange_playlist" has put them so.
      if (const UnorderedIterableEquality(_playlistEquality)
          .equals(previousPlaylist, playlist)) {
        return;
      }

      // add
"""),
        # The places reported while the entries move mean nothing (utils/tracks.dart, below).
        ("    _playlistSub = listenToPlaylistIndex(_player, control);",
         "    _playlistSub = listenToPlaylistIndex(_player, control, () => _arranging);"),
        ("""      default:
        throw Exception("Unknown Video method: $name");""", """      case "arrange_playlist":
        return await _arrangePlaylist(
            [for (final place in args["order"]) parseInt(place, -1)!]);
      default:
        throw Exception("Unknown Video method: $name");"""),
    ):
        source = _replace_once(source, old, new, "flet-video source")
    tracks_path = source_path.parent / "utils" / "tracks.dart"
    tracks = tracks_path.read_text(encoding="utf-8")
    for old, new in (
        ("    Player player, Control control) {\n", "    Player player, Control control, bool Function() quiet) {\n"),
        # (The place is still noted while quiet, so that leaving it again is told.)
        ("      control.triggerEvent('playlist_index_change', {'index': index});\n",
         "      if (!quiet()) control.triggerEvent('playlist_index_change', {'index': index});\n"),
    ):
        tracks = _replace_once(tracks, old, new, "flet-video source")
    shutil.copyfile(_ORDER_DART, source_path.with_name(_ORDER_DART.name))
    tracks_path.write_text(tracks, encoding="utf-8")
    source_path.write_text(source, encoding="utf-8")


def install_android_playback(android: Path) -> None:
    """The player's MainActivity, bridge and service, picture-in-picture on the activity, and what shows a
    work's files (``WorkFiles.kt``)."""
    activities = sorted((android / "app" / "src" / "main" / "kotlin").rglob("MainActivity.kt"))
    if len(activities) != 1:
        raise SystemExit(f"Expected one MainActivity.kt in {android}, found {len(activities)}")
    activity = activities[0]
    current = activity.read_text(encoding="utf-8")
    package = re.search(r"^package\s+([\w.]+)", current, re.M)
    if package is None or (_FLET_ACTIVITY not in current and "PlaybackBridge(this)" not in current):
        raise SystemExit(f"Flet's MainActivity changed ({activity}); review the player integration")
    for kotlin in sorted(_KOTLIN.glob("*.kt")):
        text = kotlin.read_text(encoding="utf-8").replace("__PACKAGE__", package.group(1))
        activity.with_name(kotlin.name).write_text(text, encoding="utf-8")

    manifest_path = android / "app" / "src" / "main" / "AndroidManifest.xml"
    manifest = manifest_path.read_text(encoding="utf-8")
    if _PIP_ATTRIBUTE not in manifest:
        manifest = _replace_once(manifest, 'android:name=".MainActivity"',
                                 f'android:name=".MainActivity"\n            {_PIP_ATTRIBUTE}', "Flet Android manifest")
    if 'android:name=".SiteSignInActivity"' not in manifest:
        manifest = _replace_once(manifest, "</application>", """<activity
            android:name=".SiteSignInActivity"
            android:process=":site_login"
            android:exported="false"
            android:configChanges="orientation|screenSize|keyboardHidden"
            android:theme="@android:style/Theme.Material.NoActionBar"
            android:windowSoftInputMode="adjustResize" />
    </application>""", "Flet Android manifest")
    if 'android:name=".PdfService"' not in manifest:
        manifest = _replace_once(manifest, "</application>", """<service
            android:name=".PdfService"
            android:process=":pdf"
            android:isolatedProcess="true"
            android:exported="false" />
        <provider
            android:name=".OpenedFiles"
            android:authorities="${applicationId}.opened"
            android:exported="false"
            android:grantUriPermissions="true">
            <meta-data
                android:name="android.support.FILE_PROVIDER_PATHS"
                android:resource="@xml/opened_files" />
        </provider>
    </application>""", "Flet Android manifest")
    manifest_path.write_text(manifest, encoding="utf-8")
    paths = android / "app" / "src" / "main" / "res" / "xml" / "opened_files.xml"
    paths.parent.mkdir(parents=True, exist_ok=True)
    paths.write_text("""<?xml version="1.0" encoding="utf-8"?>
<paths>
    <cache-path name="opened" path="opened/" />
</paths>
""", encoding="utf-8")


def _register(flutter: Path, dart: Path, extension: str) -> None:
    """Add an extension of our own after Flet generated the app's list of them."""
    generated = flutter / "lib/flet_generated.dart"
    shutil.copyfile(dart, generated.with_name(dart.name))
    content = generated.read_text(encoding="utf-8")
    if f"{extension}()," in content:
        return
    anchor = "import 'package:flet/flet.dart';"
    content = _replace_once(content, anchor, f"{anchor}\nimport '{dart.name}';", "Flet extension imports")
    extensions = "List<FletExtension> extensions = ["
    content = _replace_once(content, extensions, f"{extensions}\n  {extension}(),", "Flet extension list")
    generated.write_text(content, encoding="utf-8")


def wire_android_login(flutter: Path) -> None:
    """The app's private login service (APK only)."""
    _register(flutter, _LOGIN_DART, "SiteLoginExtension")


def wire_own_controls(flutter: Path) -> None:
    """The subtitle panel and the picture behind the audio player (every client; ``app/ui/components``:
    ``lyrics_view.py``, ``backdrop_view.py``)."""
    _register(flutter, _LYRICS_DART, "LyricsExtension")
    _register(flutter, _BACKDROP_DART, "BackdropExtension")


def wire_client_errors(flutter: Path) -> None:
    """What Flutter cannot build is reported and named, in every client (``app/ui/services/failures.py``)."""
    main = flutter / "lib/main.dart"
    source = main.read_text(encoding="utf-8")
    if _ERRORS_DART.name in source:
        return
    shutil.copyfile(_ERRORS_DART, main.with_name(_ERRORS_DART.name))
    app = "return FletApp("
    if app not in source:
        raise SystemExit("The pinned Flet main.dart changed: there is no FletApp to give the error handler to")
    source = source.replace(app, f"{app}\n      errorsHandler: clientErrors,")
    source = _replace_once(source, "import 'flet_generated.dart';", f"import '{_ERRORS_DART.name}';\nimport 'flet_generated.dart';",
                           "Flet main imports")
    first = "  for (var ext in extensions) {"
    main.write_text(_replace_once(source, first, f"  watchClientErrors();\n{first}", "Flet main"), encoding="utf-8")


def clear_macos_lyrics_window(macos: Path) -> None:
    """The desktop lyrics' process (``lyrics_window.py`` sets the variable) draws on a clear window.

    Flet's own client clears every window; its packaging template leaves Flutter's black behind the page.
    """
    window = macos / "Runner" / "MainFlutterWindow.swift"
    source = window.read_text(encoding="utf-8")
    if "IWARATOOL_LYRICS_WINDOW" in source:
        return
    line = "    let flutterViewController = FlutterViewController()\n"
    window.write_text(_replace_once(source, line, line + """    if ProcessInfo.processInfo.environment["IWARATOOL_LYRICS_WINDOW"] != nil {
      flutterViewController.backgroundColor = .clear
    }
""", "Flet macOS window"), encoding="utf-8")


class IwaraBuild(Command):
    def register_flutter_extensions(self) -> None:
        super().register_flutter_extensions()
        if self.package_platform == "Emscripten":
            return  # the browser's own player: no brightness / volume gestures, no Android integration
        wire_player_gestures(self.flutter_packages_dir / "flet_video")
        wire_player_android(self.flutter_packages_dir / "flet_video")
        wire_player_order(self.flutter_packages_dir / "flet_video")

    def copy_android_resources(self) -> None:
        super().copy_android_resources()
        wire_own_controls(self.flutter_dir)
        wire_client_errors(self.flutter_dir)
        if self.package_platform == "Android":
            install_android_playback(self.flutter_dir / "android")
            wire_android_login(self.flutter_dir)
        elif self.package_platform == "Darwin":  # (here: the template's second pass is over)
            clear_macos_lyrics_window(self.flutter_dir / "macos")

    def copy_build_output(self) -> None:
        super().copy_build_output()
        if self.target_platform == "web":
            web_page.add_script(Path(self.out_dir))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    command = IwaraBuild(parser)
    command.handle(parser.parse_args())
