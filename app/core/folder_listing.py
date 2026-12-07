"""Answer "is this a file, and its size and time" from one listing per folder.

The library checks every downloaded video and the NFO beside it on each read.
With thousands of videos on a hard disk, one ``os.path.isfile`` per file is
thousands of random seeks; listing each folder once (``os.scandir``) reads the
same answers in a few sequential passes.  On Windows the listing carries each
file's size and time too, so the NFO checks cost nothing more.

One ``FolderListing`` serves one read: it does not notice later changes.
"""
from __future__ import annotations

import os
import sys
import unicodedata

# Windows' ``normcase`` folds case already.  Elsewhere a file system may fold case or Unicode
# normalization (APFS, an SMB mount with nocase): a name the listing misses, but which matches a
# listed one once folded, is asked of the file itself.
_FOLDING = sys.platform != "win32"


def _folded(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


class FolderListing:
    def __init__(self) -> None:
        self._folders: dict[str, dict[str, os.DirEntry] | None] = {}
        self._folded: dict[str, set[str]] = {}

    def _entries(self, folder: str) -> dict[str, os.DirEntry] | None:
        key = os.path.normcase(os.path.abspath(folder or os.curdir))
        if key in self._folders:
            return self._folders[key]
        entries: dict[str, os.DirEntry] | None = {}
        try:
            with os.scandir(folder or os.curdir) as scan:
                for entry in scan:
                    entries[os.path.normcase(entry.name)] = entry
        except OSError:
            entries = None  # unreadable or missing: each check asks the file itself
        self._folders[key] = entries
        if _FOLDING and entries is not None:
            self._folded[key] = {_folded(name) for name in entries}
        return entries

    def _entry(self, path: str) -> tuple[bool, os.DirEntry | None]:
        """``(listed, entry)``: whether the listing answers for the file, and its entry in it."""
        folder, name = os.path.split(path)
        entries = self._entries(folder)
        if entries is None:
            return False, None
        entry = entries.get(os.path.normcase(name))
        if entry is None and _FOLDING:
            key = os.path.normcase(os.path.abspath(folder or os.curdir))
            if _folded(name) in self._folded.get(key, ()):
                return False, None  # the same name spelled differently: ask the file
        return True, entry

    def isfile(self, path: str) -> bool:
        if not path:
            return False
        listed, entry = self._entry(path)
        if not listed:
            return os.path.isfile(path)
        try:
            return entry is not None and entry.is_file()
        except OSError:
            return False

    def stat(self, path: str) -> os.stat_result | None:
        """The file's stat, ``None`` when it is not a file."""
        if not path:
            return None
        listed, entry = self._entry(path)
        try:
            if not listed:
                return os.stat(path) if os.path.isfile(path) else None
            return entry.stat() if entry is not None and entry.is_file() else None
        except OSError:
            return None
