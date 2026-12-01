"""Flet's pinned build command with the native video gesture callbacks wired in."""

from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path

from flet_cli.commands.build import Command

_DART = Path(__file__).with_name("player_gestures.dart")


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


class IwaraBuild(Command):
    def register_flutter_extensions(self) -> None:
        super().register_flutter_extensions()
        wire_player_gestures(self.flutter_packages_dir / "flet_video")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    command = IwaraBuild(parser)
    command.handle(parser.parse_args())
