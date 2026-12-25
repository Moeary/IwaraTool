"""Run the widget tests of the Dart files the build adds (``scripts/tests/dart``) with the local Flutter.

    pixi run test-dart

They run in a project of their own in a temporary folder.  Flutter comes from PATH, FLUTTER_ROOT or
~/development/flutter; the packages come from pub.dev, or its cache.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ("lyrics_view.dart", "backdrop_view.dart", "player_order.dart", "client_errors.dart")
PUBSPEC = """name: iwaratool_dart_tests
environment:
  sdk: ^3.8.0
dependencies:
  flutter:
    sdk: flutter
  flet: {flet}
  material_ui: 1.7.0  # (the version Flet's build template pins)
dev_dependencies:
  flutter_test:
    sdk: flutter
"""


def flutter() -> str:
    root = Path(os.environ.get("FLUTTER_ROOT") or Path.home() / "development/flutter")
    name = "flutter.bat" if sys.platform == "win32" else "flutter"
    found = shutil.which("flutter") or str(root / "bin" / name)
    if not Path(found).is_file():
        raise SystemExit("Flutter was not found: put it on PATH or set FLUTTER_ROOT")
    return found


def main() -> int:
    pinned = re.search(r'"flet==([\d.]+)"', (ROOT / "scripts/tools/build.py").read_text(encoding="utf-8"))
    tool = flutter()
    with tempfile.TemporaryDirectory(prefix="iwaratool-dart-") as folder:
        project = Path(folder)
        (project / "lib").mkdir()
        (project / "pubspec.yaml").write_text(PUBSPEC.format(flet=pinned[1]), encoding="utf-8")
        for name in SOURCES:
            shutil.copy2(ROOT / "scripts/tools" / name, project / "lib" / name)
        shutil.copytree(ROOT / "scripts/tests/dart", project / "test")
        for command in (("pub", "get"), ("analyze", "lib", "test"), ("test", *sys.argv[1:])):
            done = subprocess.run([tool, *command], cwd=project)
            if done.returncode:
                return done.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
