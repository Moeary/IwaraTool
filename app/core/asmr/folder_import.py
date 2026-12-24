"""Bring the audio works lying in folders on this device into the library.

The files stay where they are, under the names they have, and nothing is written beside them: a record of the
library points at each (storage ``linked`` outside the download folder).  A work's details come from the site
when it has the work, else from what the library knows of it or the folder's name, and are kept in the records
themselves, where a download has its ``work.json``.  A file the site lists gets the key a download of it would
have, so the work's page knows it is here; any other gets a number of its own, far above the site's.

Blocking; the current ``CancelToken`` stops a request that waits.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...config import app_config
from ...logging_setup import get_logger
from .. import asmr
from ..download.locations import STORAGE_LINKED, STORAGE_LOCAL, record_is_remote
from ..folder_listing import FolderListing
from ..image_size import EXTENSIONS as PICTURES
from ..image_size import image_kind
from ..nfo import parse_tags
from . import AsmrError
from . import files as asmr_files
from .local_works import Known, LocalFile, LocalWork, match, plain
from .models import AUDIO, IMAGE, OTHER, TEXT, Node, Person, Tag, Work, files, same_name

logger = get_logger(__name__)

NEW = "new"
MOVED = "moved"  # in the library, but its files are gone from where they were
MORE = "more"  # files beside the recorded ones the library does not have
PLAIN = "plain"  # recorded without the site's details
KNOWN = "known"  # nothing to do
ELSEWHERE = "elsewhere"  # the library has another copy

_MADE_UP = 900_000_000_000  # file numbers from here on are this module's: the site's are far lower
_LOCAL = "local"  # in a record's ``asmr`` fields: they come from the folder, not from the site …
_ASKED = "asked"  # … which was asked, and does not have the work
_COVER_LIMIT = 24 * 1024 * 1024
_COVER_NAME = re.compile(r"cover|jacket|package|(?<![a-z])main(?![a-z])|ジャケ|カバー|表紙|封面", re.I)
_TEXTS = ("txt", "pdf", "md", "rtf", "doc", "docx", "htm", "html", "epub")


@dataclass(frozen=True, slots=True)
class Candidate:
    """A work found in a folder, against what the library has of it."""

    work: LocalWork
    state: str
    title: str
    fresh: int = 0  # files the library does not know at their place


@dataclass(slots=True)
class Outcome:
    added: int = 0
    relinked: int = 0  # records that point at the files again
    completed: int = 0  # records that got the site's details
    skipped: int = 0  # another copy of the file is in the library
    from_site: bool = False
    unlisted: bool = False  # the site was asked and does not have the work


@dataclass(slots=True)
class _Standing:
    """The library's records of a work, seen from one of its folders."""

    here: dict[str, str] = field(default_factory=dict)  # a file's path → its record's key
    gone: list[dict[str, Any]] = field(default_factory=list)
    elsewhere: list[dict[str, Any]] = field(default_factory=list)


def _place_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _standing(work: LocalWork, rows: Sequence[dict[str, Any]], isfile: Callable[[str], bool]) -> _Standing:
    mine = {_place_key(file.path): file.path for file in work.files}
    found = _Standing()
    for row in rows:
        path = str(row.get("file_path") or "")
        if path and _place_key(path) in mine:
            found.here[mine[_place_key(path)]] = str(row["video_id"])
        elif record_is_remote(row) or path and isfile(path):
            found.elsewhere.append(row)
        else:
            found.gone.append(row)
    return found


def _info(row: dict[str, Any] | None) -> dict[str, Any]:
    return asmr_files.stored_info(str((row or {}).get("raw_json") or ""))


def review(history, works: Sequence[LocalWork]) -> list[Candidate]:
    """What the library has of each work found."""
    parts = history.get_part_records([asmr.work_key(work.work_id) for work in works])
    listing = FolderListing()
    standing = {work.folder: _standing(work, parts.get(asmr.work_key(work.work_id), ()), listing.isfile)
                for work in works}
    samples = {}  # one record of each work the library has: it tells the title
    for work in works:
        rows = parts.get(asmr.work_key(work.work_id), ())
        if rows:
            samples[work.folder] = next(iter(standing[work.folder].here.values()), str(rows[0]["video_id"]))
    records = history.get_records(list(samples.values()), include_raw=True)
    found = []
    for work in works:
        at = standing[work.folder]
        info = _info(records.get(samples.get(work.folder, "")))
        copies = {plain(os.path.basename(str(row.get("file_path") or row.get("remote_path") or "")))
                  for row in at.elsewhere}
        fresh = sum(file.path not in at.here and plain(file.name) not in copies for file in work.files)
        if work.folder not in samples:
            state = NEW
        elif at.here:
            state = MORE if fresh else PLAIN if info.get(_LOCAL) is True else KNOWN
        else:
            state = ELSEWHERE if at.elsewhere else MOVED
        title = str(info.get("work_title") or "") or _told(work).title
        found.append(Candidate(work, state, title, fresh))
    return found


# ── one work ─────────────────────────────────────────────────────────────────

def bring_in(history, found: LocalWork, *, ask_site: bool) -> Outcome:
    """Record the files of one work.  With ``ask_site`` the site is asked for its details and files first: an
    ``AsmrError`` when it cannot be reached (and nothing is recorded); a work it does not have is recorded
    as its folder tells."""
    outcome = Outcome()
    work_key = asmr.work_key(found.work_id)
    rows = history.get_part_records([work_key]).get(work_key, [])
    at = _standing(found, rows, os.path.isfile)
    listed = _listed(found.work_id) if ask_site else None
    outcome.from_site = by_site = listed is not None
    outcome.unlisted = ask_site and not by_site
    told = None if by_site else _ASKED if ask_site else True
    old_rows = history.get_records([str(row["video_id"]) for row in rows], include_raw=True)
    work, nodes = listed or (_told(found, old_rows.values()), {})
    ours = match(found.files, _known(work, nodes)) if nodes else {}
    moved = match([file for file in found.files if file.path not in at.here],
                  [Known(str(row["video_id"]), (_recorded_place(str(row.get("file_path") or ""), found.work_id),))
                   for row in at.gone if row.get("file_path")])
    gone = {str(row["video_id"]) for row in at.gone}
    settled = {path for path, key in at.here.items()
               if not ask_site or _info(old_rows.get(key)).get(_LOCAL) is not True}
    taken = {str(row["video_id"]) for row in at.elsewhere} | {at.here[path] for path in settled}
    storage, cover = _storage(found.folder), None
    added: list[dict[str, Any]] = []
    changed: list[tuple[str, dict[str, Any]]] = []
    for file in found.files:
        if file.path in settled:
            continue
        hit = ours.get(file.path)
        was = at.here.get(file.path) or (moved[file.path].key if file.path in moved else "")
        key = hit.key if hit else was or _made_up(found.work_id, file)
        if not was and key in gone:
            was = key
        if key in taken:  # another file goes by it
            if not was or was in taken:
                outcome.skipped += 1
                continue
            key = was
        taken.update((key, was))
        old = old_rows.get(was)
        if cover is None:  # one for the work
            cover = _cover(found, work, by_site)
        picture = str((old or {}).get("thumbnail_path") or "")
        picture = picture if picture and os.path.isfile(picture) and not by_site else cover
        if old is not None and not by_site:
            row = _moved_row(old, file, told)
        else:
            node = nodes.get(key)
            title = node.title if node is not None and hit is not None and hit.exact else file.name
            row = _row(work, key, title, file, node, told)
            if old is not None:
                row.update(downloaded_at=old["downloaded_at"], watched_at=old["watched_at"])
        row.update(thumbnail_path=picture, storage=storage)
        if old is None:
            added.append(row)
            continue
        changed.append((was, row))
        if file.path not in at.here:
            outcome.relinked += 1
        elif by_site:
            outcome.completed += 1
    outcome.added = history.import_records(added) if added else 0
    if changed:
        history.replace_records(changed)
        _keep_positions({old: str(row["video_id"]) for old, row in changed})
    return outcome


def _keep_positions(keys: dict[str, str]) -> None:
    from ..playback import positions

    positions.rename(keys)


def _listed(work_id: int) -> tuple[Work, dict[str, Node]] | None:
    """The work as the site has it, with its files by their keys; None when it does not have it."""
    from . import client

    try:
        work, nodes = client.work(work_id), client.tracks(work_id)
    except AsmrError as exc:
        if exc.status == 404:
            return None
        raise
    return work, {node.key(work_id): node for node in files(nodes) if node.key(work_id)}


def _known(work: Work, nodes: dict[str, Node]) -> list[Known]:
    """The site's files at their places there, and where this app would save them (its names are made safe)."""
    above = len(asmr_files.work_folder(work))
    known = []
    for key, node in nodes.items():
        there = (*node.path, node.title)
        saved = tuple(asmr_files.relative_path(work, node).split(os.sep))[above:]
        known.append(Known(key, (there, saved) if saved != there else (there,), max(0, node.size)))
    return known


def _recorded_place(path: str, work_id: int) -> tuple[str, ...]:
    """Where a recorded file lay below the folder named with its work's code."""
    parts = [part for part in re.split(r"[\\/]+", path) if part]
    below = next((index + 1 for index, part in enumerate(parts[:-1]) if asmr.work_id_from_code(part) == work_id),
                 len(parts) - 1)
    return tuple(parts[below:])


def _told(found: LocalWork, rows: Iterable[dict[str, Any]] = ()) -> Work:
    """The work without asking the site: as it told the work of the library's ``rows``, else as the folder tells, by
    the ``work.json`` of an earlier download or by its name."""
    known = next((row for row in rows if (info := _info(row)).get("work_title") and not info.get(_LOCAL)), None)
    info = _info(known) or asmr_files.read_work_info(found.folder)
    if str(info.get("work_id") or "") != str(found.work_id):
        return Work(found.work_id, found.title, code=found.code)
    name = str(info.get("circle") or "")
    vas = info.get("vas") if isinstance(info.get("vas"), list) else []
    return Work(found.work_id, str(info.get("work_title") or found.title), code=found.code,
                circle=Person(str(info.get("circle_id") or ""), name) if name else None,
                vas=tuple(Person(str(va), str(va)) for va in vas if va),
                tags=tuple(Tag(0, name) for name in parse_tags(str((known or {}).get("tags_json") or ""))),
                release=str(info.get("release") or ""), age=str(info.get("age") or ""),
                has_subtitle=bool(info.get("has_subtitle")), cover=str(info.get("cover") or ""))


def _made_up(work_id: int, file: LocalFile) -> str:
    """A key for a file the site does not list: the same for the same place in the work, on any device."""
    digest = hashlib.sha1("/".join(map(same_name, file.place)).encode("utf-8")).hexdigest()
    return asmr.file_key(work_id, _MADE_UP + int(digest, 16) % (10 ** 12 - _MADE_UP))


def _kind(name: str) -> str:
    ext = asmr.extension(name)
    if ext in asmr.AUDIO_EXTENSIONS:
        return AUDIO
    return IMAGE if ext in PICTURES else TEXT if ext in _TEXTS or ext in asmr.SUBTITLE_EXTENSIONS else OTHER


def _row(work: Work, key: str, title: str, file: LocalFile, node: Node | None, told: Any) -> dict[str, Any]:
    """The record a finished download of the file would leave, for a file at a place of its own."""
    from ..download.task_metadata import compact_video_raw_json

    duration = node.duration if node is not None else 0.0
    info = asmr_files.metadata(work, Node(_kind(file.name), title, file.folders, duration=duration, size=file.size))
    info["id"] = key
    info["asmr"].update(path="/".join(file.place), **({_LOCAL: told} if told else {}))
    return {
        "video_id": key, "title": title, "author": info["user"]["name"], "published_at": info["createdAt"],
        "likes": None, "views": info["numViews"], "slug": "", "rating": info["rating"], "duration": int(duration or 0),
        "comments": info["numComments"], "tags_json": json.dumps(info["tags"], ensure_ascii=False),
        "raw_json": compact_video_raw_json(info), "source_url": info["source_url"], "file_path": file.path,
        "quality": asmr.extension(file.name).upper(), "remote_path": "",
    }


def _moved_row(old: dict[str, Any], file: LocalFile, told: Any) -> dict[str, Any]:
    """The record as it was, for the file where it is now."""
    try:
        raw = json.loads(str(old.get("raw_json") or "") or "{}")
    except ValueError:
        raw = {}
    if isinstance(raw, dict) and isinstance(raw.get("asmr"), dict):
        raw["asmr"]["path"] = "/".join(file.place)
        if raw["asmr"].get(_LOCAL):
            raw["asmr"][_LOCAL] = told
        old = {**old, "raw_json": json.dumps(raw, ensure_ascii=False, separators=(",", ":"))}
    return {**old, "file_path": file.path, "remote_path": ""}


def _storage(folder: str) -> str:
    root = os.path.abspath(str(app_config.download_dir or ""))
    try:
        inside = os.path.commonpath([root, os.path.abspath(folder)]) == root
    except ValueError:  # another drive
        inside = False
    return STORAGE_LOCAL if inside else STORAGE_LINKED


# ── covers ───────────────────────────────────────────────────────────────────

def covers_folder() -> Path:
    """The site's covers of the works added this way: not in the owner's folders, nor in a cache that is cleared."""
    from ...paths import app_data_dir

    return app_data_dir() / "library_covers"


def _cover(found: LocalWork, work: Work, from_site: bool) -> str:
    beside = os.path.join(found.folder, asmr_files.COVER_NAME)  # saved by a download of this app's
    if os.path.isfile(beside):
        return beside
    kept = covers_folder() / f"{work.key}.jpg"
    if kept.is_file() or from_site and work.cover and _fetch_cover(work.cover, kept):
        return str(kept)
    return own_picture(found)


def _fetch_cover(url: str, target: Path) -> bool:
    from . import playback

    try:
        data = playback.file_bytes(Node(IMAGE, target.name, download_url=url), limit=_COVER_LIMIT)
        if not image_kind(data):
            return False
        target.parent.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(prefix=target.stem, suffix=".tmp", dir=target.parent)
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.replace(temp, target)
        return True
    except (AsmrError, OSError):
        logger.info("No cover for %s", target.stem, exc_info=True)
        return False


def own_picture(found: LocalWork) -> str:
    """The work's picture that looks most like its cover: by name, then the one nearest to the top, then the largest."""
    pictures = [file for file in found.files if asmr.extension(file.name) in PICTURES and file.size <= _COVER_LIMIT]

    def order(file: LocalFile) -> tuple:
        stem = os.path.splitext(file.name)[0]
        named = bool(_COVER_NAME.search(stem)) or asmr.work_id_from_code(stem) == found.work_id
        return not named, len(file.folders), -file.size, file.path

    return min(pictures, key=order).path if pictures else ""


def forget_covers(history) -> None:
    """Delete the covers of works no longer in the library."""
    folder = covers_folder()
    kept = {path.stem: path for path in folder.glob("*.jpg")} if folder.is_dir() else {}
    known = history.get_part_records(list(kept)) if kept else {}
    for key, path in kept.items():
        if key not in known:
            path.unlink(missing_ok=True)
