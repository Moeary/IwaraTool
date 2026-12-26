"""The app's own window for a site's sign-in page (Hanime1, DLsite). A cancelled one returns no session."""
from __future__ import annotations

import asyncio
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from ...i18n import current_language
from ..runner import is_packaged

_HELPER = "SiteSignIn"


def supported(shell) -> bool:
    if not shell.caps.native or shell.page.web:
        return False
    if shell.caps.platform == "android":
        return os.environ.get("FLET_PLATFORM", "").lower() == "android"
    return shell.caps.platform == "macos" and sys.platform == "darwin"


def _mac_executable() -> Path:
    # sys.executable in the embedded Python can refer to a framework, not the app.
    import ctypes

    library = ctypes.CDLL(None)
    size = ctypes.c_uint32(0)
    library._NSGetExecutablePath(None, ctypes.byref(size))
    buffer = ctypes.create_string_buffer(size.value)
    if library._NSGetExecutablePath(buffer, ctypes.byref(size)):
        raise OSError("Cannot locate macOS bundle")
    return Path(os.fsdecode(buffer.value)).resolve()


def _helper() -> Path:
    if is_packaged():
        return _mac_executable().parents[1] / "Helpers" / _HELPER
    root = Path(__file__).resolve().parents[3]
    source = root / "scripts/tools/macos" / f"{_HELPER}.swift"
    fingerprint = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    target = root / "build/dev-client" / ("login-" + fingerprint) / _HELPER
    if not target.is_file():
        target.parent.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            output = Path(tmp) / _HELPER
            subprocess.run(["/usr/bin/xcrun", "swiftc", str(source), "-o", str(output)], timeout=90,
                           capture_output=True, check=True)
            output.replace(target)
    return target


async def open_window(site: str) -> str:
    """The site's session cookies as ``name=value; …`` (``site``: "hanime1", "hanimeone" or "dlsite")."""
    if os.environ.get("FLET_PLATFORM", "").lower() == "android":
        from .android_login import SiteLogin

        return await SiteLogin().open(site)
    executable = await asyncio.to_thread(_helper)
    process = await asyncio.create_subprocess_exec(
        str(executable), current_language(), site, stdin=subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        value, _ = await process.communicate()
        if process.returncode:
            raise OSError("Sign-in window unavailable")
        return value.decode("ascii")
    finally:
        if process.returncode is None:
            process.terminate()
            await process.wait()
