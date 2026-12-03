"""Bring the data of IwaraTool v1.2 or earlier (the PySide6 "Classic" build) over.

Since v1.3.0 the app uses the same data folder as those versions, so this is
only needed when it runs from another place (on Windows / Linux, a program
folder other than the old one).  Importing makes a backup of the old folder (``core.backup``: settings, history, queue, rules, subscriptions;
never credentials or caches) and stages it as a restore, applied at the next
start exactly like restoring a backup file (the current files are kept under
``backup_before_restore``).

Where the Classic data lives:

- macOS: ``~/Library/Application Support/IwaraTool`` (found automatically);
- Windows / Linux: a ``data`` folder next to the old program.  A copy
  unpacked beside this one (``Downloads/IwaraTool-v1.2.3/data`` next to
  ``Downloads/IwaraTool-v1.3.1``) is found automatically; anywhere else the
  user picks the program folder or the ``data`` folder itself.

This module must stay importable before ``app.config`` (no Qt, no config).
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing
import sys
import tempfile
from pathlib import Path

from . import backup

MARKER = "config.ini"
# Bounds on the look beside the program folder: a parent such as Downloads
# can hold many folders, and only names with "iwara" are opened a level deeper.
MAX_SIBLINGS = 300
NESTED_HINT = "iwara"


def _has_data(folder: Path) -> bool:
    return (folder / MARKER).is_file()


# A setting every IwaraTool version since v0.5 writes; another program's data/config.ini lacks it.
SIGNATURE_KEY = "preferred_quality"


def _is_iwaratool_data(folder: Path) -> bool:
    """``folder`` holds IwaraTool's data, not just some program's ``data/config.ini``."""
    if not _has_data(folder):
        return False
    try:
        with open(folder / MARKER, encoding="utf-8", errors="replace") as handle:
            if any(line.split("=", 1)[0].strip() == SIGNATURE_KEY for line in handle):
                return True
    except OSError:
        pass
    db = folder / "history.db"
    if not db.is_file():
        return False
    try:
        with closing(sqlite3.connect(f"{db.absolute().as_uri()}?mode=ro", uri=True)) as conn:
            return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'downloaded'").fetchone() is not None
    except sqlite3.Error:
        return False


def classic_data_dir(
    *, platform: str | None = None, home: Path | None = None, own: str = "", program_dir: Path | None = None,
) -> str:
    """The Classic data folder when it can be found without asking, else "".

    ``own``: the app's data folder (on macOS since v1.3.0 that is the Classic
    folder itself, so there is nothing to import from it).  ``program_dir``:
    the folder this program runs from (Windows / Linux).
    """
    platform = platform or sys.platform
    if platform == "darwin":
        folder = (home or Path.home()) / "Library" / "Application Support" / "IwaraTool"
        if own and _same(folder, own):
            return ""
        return str(folder) if _has_data(folder) else ""
    if program_dir is None:
        # The packaged program keeps its data in "<program folder>/data" (ui/runner.py finds that
        # folder from the executable; sys.argv[0] points into the bundled Python app instead).
        if own and Path(own).name == "data":
            program_dir = Path(own).parent
        else:
            from ..paths import app_root_dir

            program_dir = app_root_dir()
    return _beside(Path(program_dir), own)


def _same(a, b) -> bool:
    return os.path.realpath(a) == os.path.realpath(b)


def _beside(program_dir: Path, own: str) -> str:
    """The newest other copy's ``data`` folder in the program folder's parent (or one level into an "iwara" folder)."""
    parent = program_dir.parent
    try:
        siblings = sorted(entry for entry in parent.iterdir() if entry.is_dir())[:MAX_SIBLINGS]
    except OSError:
        return ""
    found: list[tuple[float, str]] = []
    for sibling in siblings:
        candidates = [sibling / "data"]
        if NESTED_HINT in sibling.name.casefold():
            try:
                candidates += sorted(child / "data" for child in sibling.iterdir() if child.is_dir())
            except OSError:
                pass
        for data in candidates:
            if _same(data.parent, program_dir) or (own and _same(data, own)) or not _is_iwaratool_data(data):
                continue
            found.append((_last_used(data), str(data)))
    return max(found)[1] if found else ""


def _last_used(data: Path) -> float:
    times = []
    for name in ("history.db", MARKER):
        try:
            times.append((data / name).stat().st_mtime)
        except OSError:
            pass
    return max(times, default=0.0)


def looks_unused(data_dir: str) -> bool:
    """No download history and no subscriptions yet: a fresh copy (its settings file always exists)."""
    db = Path(data_dir) / "history.db"
    if not db.is_file():
        return True
    try:
        with closing(sqlite3.connect(f"{db.absolute().as_uri()}?mode=ro", uri=True)) as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            for table in ("downloaded", "sources"):
                if table in tables and conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    return False
    except sqlite3.Error:
        return False  # unreadable: do not suggest replacing it
    return True


def find_data_dir(chosen: str) -> str:
    """The data folder for a picked folder: itself, or its ``data`` subfolder; "" when neither."""
    if not chosen:
        return ""
    folder = Path(chosen)
    for candidate in (folder, folder / "data"):
        if _has_data(candidate):
            return str(candidate)
    return ""


def stage_import(source_dir: str, data_dir: str) -> list[str]:
    """Stage the Classic data as a restore of ``data_dir``; the staged file names."""
    if not source_dir or not _has_data(Path(source_dir)):
        raise ValueError(f"{source_dir!r} is not an IwaraTool data folder")
    if _same(source_dir, data_dir):
        raise ValueError("the Classic data folder is this build's own data folder")
    with tempfile.TemporaryDirectory(prefix="iwaratool-classic-") as tmp:
        archive = os.path.join(tmp, "classic.zip")
        backup.create_backup(source_dir, archive)
        return backup.stage_restore(archive, data_dir)
