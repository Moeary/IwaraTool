"""ASMR.one downloads in the library: one row per work instead of one per file.

The snapshot (where the files are) adds each file's work (``work.json`` beside
it, see ``core.asmr.files``, else what the file's own record keeps); the library
store then folds the files of a work into one record keyed by the work, which
lists them under ``files``.
"""
from __future__ import annotations

import os
import posixpath
from typing import Any, Callable

from ...core import asmr
from ...core.download.locations import STORAGE_LINKED
from ...i18n import tr

WORK = "asmr_work"  # the work's fields on a file record (from the snapshot)
FILES = "files"  # a work record's file records
LEVELS = 12  # how far above a file its work folder may be (MP3/Disc 1/Version/Bonus/…)


def work_folder(path: str, isfile: Callable[[str], bool], accept: Callable[[str], bool] = lambda _folder: True) -> str:
    """The folder holding ``work.json`` above ``path`` (one ``accept`` takes: a work may ship a
    ``work.json`` of its own in a subfolder), or ``""``."""
    from ...core.asmr.files import WORK_INFO

    folder = os.path.dirname(path)
    for _ in range(LEVELS):
        if not folder:
            break
        if isfile(os.path.join(folder, WORK_INFO)) and accept(folder):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    return ""


ROUNDS = 3  # folders of one work asked about in the history (its files rarely lie in more than one)
_OF_THE_FILE = frozenset(("path", "kind", "size", "clash", "clash_dirs", "depth"))


def annotate(records: list[dict[str, Any]], isfile: Callable[[str], bool],
             kept: Callable[[list[str]], dict[str, str]] = lambda _keys: {}) -> None:
    """Add the work's fields (and its folder) to each ASMR.one file record; blocking.

    ``kept`` gives the ``raw_json`` of the records it is asked for: they tell the work where no
    ``work.json`` does (a folder brought in from elsewhere, which nothing is written to)."""
    from ...core.asmr.files import read_work_info

    infos: dict[str, dict[str, Any]] = {}
    unknown: dict[int, list[dict[str, Any]]] = {}
    for record in records:
        video_id = str(record.get("video_id", "") or "")
        path = str(record.get("file_path", "") or "")
        if not asmr.is_file_key(video_id) or not path:
            continue
        work_id, _file = asmr.parse_key(video_id)

        def ours(folder: str, work_id=work_id) -> bool:
            if folder not in infos:
                infos[folder] = {**read_work_info(folder), "folder": folder}
            info = infos[folder]
            return str(info.get("work_id", "")) == str(work_id)  # the one written for this work

        folder = "" if record.get("storage") == STORAGE_LINKED else work_folder(path, isfile, ours)
        if folder:
            record[WORK] = infos[folder]
        else:
            unknown.setdefault(work_id, []).append(record)
    for _round in range(ROUNDS):
        if not unknown:
            break
        raws = kept([str(files[0]["video_id"]) for files in unknown.values()])
        left: dict[int, list[dict[str, Any]]] = {}
        for work_id, files in unknown.items():
            info = _kept_work(str(files[0]["file_path"]), raws.get(str(files[0]["video_id"]), ""))
            folder = _slashed(info.get("folder", ""))
            for index, record in enumerate(files):
                if not index or folder and _slashed(record["file_path"]).startswith(folder + "/"):
                    if info:
                        record[WORK] = info
                else:
                    left.setdefault(work_id, []).append(record)
        unknown = left


def _kept_work(path: str, raw_json: str) -> dict[str, Any]:
    """The work's fields as the record of its file at ``path`` keeps them, with the work's folder."""
    from ...core.asmr.files import stored_info, work_folder_of

    info = stored_info(raw_json)
    if not info.get("work_id"):
        return {}
    inside = "/" + str(info.get("path") or "").strip("/")
    folder = path[:-len(inside)] if len(inside) > 1 and _slashed(path).endswith(inside) else ""
    work = {name: value for name, value in info.items() if name not in _OF_THE_FILE}
    return {**work, "folder": folder or work_folder_of(path, raw_json)}


def _slashed(path: str) -> str:
    return str(path or "").replace("\\", "/").rstrip("/")


def _place(work: dict[str, Any]) -> None:
    """Each file's ``path`` inside the work: below its ``work.json`` folder, or (a file on an
    aria2 host, which only has ``remote_path``) below the folder its files share."""
    located = [_slashed(r.get("file_path") or r.get("remote_path") or "") for r in work[FILES]]
    folder = _slashed(info_folder(work))
    if not folder and any(located):
        parents = [path.rpartition("/")[0] for path in located if path]
        try:
            folder = posixpath.commonpath(parents) if len(parents) > 1 else parents[0]
        except ValueError:  # mixed absolute and relative paths
            folder = ""
    for record, path in zip(work[FILES], located):
        own = _slashed(info_folder(record)) or folder  # its own work folder: a work may lie in two
        inside = path[len(own) + 1:] if own and path.startswith(own + "/") else path.rpartition("/")[2]
        record["path"] = inside or str(record.get("title", "") or "")


def fold(records: list[dict[str, Any]], states: dict[str, tuple]) -> tuple[list[dict[str, Any]], dict[str, tuple]]:
    """The records with each work's files as one record; the states of the work records added."""
    out: list[dict[str, Any]] = []
    works: dict[str, dict[str, Any]] = {}
    for record in records:
        video_id = str(record.get("video_id", "") or "")
        if not asmr.is_file_key(video_id):
            out.append(record)
            continue
        work_id, _file_id = asmr.parse_key(video_id)
        key = asmr.work_key(work_id)
        work = works.get(key)
        if work is None:
            info = record.get(WORK) if isinstance(record.get(WORK), dict) else {}
            work = works[key] = {
                "video_id": key, "source_site": record.get("source_site") or asmr.SOURCE, "native_id": str(work_id),
                "title": str(info.get("work_title") or asmr.rj_code(work_id)),
                "author": str(record.get("author", "") or info.get("circle", "") or ""),
                "published_at": str(record.get("published_at", "") or info.get("release", "") or ""),
                "likes": None, "views": record.get("views"), "comments": record.get("comments"),
                "rating": record.get("rating", ""), "duration": 0, "slug": "",
                "source_url": record.get("source_url", ""), "storage": record.get("storage", "local"),
                "file_path": "", "remote_path": "", "thumbnail_path": "", "downloaded_at": "", "watched_at": "",
                WORK: info, FILES: [],
            }
            out.append(work)
        info = record.get(WORK)
        if isinstance(info, dict) and info.get("work_title") and not work[WORK].get("work_title"):
            # A file only marked as downloaded carries no work fields: another file's fill them in.
            work[WORK] = info
            work["title"] = str(info["work_title"])
            work["author"] = work["author"] or str(info.get("circle", "") or "")
            work["published_at"] = work["published_at"] or str(info.get("release", "") or "")
        work[FILES].append(dict(record))
    for work in works.values():
        _place(work)
        # Folders with tracks first (the subtitle beside its track), then the rest by path.
        with_audio = {r["path"].rpartition("/")[0] for r in work[FILES] if _is_audio(r["path"])}
        files = sorted(work[FILES], key=lambda r: (r["path"].rpartition("/")[0] not in with_audio,
                                                   _stem(r["path"]).casefold(), not _is_audio(r["path"]),
                                                   r["path"].casefold()))
        work[FILES] = files
        audio = [r for r in files if _is_audio(r["path"])]
        first = (audio or files)[0]
        work["file_path"] = str(first.get("file_path", "") or "")
        work["remote_path"] = str(first.get("remote_path", "") or "")
        work["thumbnail_path"] = next((str(r.get("thumbnail_path")) for r in files if r.get("thumbnail_path")), "")
        work["downloaded_at"] = max(str(r.get("downloaded_at", "") or "") for r in files)
        watched = [str(r.get("watched_at", "") or "") for r in files]
        work["watched_at"] = max(watched) if all(watched) else ""
        work["duration"] = len(audio)
        work["quality"] = files_text(len(files), len(audio))
        states[work["video_id"]] = work_state([states.get(str(r.get("video_id", "") or "")) for r in files])
    return out, states


def _stem(path: str) -> str:
    """``MP3/01 Welcome`` for ``MP3/01 Welcome.mp3``: a track and its subtitle sort together."""
    stem, dot, _ext = path.rpartition(".")
    return stem if dot else path


def _is_audio(name: str) -> bool:
    return asmr.extension(name) in asmr.AUDIO_EXTENSIONS


def info_folder(work: dict[str, Any]) -> str:
    info = work.get(WORK)
    return str(info.get("folder", "") or "") if isinstance(info, dict) else ""


def is_work(record: dict[str, Any] | None) -> bool:
    return bool(record) and FILES in record


def file_ids(record: dict[str, Any]) -> list[str]:
    return [str(r.get("video_id", "") or "") for r in record.get(FILES) or ()]


def files_text(files: int, audio: int) -> str:
    if audio == files:
        return tr(f"{files} tracks", f"{files} 条音轨", f"{files} トラック")
    return tr(f"{audio} tracks · {files} files", f"{audio} 条音轨 · {files} 个文件", f"{audio} トラック・{files} ファイル")


def work_state(states: list[tuple | None]) -> tuple:
    """A work is as present as its files: every file there, some moved, or all gone."""
    known = [s for s in states if s]
    if not known:
        return ("", "", "", False)
    keys = [s[1] for s in known]
    present = sum(1 for key in keys if key in ("ok", "remote"))
    if present == len(keys):
        first = next(s for s in known if s[1] in ("ok", "remote"))
        return (first[0], first[1], tr(f"All {present} files are there", f"{present} 个文件都在",
                                       f"{present} ファイルすべてあり"), True)
    if present:
        first = next(s for s in known if s[1] in ("ok", "remote"))
        return (first[0], first[1], tr(f"{len(keys) - present} of {len(keys)} files moved or missing",
                                       f"{len(keys)} 个文件中有 {len(keys) - present} 个已移走或缺失",
                                       f"{len(keys)} ファイル中 {len(keys) - present} 件が移動または欠落"), True)
    moved = known[0]
    return (moved[0], moved[1], tr("Every file of the work moved or is missing", "作品的文件都已移走或缺失",
                                   "作品のファイルはすべて移動または欠落"), False)


def work_and_nodes(record: dict[str, Any], present: Callable[[str], bool] = lambda _key: True):
    """A ``Work`` and its downloaded files as ``Node``s, enough to play them without the site.

    Files ``present`` rejects (moved or missing) are left out: the queue then plays what is here."""
    from ...core.asmr.models import AUDIO, OTHER, Node, Work

    info = record.get(WORK) if isinstance(record.get(WORK), dict) else {}
    work_id = int(record.get("native_id") or 0)
    nodes = []
    for file in record.get(FILES) or ():
        if not present(str(file.get("video_id", "") or "")):
            continue
        _work, file_id = asmr.parse_key(str(file.get("video_id", "") or ""))
        parts = str(file.get("path", "") or "").split("/")
        # The record's title is the site's own file name: a long track and its subtitle are
        # shortened apart on disk, but match by their original names.  (Folders keep one saved
        # name for all their files, so the saved ones match.)
        title = str(file.get("title", "") or "")
        name = title if "/" not in title and asmr.extension(title) == asmr.extension(parts[-1]) else parts[-1] or title
        nodes.append(Node(kind=AUDIO if _is_audio(name) else OTHER, title=name, path=tuple(parts[:-1]),
                          file_id=str(file_id)))
    from ...core.rating import RATING_GENERAL

    # The age from work.json, else from the download records' rating (SFW plays all-ages works).
    ratings = {str(f.get("rating", "") or "") for f in record.get(FILES) or ()} | {str(record.get("rating", "") or "")}
    age = str(info.get("age", "") or "") or ("general" if ratings - {""} == {RATING_GENERAL} else "")
    # Names that differ only in case (or Unicode form) are two tracks here too.
    from dataclasses import replace

    from ...core.asmr.models import same_name

    groups: dict[tuple, set[str]] = {}
    for node in nodes:
        groups.setdefault((node.path, same_name(node.title)), set()).add(node.title)
    nodes = [replace(node, clash=True) if len(groups[(node.path, same_name(node.title))]) > 1 else node
             for node in nodes]
    work = Work(work_id=work_id, title=str(record.get("title", "") or ""), age=age,
                cover=str(info.get("cover", "") or ""), code=str(info.get("code", "") or asmr.rj_code(work_id)))
    return work, tuple(nodes)
