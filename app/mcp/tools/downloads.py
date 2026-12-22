"""Finding videos, queueing them and keeping an eye on the queue."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ...core import asmr, hanime1, mediaserver, site as sites
from ...core.download.staging import STAGE_READY
from ...core.download.url_intake import normalized_link
from ...core.download.media import video_metadata
from ...core.media_sources import source_for, source_for_link
from ...core.models import DownloadTask, TaskStatus
from ...core.rating import RATING_ECCHI, api_rating
from ...core.rules import active_rule_id, normalize_rule_payload, rule_store
from ...core.search.models import SearchFilters
from ...core.search.service import run_search
from ...presentation import preferences
from ...presentation.downloads.submission import is_mark_only
from ...presentation.search.request import page_size
from .. import host, jobs
from ..registry import LIMIT, OFFSET, WAIT, page, tool
from ..schema import ToolError, flag, number, text, texts

RULE = text("ID of a download rule (list_rules). Left out: the default rule.")
START = flag("Download at once. false leaves them on the waiting list, to check first.", default=True)
SEARCH_SITES = ("iwara", hanime1.SOURCE, asmr.SOURCE, *mediaserver.KINDS)
RUNNING = (TaskStatus.QUEUED_META, TaskStatus.RESOLVING, TaskStatus.QUEUED_DOWNLOAD, TaskStatus.DOWNLOADING)
STATUSES = tuple(status.value for status in TaskStatus)


def rules(manager: Any) -> tuple[list[dict[str, Any]], str]:
    if getattr(manager, "remote", False):
        answer = manager.rules()
        return list(answer.get("rules") or []), str(answer.get("active", "") or "")
    return rule_store.list_available(), active_rule_id()


def pick_rule(manager: Any, rule_id: str | None) -> dict[str, Any]:
    known, active = rules(manager)
    wanted = str(rule_id or active)
    found = next((rule for rule in known if str(rule.get("id", "")) == wanted), None)
    if found is None and rule_id:
        raise ToolError(f"No rule {rule_id}. See list_rules.")
    return found or {"id": active, "payload": None}


def queue(manager: Any, preview: dict[str, Any], *, start: bool, should_stop: Callable[[], bool]) -> dict[str, Any]:
    """Put a checked list on the waiting list, and confirm it when it should start.

    ``manager`` is the one that checked it: the user may connect to a NAS (or leave it) meanwhile.
    A job stopped while the list was read queues nothing.
    """
    if should_stop():
        return {"queued": 0, "note": "Stopped before anything was queued."}
    reasons: dict[str, int] = {}
    waited = {task.task_id for task in manager.get_tasks() if task.status is TaskStatus.STAGED}
    staged = manager.stage_preview(preview)
    if staged.get("error"):
        raise ToolError(str(staged["error"]))
    batch = str(staged.get("batch_id", "") or "")
    for task in manager.get_tasks():
        if batch and task.batch_id == batch and task.status is TaskStatus.STAGED and task.stage_verdict != STAGE_READY:
            reasons[task.stage_reason or "?"] = reasons.get(task.stage_reason or "?", 0) + 1
    out: dict[str, Any] = {
        "label": staged.get("label", ""), "ready": staged.get("ready", 0), "already_here_or_filtered": staged.get("skip", 0),
        "unavailable": staged.get("unavailable", 0), "already_in_list": staged.get("in_list", 0),
        "why_not": dict(sorted(reasons.items(), key=lambda pair: -pair[1])[:10])}
    if should_stop() and batch:
        # Not those that waited already and joined this batch: the user put them there.
        manager.discard_staged(task_ids=[t.task_id for t in manager.get_tasks() if t.status is TaskStatus.STAGED
                                         and t.batch_id == batch and t.task_id not in waited])
        return {"queued": 0, "note": "Stopped before anything was queued."}
    if not start:
        return {**out, "batch_id": batch, "next": "Waiting. confirm_waiting starts them, discard_waiting drops them."}
    if batch and staged.get("total"):
        done = manager.confirm_staged(batch_id=batch)
        out.update(queued=done.get("queued", 0), marked=done.get("marked", 0))
    else:
        out.update(queued=0)
    return out


@tool("Search videos", """Search a site's videos. The IDs go to add_downloads. Results say whether a video is already
      downloaded or queued.""", read_only=True, online=True, required=("query",),
      query=text("Keywords."),
      site=text("Where to search.", choices=SEARCH_SITES, default="iwara"),
      sort=text("Order.", choices=("relevance", "date", "views", "likes"), default="relevance"),
      min_likes=number("Keep only videos with this many likes.", default=0),
      page_number=number("Result page, from 0.", high=1000, default=0))
def search_videos(query: str, site: str, sort: str, min_likes: int, page_number: int) -> dict[str, Any]:
    if not query.strip():
        raise ToolError("query is empty.")
    usable = {"iwara": True, hanime1.SOURCE: preferences.can_browse_hanime(), asmr.SOURCE: asmr.enabled()}
    if not usable[site] if site in usable else not mediaserver.enabled(site):
        raise ToolError(f"{site} is turned off in Settings (or hidden by the content rating).")
    # As the search page asks: Hanime1 is 18+ only and the media servers know no rating.
    rated = preferences.current_rating() if site in ("iwara", asmr.SOURCE) else RATING_ECCHI if site == hanime1.SOURCE else ""
    rating = api_rating(rated) if rated else ""
    size = 24 if site == asmr.SOURCE else 48 if site in mediaserver.KINDS else page_size(site == "iwara", rating, query)
    filters = SearchFilters(keyword=query.strip(), sort=sort, rating=rating, page_size=size)
    found = run_search(filters, "videos", page_number, source=site, client=host.local_manager(), should_stop=lambda: False)
    if found.error:
        raise ToolError(found.error)
    videos = [v for v in found.videos if not min_likes or (v.like_count or 0) >= min_likes]
    states = _states([v.download_video_id or v.video_id for v in videos])
    return {"page": page_number, "total": found.total, "next_page": found.next_page, "videos": [{
        "id": v.download_video_id or v.video_id, "title": v.title, "author": v.author_username or v.author_name,
        "published": v.published_at[:10], "likes": v.like_count, "views": v.views, "seconds": int(v.duration or 0),
        "url": v.source_url, "state": states.get(v.download_video_id or v.video_id, ""),
    } for v in videos]}


def _states(ids: list[str]) -> dict[str, str]:
    from ...presentation.search.download_status import SearchDownloadStatus, query_download_statuses

    manager = host.downloads_manager()
    if host.on_nas():
        return {key: value.get("task") or value.get("status", "") for key, value in manager.download_states(ids).items()}
    tasks = {task.video_id.lower(): task.status.value for task in manager.get_tasks() if task.video_id}
    records = query_download_statuses(manager.history, ids)
    return {video_id: tasks.get(video_id.lower(), "") or (
        "" if records.get(video_id) in (None, SearchDownloadStatus.NOT_DOWNLOADED) else records[video_id].value)
        for video_id in ids}


@tool("Download rules", "The rules a download can use: file names, folders, filters. active marks the default one.",
      read_only=True)
def list_rules() -> list[dict[str, Any]]:
    known, active = rules(host.downloads_manager())
    out = []
    for rule in known:
        payload = normalize_rule_payload(rule.get("payload"))
        out.append({"id": rule.get("id"), "name": rule.get("name"), "active": rule.get("id") == active,
                    "file_name": payload.get("filename_template", ""), "filters": bool(payload.get("filter_enabled")),
                    "only_marks": is_mark_only(payload)})
    return out


@tool("Add downloads", """Download videos by link or ID, any number at once. An author or playlist link stands for all
      its videos. What is already downloaded, or stopped by the rule, is left out and counted.""", online=True,
      required=("links",), links=texts("Video, author or playlist links, or video IDs."),
      rule_id=RULE, start=START, wait_seconds=WAIT)
def add_downloads(links: list[str], rule_id: str | None, start: bool, wait_seconds: int) -> dict[str, Any]:
    manager = host.downloads_manager()
    picked = pick_rule(manager, rule_id)
    rule = str(picked["id"])
    payload = normalize_rule_payload(picked.get("payload"))
    filtered = bool(payload["filter_enabled"] or payload["title_include"] or payload["title_exclude"])
    try:
        urls = list(dict.fromkeys(normalized_link(link) for link in links if link.strip()))
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    if not urls:
        raise ToolError("No links given.")
    videos: list[dict[str, Any]] = []
    listings: list[str] = []
    refused: list[str] = []
    taken: dict[str, bool] = {}  # an older NAS would read another site's key as an Iwara ID
    for url in urls:
        source = source_for_link(url)
        parsed = None if source else host.local_manager()._parse_iwara_url(url)
        if source:
            if source.key not in taken:
                taken[source.key] = not getattr(manager, "remote", False) or manager.client.info().get(source.key) is True
            if not taken[source.key]:
                raise ToolError(f"The NAS cannot take {source.key} downloads: update it, or turn the site on there.")
            key = source.key_from_link(url)
            title = asmr.rj_code(asmr.native_id(key)) if asmr.is_work_key(key) else key
            videos.append({"id": key, "title": title}) if key else refused.append(url)
        elif parsed and parsed[0] in ("user", "playlist"):
            listings.append(url)
        elif parsed and parsed[0] == "video":
            videos.append({"id": str(parsed[1]), "title": str(parsed[1]), "source_url": url, "_stats_known": False})
        elif parsed is None and sites.is_post_id(url):
            videos.append({"id": url, "title": url, "_stats_known": False})
        else:
            refused.append(url)
    if not videos and not listings:
        raise ToolError(f"Not video, author or playlist links: {', '.join(refused[:5])}")

    def work(job: jobs.Job) -> dict[str, Any]:
        batches = []
        unread = _add_details(videos, job) if filtered else []
        if unread and start:
            # Unreadable here, perhaps not where it downloads (a NAS has its own account): the queue
            # reads each video itself, applies the rule then, and shows what is wrong.
            for video in unread:
                if not job.should_stop():
                    manager.add_url(video.get("source_url") or sites.video_url(video["id"]), rule_id=rule)
        steps: list[str | None] = ([None] if videos else []) + listings
        for index, url in enumerate(steps):
            if job.should_stop():
                break
            job.progress(index, len(steps), url or f"{len(videos)} videos")
            try:
                preview = (manager.preview_videos(videos, rule_id=rule) if url is None
                           else manager.preview_listing(url, rule_id=rule))
                batches.append(queue(manager, preview, start=start, should_stop=job.should_stop))
            except ToolError as exc:
                batches.append({"link": url or "", "error": str(exc)})
        job.progress(len(steps), len(steps))
        return {"batches": batches, **({"not_understood": refused} if refused else {}),
                **({"added_unchecked" if start else "could_not_be_read": [video["id"] for video in unread],
                    "note": "These could not be read yet." + (" list_downloads shows how they go." if start else "")}
                   if unread else {})}

    return jobs.run("add_downloads", work, wait=wait_seconds)


def _add_details(videos: list[dict[str, Any]], job: jobs.Job) -> list[dict[str, Any]]:
    """A bare link has only its ID, but the rule may look at the title or date: read them first.

    Videos that cannot be read leave the list and are returned."""
    unread: list[dict[str, Any]] = []
    for index, video in enumerate(list(videos)):
        if job.should_stop():
            break
        source = source_for(video["id"])
        if source is not None and not source.rule_filters:
            continue
        job.progress(index, len(videos), video["id"])
        with sites.site_scope(sites.site_of_url(video.get("source_url", ""))):
            found, _error = video_metadata(video["id"], host.local_manager()._api_call)
        if found:
            video.pop("_stats_known", None)
            video.update({**found, "id": video["id"]})
        else:
            videos.remove(video)
            unread.append(video)
    return unread


def task_row(task: DownloadTask) -> dict[str, Any]:
    row: dict[str, Any] = {"task_id": task.task_id, "video_id": task.video_id, "title": task.title,
                           "author": task.author, "status": task.status.value}
    if task.status is TaskStatus.DOWNLOADING:
        row["speed"] = task.speed_str
    if task.total_bytes and task.status is not TaskStatus.COMPLETED:
        row["percent"] = round(100 * task.downloaded_bytes / task.total_bytes, 1)
        row["megabytes"] = round(task.total_bytes / 1_000_000, 1)
    if task.status is TaskStatus.STAGED:
        row.update(batch_id=task.batch_id, verdict=task.stage_verdict, reason=task.stage_reason)
    if task.error_msg:
        row["error"] = task.error_msg
    if task.status is TaskStatus.COMPLETED:
        row["file"] = task.file_path or task.remote_path
    return row


@tool("List downloads", """The download queue: progress, speed and errors of each task, running ones first, with a count
      of every status.""", read_only=True,
      status=text("Only tasks in this status.", choices=STATUSES), limit=LIMIT, offset=OFFSET)
def list_downloads(status: str | None, limit: int, offset: int) -> dict[str, Any]:
    from .status import task_counts

    tasks = host.downloads_manager().get_tasks()
    order = {value: index for index, value in enumerate((
        "downloading", "resolving", "cancelling", "queued_download", "queued_meta", "failed", "staged", "cancelled", "skipped"))}
    rows = sorted((t for t in tasks if not status or t.status.value == status),
                  key=lambda t: order.get(t.status.value, 99))
    return {"counts": task_counts(tasks), **page([task_row(t) for t in rows], limit, offset)}


@tool("Retry downloads", "Try failed or cancelled downloads again: the given tasks, or every failed one.",
      task_ids=texts("Task IDs from list_downloads. Left out: every failed task."))
def retry_downloads(task_ids: list[str] | None) -> dict[str, Any]:
    manager = host.downloads_manager()
    if task_ids is None:
        retried, present = manager.retry_all_failed()
        return {"retried": retried, "were_already_downloaded": present}
    known = {task.task_id: task.status for task in manager.get_tasks()}
    again = {TaskStatus.CANCELLED: manager.restore_cancelled_task, TaskStatus.FAILED: manager.retry_task}
    wanted = list(dict.fromkeys(task_ids))
    # An older NAS answers nothing for a retry: only a plain no is one.
    refused = [i for i in wanted if known.get(i) not in again or again[known[i]](i) is False]
    return {"retried": len(wanted) - len(refused), "not_retried": refused,
            **({"note": "Only failed and cancelled downloads can be retried; one still stopping can be in a moment."}
               if refused else {})}


@tool("Cancel downloads", "Stop downloads. They stay in the list and retry_downloads brings them back.", destructive=True,
      task_ids=texts("Task IDs from list_downloads."), all_active=flag("Stop everything queued or running instead."))
def cancel_downloads(task_ids: list[str] | None, all_active: bool) -> dict[str, Any]:
    manager = host.downloads_manager()
    if not all_active and not task_ids:
        raise ToolError("Give task_ids, or all_active=true.")
    # Waiting videos are left to discard_waiting (an older NAS would queue a cancelled one after a restart).
    running = [t.task_id for t in manager.get_tasks() if t.status in RUNNING and (all_active or t.task_id in task_ids)]
    return {"cancelled": sum(1 for task_id in running if manager.cancel_task(task_id))}


BATCH = text("One batch only (batch_id). Left out: everything that waits.")


@tool("Waiting list", "Batches waiting for confirmation, with how many videos of each are ready.", read_only=True)
def list_waiting() -> list[dict[str, Any]]:
    return host.downloads_manager().staged_batches()


@tool("Confirm waiting downloads", "Start the waiting videos that are ready; the others of the batch leave the list.",
      batch_id=BATCH)
def confirm_waiting(batch_id: str | None) -> dict[str, Any]:
    return host.downloads_manager().confirm_staged(batch_id=batch_id or "")


@tool("Discard waiting downloads", "Drop waiting videos without downloading them.", destructive=True, batch_id=BATCH)
def discard_waiting(batch_id: str | None) -> dict[str, Any]:
    return {"discarded": host.downloads_manager().discard_staged(batch_id=batch_id or "")}


@tool("Clear finished downloads", "Take completed and skipped tasks off the list. Files and the library stay.")
def clear_finished_downloads() -> dict[str, Any]:
    host.downloads_manager().clear_completed()
    return {"cleared": True}


@tool("Why was it not downloaded", """Everything that keeps one video from being downloaded: the queue, the library, the
      rule, the site. Use it before reporting a failed download as a bug.""", read_only=True, online=True,
      required=("video",), video=text("Video link or ID."), rule_id=RULE)
def explain_not_downloaded(video: str, rule_id: str | None) -> dict[str, Any]:
    if host.on_nas():
        raise ToolError("Downloads are on the NAS: ask the MCP server of the NAS itself.")
    return host.local_manager().explain_not_downloaded(video, rule_id=str(pick_rule(host.local_manager(), rule_id)["id"]))
