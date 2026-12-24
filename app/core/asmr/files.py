"""Where a work's files land, and what a file task carries.

A work keeps the site's own folder structure under one work folder named by
``asmr_folder_template`` (``{rjid} {title} {circle} {cv}``). The work folder
is fitted to a fixed length first so that every file of the work agrees on
it; only the inner path is shortened further when Windows needs that.
"""
from __future__ import annotations

import os
from typing import Any

from ...config import app_config
from ...i18n import tr
from . import AsmrError, parse_key, watch_url
from .models import Node, Work

DEFAULT_FOLDER_TEMPLATE = "ASMR/{rjid} {title}"
# The cover this app saves: not cover.jpg, which a work may ship itself (its own file keeps that name).
COVER_NAME = "folder.jpg"
FOLDER_TOKENS = ("rjid", "title", "circle", "cv")
_WORK_FOLDER_UNITS = 96
_INNER_FOLDER_UNITS = 64  # a folder inside the work: the same for every file in it
_INNER_DEPTH = 3  # folders inside a work the Windows budget is planned for (at least)
_WORKING_SUFFIX = "_temp.resume.json"  # beside a file while it downloads
# ext4 and most Linux file systems allow 255 bytes of UTF-8 per name; a file being downloaded
# also needs room for "_temp.resume.json" (17 bytes) beside it.
_SEGMENT_BYTES = 236


def _fit(segment: str, units: int) -> str:
    """``segment`` within ``units`` UTF-16 units (Windows) and ``_SEGMENT_BYTES`` bytes of UTF-8 (Linux)."""
    paths = _paths()
    fitted = paths._shorten_path_segment(segment, units)
    while len(fitted.encode("utf-8")) > _SEGMENT_BYTES and units > 24:
        units -= 8
        fitted = paths._shorten_path_segment(segment, units)
    return fitted


def _segment(raw: str, units: int, *, reserved: tuple[str, ...] = (), tag: bool = False) -> str:
    """A safe name for ``raw``.  When making it safe changed it (``Scene: 01`` and ``Scene? 01``
    would both become ``Scene- 01``), or it would take a name this app writes itself, a short tag
    from the original name keeps it apart, the same on every run."""
    import hashlib

    paths = _paths()
    safe = paths._sanitize_path_segment(raw)
    # Names the downloader gives its own files (01.mp3_temp, 01.mp3_temp.resume.json) are tagged too.
    working = safe.casefold().endswith(("_temp", ".resume.json", ".aria2", ".tmp", ".part"))
    if tag or working or safe != raw or safe.casefold() in reserved:
        stem, ext = os.path.splitext(safe)
        tag = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:6]
        safe = f"{stem} ~{tag}{ext}"
    return _fit(safe, units)


def _paths():
    from ..download.paths import DownloadPathMixin

    return DownloadPathMixin


def folder_template() -> str:
    raw = str(app_config.asmr_folder_template or "").strip().replace("\\", "/")
    parts = [part for part in raw.split("/") if part.strip() and part.strip() not in (".", "..")]
    if not parts or raw.startswith("/") or (len(raw) > 1 and raw[1] == ":"):
        return DEFAULT_FOLDER_TEMPLATE
    return "/".join(parts)


def work_folder(work: Work, template: str | None = None) -> list[str]:
    """The work folder's parts below the download folder."""
    paths = _paths()
    values = {
        "rjid": work.code, "title": work.title, "circle": work.circle.name if work.circle else "",
        "cv": "、".join(va.name for va in work.vas[:3]),
    }
    parts = []
    template = template or folder_template()
    if "{rjid}" not in template:
        template += " {rjid}"  # two works of the same title must not share a folder (or a work.json)
    for part in template.split("/"):
        for token, value in values.items():
            part = part.replace("{" + token + "}", str(value).replace("/", "-").replace("\\", "-"))
        part = " ".join(part.split())
        if part:
            parts.append(_fit(paths._sanitize_path_segment(part), _WORK_FOLDER_UNITS))
    return parts or [paths._sanitize_path_segment(work.code or str(work.work_id))]


def relative_path(work: Work, node: Node) -> str:
    """``ASMR/RJ01234567 Title/WAV/Track01.wav`` with every part made safe."""
    from ..download.paths import WINDOWS_MIN_PATH_SEGMENT_LENGTH as MIN_UNITS, WINDOWS_SAFE_PATH_LIMIT as LIMIT

    paths = _paths()
    folder = work_folder(work)
    # Folders inside the work get a fixed cap, never one that depends on a file's name: every
    # file of a folder must land in the same place.  Only the file name is shortened further.
    work_base = os.path.join(os.path.abspath(app_config.download_dir), *folder)
    # The room left once the work folder and a shortest file name are in, shared by up to
    # _INNER_DEPTH folders: it depends on the work alone, so a folder has one name at any depth.
    # The work's own depth when it goes deeper than that (the same for all its files), and room
    # for the downloader's "_temp.resume.json" beside the file.
    depth = max(_INNER_DEPTH, node.depth, len(node.path))
    room = LIMIT - paths._windows_path_length(work_base) - MIN_UNITS - len(_WORKING_SUFFIX) - depth - 1
    cap = max(8, min(_INNER_FOLDER_UNITS, room // depth))
    folders = [_segment(part, cap, tag=i in node.clash_dirs, reserved=() if i else (COVER_NAME, WORK_INFO))
               for i, part in enumerate(node.path)]
    # The work's own folder.jpg or work.json must not meet the ones this app writes at its top.
    name = _segment(node.title, LIMIT, reserved=() if node.path else (COVER_NAME, WORK_INFO), tag=node.clash)
    base = os.path.join(work_base, *folders)
    total = paths._windows_path_length(os.path.join(base, name)) + len(_WORKING_SUFFIX)
    if total > LIMIT:
        length = paths._windows_path_length(name)
        name = _fit(name, max(MIN_UNITS, length - (total - LIMIT)))
    return os.path.join(*folder, *folders, name)


def path_from_info(info: Any) -> str:
    """The same relative path from a file's stored ``asmr`` fields, without asking the site."""
    from .models import Person

    if not isinstance(info, dict):
        return ""
    inner = [part for part in str(info.get("path") or "").split("/") if part]
    try:
        work_id = int(info.get("work_id") or 0)
    except (TypeError, ValueError):
        work_id = 0
    if not inner or work_id <= 0:
        return ""
    circle = Person(str(info.get("circle_id") or ""), str(info.get("circle") or "")) if info.get("circle") else None
    vas = tuple(Person(str(name), str(name)) for name in info.get("vas") or () if isinstance(name, str))
    work = Work(work_id, str(info.get("work_title") or info.get("code") or work_id), code=str(info.get("code") or ""),
                circle=circle, vas=vas)
    dirs = tuple(i for i in info.get("clash_dirs") or () if isinstance(i, int))
    depth = info.get("depth") if isinstance(info.get("depth"), int) else 0
    return relative_path(work, Node("file", inner[-1], tuple(inner[:-1]), clash=bool(info.get("clash")),
                                    clash_dirs=dirs, depth=depth))


def metadata(work: Work, node: Node) -> dict[str, Any]:
    """The work's stable fields, titled after the file, plus where the file sits in the work."""
    info = work.metadata()
    info["id"] = node.key(work.work_id) or info["id"]  # one record per file (marking files keeps them apart)
    info["title"] = node.title
    info["file"] = {"duration": int(node.duration or 0)}
    info["asmr"] = {**info["asmr"], "work_title": work.title, "path": node.relative_path, "kind": node.kind,
                    "size": node.size, **({"clash": True} if node.clash else {}),
                    **({"clash_dirs": list(node.clash_dirs)} if node.clash_dirs else {}),
                    **({"depth": node.depth} if node.depth > _INNER_DEPTH else {})}
    return info


def locate(key: str) -> tuple[Work, Node]:
    """The work and the file a file key names (raises ``AsmrError``)."""
    from . import client, tree

    work_id, file_id = parse_key(key)
    if not file_id:
        raise AsmrError(tr("Choose files of the work to download.", "请先选择作品里要下载的文件。",
                           "作品内のダウンロードするファイルを選んでください。"))
    work = client.work(work_id)
    node = tree.find(client.tracks(work_id), str(file_id))
    if node is None:
        raise AsmrError(tr("ASMR.one no longer lists this file.", "ASMR.one 上已找不到这个文件。",
                           "ASMR.one にこのファイルはもうありません。"))
    return work, node


def task_url(key: str) -> str:
    return watch_url(key)


def stored_info(raw_json: str) -> dict[str, Any]:
    """The work and the file's place in it, as a record keeps them (``metadata``)."""
    import json

    try:
        data = json.loads(raw_json or "{}")
    except (TypeError, ValueError, RecursionError):
        return {}
    info = data.get("asmr") if isinstance(data, dict) else None
    return info if isinstance(info, dict) else {}


def work_folder_of(file_path: str, raw_json: str) -> str:
    """The work folder of a downloaded file: its path without the file's place inside the work."""
    info = stored_info(raw_json)
    inner = str(info.get("path") or "").strip("/")
    if not file_path or not inner:
        return ""
    # Only a file saved where the work's layout puts it (not one placed by a video template,
    # such as a "mark only" rule's): climbing out of anything else could leave the download folder.
    expected = path_from_info(info).replace("\\", "/").split("/")
    saved_inner = "/".join(expected[-len(inner.split("/")):])
    if not saved_inner or not file_path.replace("\\", "/").endswith("/" + saved_inner):
        return ""
    folder = os.path.dirname(file_path)
    for _part in inner.split("/")[:-1]:
        folder = os.path.dirname(folder)
    return folder


WORK_INFO = "work.json"


def write_work_info(file_path: str, raw_json: str) -> str:
    """Write ``work.json`` (the work's stable fields) into its folder once; returns its path or ``""``."""
    import json

    info = stored_info(raw_json)
    folder = work_folder_of(file_path, raw_json)
    if not folder or not info.get("work_id") or not os.path.isdir(folder):
        return ""
    path = os.path.join(folder, WORK_INFO)
    if os.path.exists(path):
        return path
    keep = ("work_id", "code", "work_title", "circle", "circle_id", "vas", "rating", "rate_count", "age",
            "has_subtitle", "release", "cover")
    payload = {"source": "asmr.one", **{key: info[key] for key in keep if key in info}}
    import tempfile

    temp = ""
    try:
        # A temp file of its own: never one of the work's files (a work may ship "work.json.tmp").
        handle, temp = tempfile.mkstemp(prefix=".work-", suffix=".json", dir=folder)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=1)
        os.replace(temp, path)
    except OSError:
        try:
            if temp:
                os.remove(temp)
        except OSError:
            pass
        return ""
    return path


def read_work_info(folder: str) -> dict[str, Any]:
    import json

    try:
        with open(os.path.join(folder, WORK_INFO), encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def payloads(work: Work, nodes) -> list[dict[str, Any]]:
    """Waiting-list items (API-shaped dicts) for chosen files of a work."""
    items = []
    for node in nodes:
        key = node.key(work.work_id)
        if not key or node.is_folder:
            continue
        items.append({**metadata(work, node), "id": key, "_stats_known": False})
    return items
