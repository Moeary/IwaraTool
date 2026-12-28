"""What a start leaves in the log, from its first moment on.

A window that never comes up cannot say why.  ``main.py`` therefore opens the log before it loads the settings,
Flet or the interface (``open_log``), runs what may fail under ``recorded`` and notes how far it got (``step``).
``watch`` covers the start that neither fails nor ends: after a minute it writes what every thread is doing.

Only the log, the paths and the version are imported here, so that anything else that cannot be loaded is recorded.
"""
from __future__ import annotations

import os
import platform
import sys
import threading
import time
import traceback
from collections.abc import Iterator
from contextlib import contextmanager

from .logging_setup import get_logger, mark_logged, setup_logging
from .paths import app_data_dir
from .version import __version__

WINDOW_WITHIN = 60.0  # seconds; the slowest phones take about ten

logger = get_logger(__name__)
_began = time.monotonic()
_last = "the log was opened"
_watcher: threading.Timer | None = None


def _system() -> str:
    if sys.platform != "win32":
        return platform.platform()
    # platform asks WMI there, which can take seconds or never answer: not before the window.
    version = sys.getwindowsversion()
    return f"Windows {version.major}.{version.minor}.{version.build} {os.environ.get('PROCESSOR_ARCHITECTURE', '')}".rstrip()


def open_log() -> None:
    """Open the log and write what is starting, on what, with which data folder."""
    setup_logging()
    kind = os.environ.get("FLET_PLATFORM", "").strip()
    logger.info("IwaraTool %s on %s, Python %s, %s; data folder: %s", __version__, _system(), platform.python_version(),
                f"packaged for {kind}" if kind else "from source", app_data_dir())


def step(name: str) -> None:
    """Note that the start got as far as ``name``."""
    global _last
    _last = name
    logger.info("Start: %s after %.1f s", name, time.monotonic() - _began)


@contextmanager
def recorded(what: str) -> Iterator[None]:
    """Write an error that ends ``what`` to the log and let it go on.

    A packaged app runs ``main.py`` inside Flet's own handler: it prints the error where nobody looks, and
    ``sys.excepthook`` never hears of it.
    """
    try:
        yield
    except Exception as exc:
        logger.critical("%s failed (last step: %s)", what, _last, exc_info=True)
        mark_logged(exc)
        _stop_watching()
        raise


def watch(seconds: float = WINDOW_WITHIN) -> None:
    """Unless ``window_up`` follows within ``seconds``, write what every thread is doing."""
    global _watcher
    _watcher = threading.Timer(seconds, _still_waiting, args=(seconds,))
    _watcher.name, _watcher.daemon = "start-watch", True
    _watcher.start()


def window_up() -> None:
    """The first window is drawn: from here on the interface itself can tell what goes wrong."""
    _stop_watching()
    step("the window is up")


def _stop_watching() -> None:
    global _watcher
    if _watcher is not None:
        _watcher.cancel()
        _watcher = None


def _still_waiting(seconds: float) -> None:
    names = {thread.ident: thread.name for thread in threading.enumerate()}
    frames = sys._current_frames()
    frames.pop(threading.get_ident(), None)
    first = threading.main_thread().ident  # what it does matters most
    stacks = [f"{names.get(ident, '?')}:\n{''.join(traceback.format_stack(frames[ident]))}"
              for ident in sorted(frames, key=lambda ident: ident != first)]
    logger.warning("No window after %.0f s (last step: %s). What each thread is doing:\n%s", seconds, _last, "\n".join(stacks))
