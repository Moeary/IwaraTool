"""Refresh several subscription sources, reporting progress through a callback.

Runs off the UI thread (``asyncio.to_thread``) and stops when the current
``CancelToken`` is cancelled.  ``manager`` is the download manager (passed in
so tests can replace it).
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..net_policy import cancellation_requested


def refresh_sources(
    manager: Any,
    source_ids: list[int],
    *,
    ignore_disabled: bool = False,
    on_progress: Callable[[dict[str, Any]], None] = lambda _event: None,
) -> dict[str, Any]:
    """Refresh the given sources one by one (all sources when empty); the combined summary.

    ``on_progress`` gets ``{"stage": "started"|"finished", "index", "total",
    "source_id", "title"[, "summary"]}`` around each source; with no IDs it
    receives the manager's own progress events instead.
    """

    if not source_ids:
        return manager.refresh_all_subscriptions(on_progress)
    summaries: list[dict[str, Any]] = []
    total = len(source_ids)
    for index, source_id in enumerate(source_ids, start=1):
        if cancellation_requested():
            break
        source = manager.subscriptions.get_source(source_id) or {}
        title = str(source.get("title", "") or source.get("source_key", "") or "")
        on_progress({"stage": "started", "index": index, "total": total, "source_id": source_id, "title": title})
        try:
            result = manager.refresh_subscription_source(source_id, ignore_enabled=ignore_disabled)
        except Exception as exc:
            result = {"source_id": source_id, "title": title, "error": str(exc)}
        result = dict(result or {})
        result.setdefault("source_id", source_id)
        result.setdefault("title", title)
        summaries.append(result)
        on_progress({
            "stage": "finished",
            "index": index,
            "total": total,
            "source_id": source_id,
            "title": str(result.get("title", "") or title),
            "summary": result,
        })
    return manager._subscription_refresh_summary(summaries)
