"""The library of downloaded videos.

Reading only: "Sync" in the library deletes the record of every file it does not
find, all of them when a disk is not mounted, so agents do not get it.
"""
from __future__ import annotations

from typing import Any

from ...core.sqlite_utils import local_time
from ...presentation.history import library as lib
from ...presentation.history import snapshot
from .. import host
from ..registry import LIMIT, OFFSET, page, tool
from ..schema import text

STATES = ("all", "present", "elsewhere", "missing")


@tool("Search the library", """Downloaded videos, newest first, with where their files are: present (in the download folder
      or on the aria2 host), elsewhere (there, but outside the download folder) or missing (no longer where it was saved).
      scan_folder and repair_files on the folder a file is in now correct its record.""", read_only=True,
      query=text("Words in the title, author, tags or path."),
      state=text("Which records.", choices=STATES, default="all"), limit=LIMIT, offset=OFFSET)
def search_library(query: str | None, state: str, limit: int, offset: int) -> dict[str, Any]:
    records, states, tags, _infos = snapshot.read_from(host.downloads_manager())

    def state_of(record: dict[str, Any]) -> tuple:
        return states.get(str(record.get("video_id", "") or "")) or lib.compute_record_state(record)

    def where(record: dict[str, Any]) -> str:
        found = state_of(record)
        return "present" if found[1] in ("ok", "remote") else "elsewhere" if len(found) > 3 and found[3] else "missing"

    counts = dict.fromkeys(STATES[1:], 0)
    for record in records:
        counts[where(record)] += 1
    visible, _counts = lib.filter_records(
        records, state_of=lambda r: tuple(state_of(r)[:3]), query=query or "",
        tags_of=lambda r: tags.get(str(r.get("video_id", "") or ""), ()))
    return {"library": {"records": len(records), **counts}, **page([{
        "video_id": r.get("video_id"), "title": r.get("title"), "author": r.get("author"),
        "published": str(r.get("published_at", "") or "")[:10], "downloaded": local_time(r.get("downloaded_at"))[:10],
        "quality": r.get("quality"), "watched": bool(r.get("watched_at")), "file": r.get("file_path"), "state": where(r),
    } for r in visible if state in ("all", where(r))], limit, offset)}
