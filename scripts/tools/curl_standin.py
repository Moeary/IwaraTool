"""A stand-in for curl_cffi where it has no build: 32-bit ARM Android.

``flet build apk`` installs the app's dependencies once for each ABI, and fails when one of them has no wheel.  This
writes a wheel of curl_cffi's name and version, tagged for that ABI alone, whose import fails: pip takes it there and
the real one elsewhere, and the app (``app/core/web_session.py``) goes on with requests.  The APK's Python files come
from the first ABI only (arm64), so a 32-bit device may as well get the real ones without their native library, which
fail to import too.
"""
from __future__ import annotations

import zipfile
from collections.abc import Mapping
from pathlib import Path

VERSION = "0.16.3"  # the curl_cffi the app asks for: the newest with Android wheels for its Python
TAG = "py3-none-android_24_armeabi_v7a"


def write(folder: Path) -> Path:
    """The stand-in wheel, in ``folder``."""
    name = f"curl_cffi-{VERSION}"
    info = f"{name}.dist-info"
    files = {
        "curl_cffi/__init__.py": 'raise ImportError("curl_cffi has no build for this device")\n',
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: curl_cffi\nVersion: {VERSION}\n",
        f"{info}/WHEEL": f"Wheel-Version: 1.0\nGenerator: IwaraTool\nRoot-Is-Purelib: true\nTag: {TAG}\n",
    }
    folder.mkdir(parents=True, exist_ok=True)
    wheel = folder / f"{name}-{TAG}.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        for path, text in files.items():
            archive.writestr(path, text)
        archive.writestr(f"{info}/RECORD", "".join(f"{path},,\n" for path in [*files, f"{info}/RECORD"]))
    return wheel


def environment(folder: Path, base: Mapping[str, str]) -> dict[str, str]:
    """``base`` with pip told where the stand-in is (``PIP_FIND_LINKS`` takes addresses, separated by spaces)."""
    write(folder)
    links = " ".join(filter(None, (base.get("PIP_FIND_LINKS"), folder.resolve().as_uri())))
    return dict(base, PIP_FIND_LINKS=links)
