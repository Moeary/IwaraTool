"""Audio works in folders on this device, and which of a work's known files each file there is.

A folder named with an RJ code is a work ("[RJ01234567] Title", "RJ123456_Title"), and everything below it is
the work's, except a folder further down with another code: that one is a work of its own.  Names and sizes are
all that is read; nothing is opened, moved or changed.
"""
from __future__ import annotations

import os
import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

from ..cancellation import token_cancelled
from . import AUDIO_EXTENSIONS, extension, rj_code, work_id_from_code
from .files import COVER_NAME, WORK_INFO
from .models import same_name

_CODE = re.compile(r"[\[(（【［「]?\s*(?<![A-Za-z0-9])RJ(?:\d{8}|\d{6})(?!\d)\s*[\])）】］」]?", re.I)
_JUNK = frozenset(("thumbs.db", "desktop.ini", "icon\r"))
_UNFINISHED = ("_temp", ".resume.json", ".aria2", ".tmp", ".part", ".crdownload", ".download", ".!ut", ".!qb")
_TELLING_SIZE = 64 * 1024  # below it two files of one format may well have the same size
_FAR_APART = 3  # one file this many times the other's size is not the same track, whatever its name


@dataclass(frozen=True, slots=True)
class LocalFile:
    path: str
    folders: tuple[str, ...]  # between the work's folder and the file
    name: str
    size: int

    @property
    def place(self) -> tuple[str, ...]:
        return (*self.folders, self.name)

    @property
    def is_audio(self) -> bool:
        return extension(self.name) in AUDIO_EXTENSIONS


@dataclass(frozen=True, slots=True)
class LocalWork:
    folder: str
    work_id: int
    files: tuple[LocalFile, ...]

    @property
    def code(self) -> str:
        return rj_code(self.work_id)

    @property
    def title(self) -> str:
        """The folder's name without the code (the code when there is nothing else)."""
        rest = _CODE.sub(" ", os.path.basename(self.folder), count=1)
        return " ".join(rest.split()).strip(" _-–—.·") or self.code

    @property
    def tracks(self) -> int:
        return sum(file.is_audio for file in self.files)

    @property
    def size(self) -> int:
        return sum(file.size for file in self.files)


@dataclass(slots=True)
class Scan:
    works: list[LocalWork] = field(default_factory=list)
    folders: int = 0  # looked into
    unreadable: int = 0  # of them, could not be read
    stopped: bool = False


def _wanted(name: str, at_top: bool) -> bool:
    folded = same_name(name)
    if folded.startswith(".") or folded in _JUNK or folded.endswith(_UNFINISHED):
        return False
    return not at_top or folded not in (WORK_INFO, COVER_NAME)  # what this app writes beside a download


def scan(root: str, progress: Callable[[int, int], None] | None = None) -> Scan:
    """The works at or below ``root``, by folder.  ``progress`` hears how many folders were looked into and how
    many hold a work; the current ``CancelToken`` stops it.  Blocking."""
    result = Scan()
    root = os.path.abspath(root)
    works: dict[str, tuple[int, list[LocalFile]]] = {}
    waiting: list[tuple[str, str, int, tuple[str, ...]]] = [(root, "", 0, ())]
    while waiting:
        if token_cancelled():
            result.stopped = True
            break
        folder, work, work_id, inner = waiting.pop()
        code = work_id_from_code(os.path.basename(folder))
        if code and code != work_id:
            work, work_id, inner = folder, code, ()
            works[work] = (work_id, [])
        result.folders += 1
        below = []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if not entry.name.startswith(".") and not _is_junction(entry):
                                below.append((entry.path, work, work_id, (*inner, entry.name) if work else ()))
                        elif work and entry.is_file() and _wanted(entry.name, not inner):
                            size = entry.stat().st_size
                            if size:
                                works[work][1].append(LocalFile(entry.path, inner, entry.name, size))
                    except OSError:  # gone meanwhile, or a name the system cannot give
                        continue
        except OSError:
            result.unreadable += 1
        waiting.extend(sorted(below, key=lambda item: same_name(item[0]), reverse=True))
        if progress is not None:
            progress(result.folders, len(works))
    for work, (work_id, files) in works.items():
        if any(file.is_audio for file in files):
            files.sort(key=lambda file: tuple(map(same_name, file.place)))
            result.works.append(LocalWork(work, work_id, tuple(files)))
    return result


def _is_junction(entry: os.DirEntry) -> bool:
    """Windows' links between folders count as folders, and may lead round in a circle."""
    check = getattr(entry, "is_junction", None)
    return bool(check and check())


# ── which file is which ──────────────────────────────────────────────────────

@dataclass(frozen=True, slots=True)
class Known:
    """A file of a work as the site lists it, or as the library recorded it."""

    key: str
    places: tuple[tuple[str, ...], ...]  # its folders and name; a second one when this app names it differently
    size: int = 0  # 0: not known


@dataclass(frozen=True, slots=True)
class Match:
    key: str
    exact: bool  # at the same place under the same name


def plain(name: str) -> str:
    """A file's name without what programs change in it: case, width, spaces and punctuation
    ("01_Intro？.mp3" and "01. intro.MP3")."""
    stem, dot, ext = unicodedata.normalize("NFKC", name).casefold().rpartition(".")
    letters = "".join(ch for ch in stem if ch.isalnum())
    return f"{letters}.{ext}" if dot and letters else same_name(name)


def match(found: Sequence[LocalFile], known: Sequence[Known]) -> dict[str, Match]:
    """The known file each found one is, by the found one's path: at the same place in the work, else of the
    same size and format, else of the same name, in the folder most like its own.  A file two known ones fit
    equally well is left out."""
    return _Matching(found, known).pairs


class _Matching:
    def __init__(self, found: Sequence[LocalFile], known: Sequence[Known]):
        self.pairs: dict[str, Match] = {}
        self._files = {file.path: file for file in found}
        self._known = {item.key: item for item in known}
        self._together: set[tuple] = set()  # (a found folder, a known one) sharing a file already
        self._one_to_one(lambda file: _folded(file.place), lambda item: map(_folded, item.places), exact=True)
        self._one_to_one(lambda file: _sized(file.name, file.size),
                         lambda item: (_sized(item.places[0][-1], item.size),))
        self._by_name()

    def _take(self, file: LocalFile, item: Known, exact: bool = False) -> None:
        self.pairs[file.path] = Match(item.key, exact)
        del self._files[file.path], self._known[item.key]
        self._together.update((_folded(file.folders), _folded(place[:-1])) for place in item.places)

    def _one_to_one(self, mark_of: Callable, marks_of: Callable[[Known], Iterable], exact: bool = False) -> None:
        """Pair what alone carries a mark on both sides."""
        files, items = defaultdict(list), defaultdict(list)
        for file in self._files.values():
            files[mark_of(file)].append(file)
        for item in self._known.values():
            for mark in set(marks_of(item)):
                items[mark].append(item)
        for mark, group in files.items():
            others = items.get(mark, ())
            if mark and len(group) == 1 and len(others) == 1 and others[0].key in self._known:
                self._take(group[0], others[0], exact)

    def _by_name(self) -> None:
        groups: dict[str, tuple[list[LocalFile], list[Known]]] = defaultdict(lambda: ([], []))
        for file in self._files.values():
            groups[plain(file.name)][0].append(file)
        for item in self._known.values():
            for name in {plain(place[-1]) for place in item.places}:
                groups[name][1].append(item)
        for files, items in groups.values():
            while files and items:
                items = [item for item in items if item.key in self._known]
                like = {(file.path, item.key): self._likeness(file, item) for file in files for item in items}
                best = [(file, item) for file in files for item in items if like[file.path, item.key] and
                        all(like[file.path, item.key] > like[file.path, other.key] for other in items if other is not item)
                        and all(like[file.path, item.key] > like[other.path, item.key] for other in files if other is not file)]
                if not best:
                    break
                for file, item in best:
                    self._take(file, item)
                    files.remove(file)

    def _likeness(self, file: LocalFile, item: Known) -> tuple:
        """How well the folders agree, to compare; empty for what cannot be the same file."""
        if item.size and max(file.size, item.size) > _FAR_APART * min(file.size, item.size):
            return ()
        mine = [plain(part) for part in file.folders]
        scores = []
        for place in item.places:
            theirs = [plain(part) for part in place[:-1]]
            end = 0
            while end < min(len(mine), len(theirs)) and mine[-1 - end] == theirs[-1 - end]:
                end += 1
            scores.append(((_folded(file.folders), _folded(place[:-1])) in self._together, end,
                           len(set(mine) & set(theirs)), -abs(len(mine) - len(theirs)), file.size == item.size))
        return max(scores)


def _folded(place: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(map(same_name, place))


def _sized(name: str, size: int) -> tuple:
    return (extension(name), size) if size >= _TELLING_SIZE else ()
