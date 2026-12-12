"""Use this project's identity when ft.run starts a separate desktop client.

Production bundles already contain their icons. Never edit a shared Flet install.
"""
from __future__ import annotations

import hashlib
import logging
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_ID = "io.github.moeary.iwaratool.dev"
_NAME = "IwaraTool Dev"
_ROOT = Path(__file__).resolve().parents[2]


def _mac_icon(icon: Path, output: Path, work: Path) -> None:
    icons = work / "IwaraTool.iconset"
    icons.mkdir()
    # Let Apple's icon compiler provide retina and non-retina representations.
    sizes = {}
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            pixels = size * scale
            target = icons / f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
            if pixels in sizes:
                shutil.copyfile(sizes[pixels], target)
            else:
                subprocess.run(["/usr/bin/sips", "-Z", str(pixels), str(icon), "--out", str(target)],
                               check=True, capture_output=True)
                sizes[pixels] = target
    subprocess.run(["/usr/bin/iconutil", "-c", "icns", str(icons), "-o", str(output)], check=True,
                   capture_output=True)


def _mac_client(source: Path, icon: Path, cache: Path) -> Path:
    """Build once per client/icon revision. Only complete bundles are visible to Flet."""
    info = (source / "Contents/Info.plist").read_bytes()
    metadata = plistlib.loads(info)
    executable = Path("Contents/MacOS") / metadata["CFBundleExecutable"]
    stamp = (source / executable).stat().st_mtime_ns
    fingerprint = hashlib.sha256(str((source, stamp)).encode() + info + icon.read_bytes()
                                 + Path(__file__).read_bytes()).hexdigest()[:16]
    target = cache / fingerprint
    bundle = target / f"{_NAME}.app"
    if (bundle / executable).is_file():
        return target
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        work = Path(tmp)
        ready = work / "ready"
        app = ready / bundle.name
        ready.mkdir()
        # APFS clones the frameworks without duplicating them on disk.
        if subprocess.run(["/bin/cp", "-cR", str(source), str(app)], capture_output=True).returncode:
            shutil.copytree(source, app, symlinks=True, dirs_exist_ok=True)
        metadata.pop("CFBundleIconName", None)
        metadata.update(CFBundleName=_NAME, CFBundleDisplayName=_NAME, CFBundleIdentifier=_ID,
                        CFBundleIconFile="IwaraTool.icns")
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps(metadata))
        _mac_icon(icon, app / "Contents/Resources/IwaraTool.icns", work)
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(app)],
                       check=True, capture_output=True)
        try:
            ready.rename(target)
        except OSError:
            if not (bundle / executable).is_file():  # another instance can build it first
                raise
    return target


def prepare() -> None:
    if os.environ.get("FLET_PLATFORM") or os.environ.get("FLET_VIEW_PATH"):
        return
    if sys.platform == "darwin":
        try:
            from flet_desktop import ensure_client_cached, find_macos_app_bundle

            source = find_macos_app_bundle(ensure_client_cached())
            if source:
                client = _mac_client(source, _ROOT / "app/icon.png", _ROOT / "build/dev-client")
                os.environ["FLET_VIEW_PATH"] = str(client)
        except (ImportError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            logging.getLogger(__name__).warning("Could not prepare development icon (%s), using Flet", type(exc).__name__)
    elif sys.platform == "win32":
        os.environ.setdefault("FLET_APP_USER_MODEL_ID", _ID)
        os.environ.setdefault("FLET_APP_RELAUNCH_DISPLAY_NAME", _NAME)
        os.environ.setdefault("FLET_APP_RELAUNCH_ICON", str(_ROOT / "app/icon.ico"))
        os.environ.setdefault("FLET_APP_RELAUNCH_COMMAND", subprocess.list2cmdline([sys.executable, str(_ROOT / "main.py")]))
    elif sys.platform.startswith("linux"):
        os.environ.setdefault("FLET_APP_ID", _ID)
