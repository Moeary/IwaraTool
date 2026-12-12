"""Shared queue and library indicators for video cards."""
from __future__ import annotations

from ...core.models import TaskStatus
from ...presentation.media.cards import CardView
from ...presentation.search.download_status import SearchDownloadStatus
from .status_badge import BadgeKind

_STATUS_BADGES = {
    SearchDownloadStatus.DOWNLOADED: BadgeKind.DOWNLOADED,
    SearchDownloadStatus.MOVED: BadgeKind.MOVED,
    SearchDownloadStatus.REMOTE: BadgeKind.REMOTE,
}
_QUEUED = {TaskStatus.QUEUED_META, TaskStatus.QUEUED_DOWNLOAD, TaskStatus.RESOLVING}


def card_badges(shell, cards: list[CardView], statuses: dict) -> dict[str, tuple[BadgeKind, str | None]]:
    """Download state per card: the queue first (downloading / queued), then the library."""

    tasks = {item.task.video_id: item.task for item in shell.tasks.items.values()}
    badges: dict[str, tuple[BadgeKind, str | None]] = {}
    for card in cards:
        if not card.history_id:
            continue
        task = tasks.get(card.history_id)
        if task is not None and task.status == TaskStatus.DOWNLOADING:
            badges[card.key] = (BadgeKind.DOWNLOADING, None)
        elif task is not None and task.status in _QUEUED:
            badges[card.key] = (BadgeKind.QUEUED, None)
        elif statuses.get(card.history_id) in _STATUS_BADGES:
            badges[card.key] = (_STATUS_BADGES[statuses[card.history_id]], None)
    return badges
