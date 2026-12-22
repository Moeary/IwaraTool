"""A second, harder look at the files a scan could not match.

The scan searches once, with the filename's title on the site in use.  Here each
file left over is searched under several readings of its name, on both Iwara
sites, and the candidates are checked against the file's own length when ffmpeg
can read it.  A video whose length differs is never taken; one that alone has
the right length is.  Without that proof the scan's own rule decides, so an
uncertain file stays undecided, with better choices to pick from.
"""
from __future__ import annotations

import os
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from typing import Any

from ...i18n import tr
from .. import site as sites
from ..download.media import video_metadata
from ..net_policy import cancellation_requested
from .matching import (
    CANDIDATE_SCORE_FLOOR,
    filename_search_text,
    filename_stem,
    merge_repair_choices,
    normalize_match_text,
    pick_repair_candidate,
    repair_choices,
)

PENDING_STATES = frozenset({"not_found", "ambiguous", "failed"})
MAX_QUERIES = 4
SEARCH_LIMIT = 32
CHOICES_TO_CHECK = 5
WORKERS = 4
# The API gives whole seconds, and a re-muxed file may gain a fraction of one.
SAME_LENGTH_SECONDS = 1.5
OTHER_LENGTH_SECONDS = 4.0
# A short part (a character's name) fits many videos, and one of many has the same length by chance.
MAX_LOOSE = 6

_SEGMENTS = re.compile(r"[\[\]【】()（）「」『』《》〈〉|｜/／~～_]+|\s[-–—]\s")
_LETTERS = re.compile(r"[^\W\d_]")


def pending(item: dict[str, Any]) -> bool:
    """A scanned file still without a video (one whose ID is known but unavailable is no match problem)."""
    return str(item.get("status", "") or "") in PENDING_STATES and not str(item.get("video_id", "") or "").strip()


def search_queries(path: str) -> list[str]:
    """What to search for: the title as the scan reads it, as written, then its longest parts."""
    found = [filename_search_text(path), filename_search_text(path, strip_ids=False)]
    parts = [filename_search_text(part.strip()) for part in _SEGMENTS.split(filename_stem(path)) if part.strip()]
    parts = [part for part in parts if len(_LETTERS.findall(part)) >= (2 if not part.isascii() else 4)]
    found += sorted(parts, key=len, reverse=True)
    queries: dict[str, str] = {}
    for query in found:
        key = normalize_match_text(query)
        if key:
            queries.setdefault(key, query)
    return list(queries.values())[:MAX_QUERIES]


def _candidate_id(candidate: dict[str, Any]) -> str:
    return str(candidate.get("video_id", "") or candidate.get("id", "") or "").strip()


def candidate_length(candidate: dict[str, Any]) -> float:
    file = candidate.get("file") if isinstance(candidate.get("file"), dict) else {}
    try:
        return float(file.get("duration") or candidate.get("duration") or 0)
    except (TypeError, ValueError):
        return 0.0


def decide(
    standard: list[tuple[float, dict[str, Any]]], loose: list[tuple[float, dict[str, Any]]], length: float,
) -> tuple[dict[str, Any] | None, str]:
    """``(video, how)`` or ``(None, "")``.

    ``standard`` holds the scores the scan's rule reads, ``loose`` those that also
    count a part of the name; only the file's ``length`` (0: unknown) can prove a loose one.
    """
    if length <= 0:
        chosen, _ambiguous = pick_repair_candidate(standard)
        return chosen, "search" if chosen else ""

    def off(candidate: dict[str, Any]) -> float:
        known = candidate_length(candidate)
        return abs(known - length) if known > 0 else -1.0

    loose = [(s, c) for s, c in loose if s >= CANDIDATE_SCORE_FLOOR]
    if len(loose) > MAX_LOOSE:
        loose = [(s, c) for s, c in standard if s >= CANDIDATE_SCORE_FLOOR]
    same = [(s, c) for s, c in loose if 0 <= off(c) <= SAME_LENGTH_SECONDS]
    if len(same) == 1:
        return same[0][1], "length"
    if same:
        ids = {_candidate_id(c) for _s, c in same}
        chosen, _ambiguous = pick_repair_candidate([(s, c) for s, c in standard if _candidate_id(c) in ids])
        return chosen, "length" if chosen else ""
    chosen, _ambiguous = pick_repair_candidate([(s, c) for s, c in standard if off(c) <= OTHER_LENGTH_SECONDS])
    return chosen, "search" if chosen else ""


def file_length_reader() -> Callable[[str], float]:
    """Seconds of a video file, 0 when unknown (no ffmpeg, a broken file)."""
    from ...config import app_config
    from ..tools import ffmpeg

    try:
        program = ffmpeg.locate(str(app_config.ffmpeg_path or ""))
    except Exception:
        return lambda _path: 0.0

    def read(path: str) -> float:
        try:
            return float(ffmpeg.probe(program, path).duration or 0)
        except Exception:
            return 0.0

    return read


def _search(manager: Any, item: dict[str, Any], path: str, api_call) -> tuple[list[dict[str, Any]], str]:
    """Every candidate the searches and the scan's choices give, each with the site it is on."""
    found: dict[str, dict[str, Any]] = {}
    error = ""
    for choice in list(item.get("choices") or [])[:CHOICES_TO_CHECK]:
        video_id = _candidate_id(choice)
        if not video_id or cancellation_requested():
            continue
        info, _error = video_metadata(video_id, api_call)
        found[video_id.casefold()] = info if info else dict(choice)
    here = sites.current_site()
    for site in (here, sites.other(here)):
        for query in search_queries(path):
            if cancellation_requested():
                return list(found.values()), error
            with sites.site_scope(site):
                rows, _total, _more, failed = api_call(
                    "search_page", "videos", {"query": query, "sort": "relevance"}, page=0, limit=SEARCH_LIMIT)
            error = error or str(failed or "")
            for row in rows or []:
                video_id = _candidate_id(row) if isinstance(row, dict) else ""
                if video_id:
                    found.setdefault(video_id.casefold(), {**row, "_site": sites.site_of_item(row, default=site)})
    return list(found.values()), error


def _match_one(manager: Any, item: dict[str, Any], options: dict[str, Any], api_call, length_of) -> dict[str, Any]:
    path = str(item.get("file_path", "") or item.get("path", "") or "")
    if not os.path.isfile(path):
        return item
    candidates, error = _search(manager, item, path, api_call)
    readings = manager._repair_title_readings(path)
    standard = manager._rank_repair_candidates(path, candidates, titles=readings)
    parts = [query for query in search_queries(path) if query not in readings]
    loose = manager._rank_repair_candidates(path, candidates, titles=[*readings, *parts])
    length = length_of(path)
    chosen, how = decide(standard, loose, length)
    details = None
    if chosen is not None:
        video_id = _candidate_id(chosen)
        site = str(chosen.get("_site", "") or sites.site_of_item(chosen, default=sites.current_site()))
        if length and not candidate_length(chosen):  # the search did not give it: ask the video itself
            with sites.site_scope(site):
                details, _error = video_metadata(video_id, api_call)
            known = candidate_length(details or {})
            if details is None or (known and abs(known - length) > OTHER_LENGTH_SECONDS):
                chosen["duration"] = known
                chosen = None
    if chosen is not None:
        resolved = manager._resolve_repair_one(item, path, video_id, site, options, api_call=api_call, video_info=details)
        if resolved.get("status") == "ready":
            resolved["source"] = f"auto-{how}"
            return resolved
    result = dict(item)
    lengths = {_candidate_id(c).casefold(): candidate_length(c) for c in candidates}
    choices = merge_repair_choices(list(item.get("choices") or []), repair_choices(loose))
    if choices:
        result["choices"] = [{**c, "duration": lengths.get(str(c.get("video_id", "")).casefold(), 0)} for c in choices]
        result["status"] = "ambiguous"
        result["message"] = tr("Several videos could be this file", "有多个作品可能对应此文件",
                               "このファイルに該当しそうな動画が複数あります")
    elif error:
        result["message"] = error
    if length:
        result["duration"] = round(length, 1)
    return result


def match_unmatched(
    manager: Any,
    items: list[dict[str, Any]],
    *,
    options: dict[str, Any],
    on_progress: Callable[[int, int], None] = lambda _done, _total: None,
    should_stop: Callable[[], bool] = cancellation_requested,
    length_of: Callable[[str], float] | None = None,
) -> dict[str, Any]:
    """Try the files without a video again; ``{"items", "tried", "matched", "undecided", "not_found"}``.

    Nothing on disk changes: the matched rows are ready for ``runs.repair``.
    """
    result = [dict(item) for item in items]
    waiting = [index for index, item in enumerate(result) if pending(item)]
    counts = {"tried": 0, "matched": 0, "undecided": 0, "not_found": 0}
    if waiting:
        length_of = length_of or file_length_reader()
        clients: list[Any] = []
        api_call = manager._repair_scan_api(clients)
        executor = ThreadPoolExecutor(max_workers=min(WORKERS, len(waiting)), thread_name_prefix="repair-match")
        futures = {  # each in its own copy of the context: the site, language and cancel token in use
            executor.submit(copy_context().run, _match_one, manager, result[index], options, api_call, length_of): index
            for index in waiting
        }
        try:
            for future in as_completed(futures):
                index = futures[future]
                try:
                    result[index] = future.result()
                except Exception as exc:
                    result[index]["message"] = str(exc)
                counts["tried"] += 1
                status = result[index].get("status")
                counts["matched" if status == "ready" else "undecided" if status == "ambiguous" else "not_found"] += 1
                on_progress(counts["tried"], len(waiting))
                if should_stop():
                    break
        finally:
            executor.shutdown(wait=True, cancel_futures=True)
            for client in clients:
                manager.close_worker_api_client(client)
        result = manager.preview_repair_files(result, options=options)
    return {"items": result, **counts}
