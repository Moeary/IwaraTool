"""Subscribed authors and playlists: refreshing them and downloading what is new."""
from __future__ import annotations

from typing import Any

from ...core.sqlite_utils import local_time
from ...core.subscription.batch import refresh_sources
from ...presentation.subscription.item_queries import downloadable_ids, item_state, item_unavailable
from ...presentation.subscription.source_actions import add_source_from_text, remove_sources
from ...signal_bus import signal_bus
from .. import host, jobs
from ..registry import LIMIT, OFFSET, WAIT, page, tool
from ..schema import ToolError, flag, numbers, text, texts
from .downloads import RULE, START, pick_rule, queue

LABEL = "Subscriptions"
SOURCES = numbers("Source IDs from list_subscriptions. Left out: all of them.")


def _known(source_ids: list[int] | None) -> dict[int, dict[str, Any]]:
    sources = {int(s["id"]): s for s in host.local_manager().subscriptions.list_sources()}
    missing = [i for i in source_ids or [] if i not in sources]
    if missing:
        raise ToolError(f"No such subscriptions: {missing}. See list_subscriptions.")
    return sources


def _queue_videos(ids: list[str], rule_id: str | None, start: bool, job: jobs.Job) -> dict[str, Any]:
    """Subscriptions are kept here; their downloads go to the NAS when connected."""
    videos = host.local_manager().subscription_videos(ids)
    downloads = host.downloads_manager()
    preview = downloads.preview_videos(videos, rule_id=str(pick_rule(downloads, rule_id)["id"]), label=LABEL)
    return queue(downloads, preview, start=start, should_stop=job.should_stop)


@tool("List subscriptions", "Subscribed authors and playlists with how many videos are known, new and not downloaded.",
      read_only=True, limit=LIMIT, offset=OFFSET)
def list_subscriptions(limit: int, offset: int) -> dict[str, Any]:
    return page([{
        "id": s["id"], "type": s.get("source_type"), "title": s.get("title") or s.get("source_key"),
        "key": s.get("source_key"), "enabled": bool(int(s.get("enabled", 1) or 0)), "videos": s.get("item_count"),
        "new": s.get("new_count"), "not_downloaded": s.get("undownloaded_count", 0),
        "unavailable": s.get("unavailable_count", 0), "checked": local_time(s.get("last_checked_at")),
    } for s in host.local_manager().get_subscription_sources()], limit, offset)


@tool("Refresh subscriptions", """Look for new videos from subscribed authors and playlists. With download_new the new ones
      are queued right away.""", online=True, source_ids=SOURCES,
      download_new=flag("Download the new videos too."), rule_id=RULE, wait_seconds=WAIT)
def refresh_subscriptions(source_ids: list[int] | None, download_new: bool, rule_id: str | None,
                          wait_seconds: int) -> dict[str, Any]:
    _known(source_ids)
    if download_new:
        pick_rule(host.downloads_manager(), rule_id)
    manager = host.local_manager()

    def work(job: jobs.Job) -> dict[str, Any]:
        finished = 0

        def progress(event: dict[str, Any]) -> None:
            nonlocal finished
            finished += event.get("stage") == "finished"
            job.progress(finished, int(event.get("total") or 0), str(event.get("title") or ""))

        summary = refresh_sources(manager, list(source_ids or []), ignore_disabled=bool(source_ids), on_progress=progress)
        signal_bus.subscription_sources_changed.emit()
        if summary.get("busy"):
            raise ToolError("A subscription refresh is already running in the app. Try again when it is over.")
        new = list(summary.get("new_video_ids") or [])
        out = {"checked": summary["sources"], "new_videos": len(new), "new_video_ids": new[:100],
               "errors": [{"title": e.get("title"), "error": e.get("error")} for e in summary["errors"][:20]]}
        if download_new and new and not job.should_stop():
            out["downloads"] = _queue_videos(new, rule_id, True, job)
        return out

    return jobs.run("refresh_subscriptions", work, wait=wait_seconds, key="subscriptions")


@tool("Subscription videos", "Videos of the subscriptions, newest first.", read_only=True, source_ids=SOURCES,
      state=text("Which videos.", choices=("new", "not_downloaded", "downloaded", "unavailable", "all"), default="not_downloaded"),
      limit=LIMIT, offset=OFFSET)
def list_subscription_videos(source_ids: list[int] | None, state: str, limit: int, offset: int) -> dict[str, Any]:
    items = _items(source_ids)
    wanted = {"new": {"new"}, "not_downloaded": {"new", "", "moved"},
              "downloaded": {"downloaded", "remote", "moved"}}.get(state)
    rows, seen = [], set()
    for item in sorted(items, key=lambda i: str(i.get("published_at", "") or ""), reverse=True):
        found, unavailable = item_state(item), item_unavailable(item)
        if item["video_id"] in seen or (wanted is not None and found not in wanted):
            continue
        if state == "unavailable" and not unavailable or state == "not_downloaded" and unavailable:
            continue  # what cannot be had is not "missing"; a copy from before can be there ("state")
        seen.add(item["video_id"])
        rows.append({"id": item["video_id"], "source_id": item.get("source_id"), "title": item.get("title"),
                     "author": item.get("author"), "published": str(item.get("published_at", "") or "")[:10],
                     "state": found or "not_downloaded", **({"unavailable": True} if unavailable else {}),
                     **({"reason": item["download_reason"]} if item.get("download_reason") else {})})
    return page(rows, limit, offset)


def _items(source_ids: list[int] | None) -> list[dict[str, Any]]:
    _known(source_ids)
    manager = host.local_manager()
    if not source_ids:
        return manager.get_subscription_items(None)
    return [item for source_id in source_ids for item in manager.get_subscription_items(source_id)]


@tool("Download subscription videos", """Queue the videos of subscriptions that are not downloaded yet. Without any
      argument: everything missing, from every subscription.""", online=True, source_ids=SOURCES,
      video_ids=texts("Only these videos of the subscriptions.", most=2000),
      only_new=flag("Only videos not seen before."), rule_id=RULE, start=START, wait_seconds=WAIT)
def download_subscription_videos(source_ids: list[int] | None, video_ids: list[str] | None, only_new: bool,
                                 rule_id: str | None, start: bool, wait_seconds: int) -> dict[str, Any]:
    ids = downloadable_ids(_items(source_ids), only_new=only_new)
    if video_ids is not None:
        wanted = {v.strip().casefold() for v in video_ids}
        ids = [i for i in ids if i.casefold() in wanted]
    if not ids:
        return {"queued": 0, "note": "Nothing to download: all there, queued or unavailable."}
    return jobs.run("download_subscriptions", lambda job: _queue_videos(ids, rule_id, start, job), wait=wait_seconds,
                    key="subscription_downloads")


@tool("Add subscriptions", "Subscribe to authors or playlists by link or user name.", required=("links",),
      links=texts("Author or playlist links, or user names."))
def add_subscriptions(links: list[str]) -> dict[str, Any]:
    manager = host.local_manager()
    added, refused = {}, []
    for link in links:
        source_id = add_source_from_text(manager, link)
        if source_id:
            added[link] = source_id
        else:
            refused.append(link)
    if added:
        signal_bus.subscription_sources_changed.emit()
    return {"source_ids": added, "not_understood": refused,
            **({"next": "refresh_subscriptions with these IDs reads their videos."} if added else {})}


@tool("Import followed authors", "Subscribe to every author the signed-in Iwara account follows.", online=True,
      wait_seconds=WAIT)
def import_followed_authors(wait_seconds: int) -> dict[str, Any]:
    def work(_job: jobs.Job) -> dict[str, Any]:
        result = host.local_manager().import_followed_author_subscriptions()
        if result.get("error"):
            raise ToolError(str(result["error"]))
        signal_bus.subscription_sources_changed.emit()
        return {"imported": result.get("imported", 0)}

    return jobs.run("import_followed", work, wait=wait_seconds, key="subscriptions")


@tool("Remove subscriptions", "Unsubscribe. Downloaded files stay. Ask the user first.", destructive=True,
      required=("source_ids",), source_ids=numbers("Source IDs from list_subscriptions."))
def remove_subscriptions(source_ids: list[int]) -> dict[str, Any]:
    known = _known(source_ids)
    remove_sources(host.local_manager(), source_ids)
    signal_bus.subscription_sources_changed.emit()
    return {"removed": [known[i].get("title") or known[i].get("source_key") for i in dict.fromkeys(source_ids)]}
