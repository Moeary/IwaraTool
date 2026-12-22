"""The state of the app at a glance, and the jobs agents started."""
from __future__ import annotations

from typing import Any

from ...config import app_config
from ...core import account
from ...core.models import TaskStatus
from ...core.remote import connection
from ...version import __version__
from .. import host, jobs
from ..registry import tool
from ..schema import number, text


def task_counts(tasks: list[Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for task in tasks:
        counts[task.status.value] = counts.get(task.status.value, 0) + 1
    return counts


def accounts_overview() -> list[dict[str, Any]]:
    manager = host.local_manager()
    iwara = {"site": "iwara", "signed_in": account.is_logged_in(manager),
             "saved_credentials": account.saved_credentials() is not None}
    others = host.accounts()
    return [iwara, *(others.describe() if others is not None else [])]


@tool("App status", """Version, accounts, the download queue in numbers, subscriptions, folders and running jobs.
      Call this first.""", read_only=True)
def get_status() -> dict[str, Any]:
    manager = host.local_manager()
    downloads = host.downloads_manager()
    tasks = downloads.get_tasks()
    sources = manager.subscriptions.list_sources()
    backend = connection.backend()
    return {
        "version": __version__,
        "accounts": accounts_overview(),
        "downloads": {
            "where": f"NAS ({backend.name or backend.url})" if backend and host.on_nas() else "this device",
            "folder": "" if host.on_nas() else app_config.download_dir,
            "tasks": task_counts(tasks),
            "active_speeds": [t.speed_str for t in tasks if t.status is TaskStatus.DOWNLOADING and t.speed_str],
        },
        "subscriptions": {"sources": len(sources), "auto_refresh": bool(app_config.subscription_auto_refresh_enabled)},
        "jobs": [job.describe() for job in jobs.running()],
        "bug_reports": "allowed" if app_config.mcp_issue_reports else "drafts only (the user has not allowed posting)",
    }


@tool("Follow a job", """How far a job is, or its result once it is over. It waits up to wait_seconds for the end,
      so call it again right away instead of pausing in between.""", read_only=True, required=("job_id",),
      job_id=text("The job_id a tool returned."),
      wait_seconds=number("Seconds to wait for the end.", high=jobs.MAX_WAIT, default=20))
def get_job(job_id: str, wait_seconds: int) -> dict[str, Any]:
    job = jobs.get(job_id)
    job.wait(wait_seconds)
    return job.describe()


@tool("Stop a job", "Ask a running job to stop. What it finished stays.", required=("job_id",),
      job_id=text("The job_id a tool returned."))
def cancel_job(job_id: str) -> dict[str, Any]:
    job = jobs.get(job_id)
    job.token.cancel("agent")
    job.wait(3)
    return job.describe()
