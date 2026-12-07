"""Keep the data folder in the browser's IndexedDB (Emscripten's IDBFS).

The folder is an in-memory file system that IDBFS copies to IndexedDB and
back: ``mount`` loads what an earlier visit saved, ``sync`` saves changes.
The page saves every few seconds and when it goes to the background.
"""
from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger("iwaratool.browser")

ROOT = "/iwaratool"
SYNC_SECONDS = 5

_state = {"mounted": False, "busy": False}


async def _syncfs(populate: bool) -> None:
    import pyodide_js
    from pyodide.ffi import create_once_callable

    loop = asyncio.get_running_loop()
    done: asyncio.Future = loop.create_future()

    def finished(error=None) -> None:
        if not done.done():
            done.set_result(error)

    pyodide_js.FS.syncfs(populate, create_once_callable(finished))
    error = await done
    if error:
        raise OSError(str(error))


async def mount() -> bool:
    """Mount the IDBFS folder and load its saved contents; False when the browser offers no IndexedDB."""
    import js
    import pyodide_js
    from pyodide.ffi import to_js

    try:
        fs = pyodide_js.FS
        fs.mkdirTree(ROOT)
        fs.mount(fs.filesystems.IDBFS, to_js({}, dict_converter=js.Object.fromEntries), ROOT)
        await _syncfs(True)
    except Exception:
        logger.warning("Browser storage is unavailable; settings last for this visit only", exc_info=True)
        return False
    _state["mounted"] = True
    return True


async def sync() -> None:
    """Save changes to IndexedDB (skipped while a save runs)."""
    if not _state["mounted"] or _state["busy"]:
        return
    _state["busy"] = True
    try:
        await _syncfs(False)
    except Exception:
        logger.debug("Saving to browser storage failed", exc_info=True)
    finally:
        _state["busy"] = False


async def keep_saving() -> None:
    while True:
        await asyncio.sleep(SYNC_SECONDS)
        await sync()
