"""Shared task-state constants for DownloadManager mixins."""
from __future__ import annotations

from ..models import TaskStatus


ACTIVE_STATUSES = frozenset(
    {
        TaskStatus.RESOLVING,
        TaskStatus.QUEUED_DOWNLOAD,
        TaskStatus.DOWNLOADING,
        TaskStatus.CANCELLING,
    }
)
TERMINAL_STATUSES = frozenset(
    {
        TaskStatus.COMPLETED,
        TaskStatus.SKIPPED,
        TaskStatus.FAILED,
        TaskStatus.CANCELLED,
    }
)
PRUNABLE_TERMINAL_STATUSES = frozenset(
    {
        TaskStatus.COMPLETED,
        TaskStatus.SKIPPED,
        TaskStatus.FAILED,
    }
)
STALL_WATCH_STATUSES = frozenset(
    {
        TaskStatus.RESOLVING,
        TaskStatus.QUEUED_DOWNLOAD,
        TaskStatus.DOWNLOADING,
    }
)

LIVE_TERMINAL_KEEP_LIMIT = 100
EXISTING_FILE_INDEX_TTL_SECONDS = 60
STALL_WATCHDOG_INTERVAL_SECONDS = 1.0
CANCEL_ORIGIN_AUTO_STALL = "auto_stall"
# Idle-cancelled, but aria2 did not confirm it stopped: only a manual restore.
CANCEL_ORIGIN_AUTO_STALL_UNCONFIRMED = "auto_stall_unconfirmed"
AUTO_STALL_ORIGINS = frozenset({CANCEL_ORIGIN_AUTO_STALL, CANCEL_ORIGIN_AUTO_STALL_UNCONFIRMED})
# Automatic restores of one idle-cancelled task before it waits for the user.
STALL_AUTO_RESTORE_LIMIT = 10
# Retrying a failure at once (``auto_retry_failed_immediately``) waits this
# long after the failure, by attempt (the last value repeats), so a dropped
# connection gets a moment to come back before an attempt is used up.
AUTO_RETRY_BACKOFF_SECONDS = (10.0, 30.0, 60.0)
CANCEL_ORIGIN_MANUAL = "manual"
CANCEL_ORIGIN_SHUTDOWN = "shutdown"
