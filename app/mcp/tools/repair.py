"""Matching a folder's files to their videos and bringing names, covers and records in order."""
from __future__ import annotations

import os
import threading
import uuid
from dataclasses import replace
from typing import Any

from ...config import app_config
from ...core.repair import runs
from ...core.repair.matching import parse_manual_video_id
from ...core.rules import active_rule_id, normalize_rule_payload, rule_store
from ...presentation.repair import page as rp
from .. import host, jobs
from ..registry import LIMIT, OFFSET, WAIT, page, tool
from ..schema import ToolError, flag, text, texts

KEPT = 4  # scans remembered; their rows hold each video's metadata
STATES = ("ready", "ambiguous", "not_found", "conflict", "failed", "completed", "skipped", "all")
SCAN = text("scan_id from scan_folder.")


class Scan:
    def __init__(self, form: rp.RepairForm, items: list[dict[str, Any]]):
        self.id = f"scan-{uuid.uuid4().hex[:8]}"
        self.form = form
        self.items = items
        self.lock = threading.Lock()  # one change at a time

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for item in self.items:
            key = rp.state_key(item) or "unknown"
            out[key] = out.get(key, 0) + 1
        return out


_scans: dict[str, Scan] = {}


def _scan(scan_id: str) -> Scan:
    found = _scans.get(scan_id.strip())
    if found is None:
        raise ToolError("No such scan (only the last few are kept, until the app restarts). Run scan_folder again.")
    return found


def _changing(scan: Scan) -> threading.Lock:
    if not scan.lock.acquire(blocking=False):
        raise ToolError("Another job is working on this scan. Wait for it with get_job.")
    return scan.lock


def _row(item: dict[str, Any]) -> dict[str, Any]:
    row = {"path": item.get("path"), "state": rp.state_key(item), "video_id": item.get("video_id"),
           "title": item.get("title"), "author": item.get("author"), "target": item.get("target_path"),
           "detail": item.get("target_conflict") or item.get("message"), "seconds": item.get("duration")}
    if item.get("choices") and rp.state_key(item) in rp.MANUAL_ID_HINT_STATES:
        row["candidates"] = [{key: c.get(key) for key in ("video_id", "title", "author", "published_at", "duration", "score")
                              if c.get(key)} for c in item["choices"]]
    return {key: value for key, value in row.items() if value not in (None, "")}


@tool("Scan a folder", """Read a folder of videos and find out which Iwara video each file is, and the name and place it
      should have. Nothing is changed. Files that could not be matched can be tried again with match_unmatched.""",
      online=True, folder=text("Folder path on the machine the app runs on. Left out: the download folder."),
      organize=flag("Plan to move the files into output_folder by the rule's folders. false renames them where they are."),
      output_folder=text("With organize: where to. Left out: the scanned folder itself."),
      rule_id=text("Rule whose file name is used (list_rules). Left out: the default rule."), wait_seconds=WAIT)
def scan_folder(folder: str | None, organize: bool, output_folder: str | None, rule_id: str | None,
                wait_seconds: int) -> dict[str, Any]:
    if rule_id and rule_store.find(rule_id) is None:
        raise ToolError(f"No rule {rule_id} on this device.")
    rule = rule_store.find(rule_id or active_rule_id())
    template = str(normalize_rule_payload(rule["payload"] if rule else None).get("filename_template", "") or "")
    form = rp.RepairForm(folder=folder or app_config.download_dir, mode=rp.MODE_ORGANIZE if organize else rp.MODE_IN_PLACE,
                         output=output_folder or "", template=template)
    source = form.source_folder
    if not os.path.isdir(source):
        raise ToolError(f"Not a folder on this machine: {source}")
    if os.path.dirname(source) == source:
        raise ToolError("Choose a folder with videos, not a whole disk.")
    form = replace(form, folder=source)
    manager = host.local_manager()

    def work(job: jobs.Job) -> dict[str, Any]:
        items = runs.scan(manager, source, filename_template=form.effective_template, output_root=form.output_root,
                          move_to_output=form.move_to_output, options=form.options(), on_progress=job.progress,
                          should_stop=job.should_stop)
        scan = Scan(form, items)
        _scans[scan.id] = scan
        while len(_scans) > KEPT:
            _scans.pop(next(iter(_scans)))
        return {"scan_id": scan.id, "folder": source, "files": len(items), "states": scan.counts(),
                "next": "list_scanned_files shows the plan; match_unmatched tries the unmatched ones; repair_files applies it."}

    return jobs.run("scan_folder", work, wait=wait_seconds, key="scan")


@tool("Scanned files", """The files of a scan: what each was matched to and its planned name. ambiguous and not_found ones
      list candidates to choose from.""", read_only=True, required=("scan_id",), scan_id=SCAN,
      state=text("Only files in this state.", choices=STATES, default="all"), limit=LIMIT, offset=OFFSET)
def list_scanned_files(scan_id: str, state: str, limit: int, offset: int) -> dict[str, Any]:
    scan = _scan(scan_id)
    rows = [item for item in scan.items if state == "all" or rp.state_key(item) == state]
    out = page(rows, limit, offset)
    out["items"] = [_row(item) for item in out["items"]]
    return {"states": scan.counts(), **out}


def _match(scan: Scan, job: jobs.Job) -> dict[str, Any]:
    found = runs.match_unmatched(host.local_manager(), scan.items, options=scan.form.options(), on_progress=job.progress,
                                 should_stop=job.should_stop)
    scan.items = found.pop("items")
    return found


@tool("Match unmatched files", """Try the files of a scan that have no video yet again: several readings of the name, both
      Iwara sites, and the length of the file. Only certain matches are taken; nothing on disk changes.""", online=True,
      required=("scan_id",), scan_id=SCAN, wait_seconds=WAIT)
def match_unmatched(scan_id: str, wait_seconds: int) -> dict[str, Any]:
    scan = _scan(scan_id)

    def work(job: jobs.Job) -> dict[str, Any]:
        with_lock = _changing(scan)
        try:
            return {"scan_id": scan.id, **_match(scan, job), "states": scan.counts()}
        finally:
            with_lock.release()

    return jobs.run("match_unmatched", work, wait=wait_seconds, key=scan.id)


@tool("Set a file's video", "Say which Iwara video a scanned file is, when the automatic match could not.", online=True,
      required=("scan_id", "path", "video"), scan_id=SCAN, path=text("path of the file, as list_scanned_files gives it."),
      video=text("Video link or ID."))
def set_file_match(scan_id: str, path: str, video: str) -> dict[str, Any]:
    scan = _scan(scan_id)
    index = next((i for i, item in enumerate(scan.items) if item.get("path") == path), None)
    if index is None:
        raise ToolError("This file is not in the scan.")
    if not rp.id_editable(scan.items[index]):
        raise ToolError("This file is repaired already.")
    if not parse_manual_video_id(video):
        raise ToolError(f"Not an Iwara video link or ID: {video}")
    lock = _changing(scan)
    try:
        scan.items = runs.resolve(host.local_manager(), scan.items, path, video, options=scan.form.options())
        return _row(scan.items[index])
    finally:
        lock.release()


@tool("Repair files", """Apply a scan's plan: rename (or move, when the scan was made with organize) the files that are
      ready, with their covers and NFO files, fetch missing covers, and add them to the library. Existing files are never
      overwritten. auto_match runs match_unmatched first.""", destructive=True, online=True, required=("scan_id",),
      scan_id=SCAN, paths=texts("Only these files (path). Left out: every ready one.", most=5000),
      auto_match=flag("Try the unmatched files again first and repair those found too."), wait_seconds=WAIT)
def repair_files(scan_id: str, paths: list[str] | None, auto_match: bool, wait_seconds: int) -> dict[str, Any]:
    scan = _scan(scan_id)

    def work(job: jobs.Job) -> dict[str, Any]:
        lock = _changing(scan)
        try:
            matched = _match(scan, job) if auto_match else {}
            if job.should_stop():
                return {"scan_id": scan.id, **({"matching": matched} if matched else {})}
            wanted = None if paths is None else set(paths)
            chosen = [i for i, item in enumerate(scan.items) if item.get("status") == "ready"
                      and not item.get("target_conflict") and (wanted is None or item.get("path") in wanted)]
            if not chosen:
                raise ToolError("No file is ready to repair. See list_scanned_files.")
            summary = runs.repair(host.local_manager(), [scan.items[i] for i in chosen], options=scan.form.options(),
                                  on_progress=job.progress, should_stop=job.should_stop)
            results = summary.pop("items")
            items = list(scan.items)
            for index, item in zip(chosen, results):
                items[index] = item
            scan.items = items
            failed = [_row(item) for item in results if item.get("status") == "failed"]
            return {"scan_id": scan.id, **({"matching": matched} if matched else {}), **summary,
                    "failures": failed[:20], "states": scan.counts()}
        finally:
            lock.release()

    return jobs.run("repair_files", work, wait=wait_seconds, key=scan.id)
