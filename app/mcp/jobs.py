"""Long work an agent starts and then follows: refreshes, scans, repairs.

A tool waits a little for its job, so short ones answer at once; the others
return a job ID for ``get_job`` / ``cancel_job``.
"""
from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from contextvars import copy_context
from typing import Any

from ..core.cancellation import CancelToken, cancel_scope
from ..core.diagnostics import redact
from ..logging_setup import get_logger
from .schema import ToolError

logger = get_logger(__name__)

RUNNING, DONE, FAILED, CANCELLED = "running", "done", "failed", "cancelled"
MAX_WAIT = 25  # seconds one request may wait: below what proxies and clients allow
MAX_RUNNING = 6
KEPT = 40


class Job:
    def __init__(self, kind: str, key: str):
        self.id = f"job-{uuid.uuid4().hex[:8]}"
        self.kind = kind
        self.key = key
        self.token = CancelToken()
        self.state = RUNNING
        self.done = self.total = 0
        self.note = ""
        self.result: Any = None
        self.error = ""
        self.started = time.time()
        self.finished = 0.0
        self._over = threading.Event()
        self.thread: threading.Thread | None = None

    def progress(self, done: int, total: int, note: str = "") -> None:
        self.done, self.total = int(done), int(total)
        if note:
            self.note = note

    def should_stop(self) -> bool:
        return self.token.cancelled

    def wait(self, seconds: float) -> bool:
        return self._over.wait(max(0.0, min(float(seconds), MAX_WAIT)))

    def describe(self) -> dict[str, Any]:
        out: dict[str, Any] = {"job_id": self.id, "kind": self.kind, "state": self.state,
                               "seconds": round((self.finished or time.time()) - self.started, 1)}
        if self.total:
            out["progress"] = {"done": self.done, "total": self.total}
        if self.note and self.state == RUNNING:
            out["note"] = self.note
        if self.state == RUNNING:
            out["next"] = f"Still running. Call get_job with job_id={self.id} (it waits for you)."
            if self.token.cancelled:
                out["next"] = "Stopping."
        if self.error:
            out["error"] = self.error
        if self.result is not None:
            out["result"] = self.result
        return out


_lock = threading.Lock()
_jobs: dict[str, Job] = {}


def start(kind: str, work: Callable[[Job], Any], *, key: str = "") -> Job:
    """Run ``work(job)`` on its own thread.  Two jobs with one ``key`` never run together."""
    with _lock:
        running = [job for job in _jobs.values() if job.state == RUNNING]
        same = next((job for job in running if key and job.key == key), None)
        if same is not None:
            raise ToolError(f"This is already running as {same.id} ({same.kind}). Follow it with get_job, or cancel_job.")
        if len(running) >= MAX_RUNNING:
            raise ToolError("Too many jobs are running: " + ", ".join(f"{job.id} ({job.kind})" for job in running))
        job = Job(kind, key)
        _jobs[job.id] = job
        for old in [j for j in _jobs.values() if j.state != RUNNING][:-KEPT]:
            del _jobs[old.id]

    def run() -> None:
        state = DONE
        try:
            with cancel_scope(job.token):
                job.result = work(job)
            if job.token.cancelled:
                state = CANCELLED
        except ToolError as exc:
            state, job.error = FAILED, str(exc)
        except Exception as exc:
            state = CANCELLED if job.token.cancelled else FAILED
            if state == FAILED:
                logger.exception("MCP job %s failed", kind)
                job.error = redact(f"{type(exc).__name__}: {exc}")
        finally:
            job.finished = time.time()
            job.state = state
            job._over.set()

    job.thread = threading.Thread(target=copy_context().run, args=(run,), name=f"mcp-{kind}", daemon=True)
    job.thread.start()
    return job


def run(kind: str, work: Callable[[Job], Any], *, wait: float, key: str = "") -> dict[str, Any]:
    """Start a job and wait up to ``wait`` seconds for it: its result, or how far it is."""
    job = start(kind, work, key=key)
    job.wait(wait)
    return job.describe()


def get(job_id: str) -> Job:
    with _lock:
        job = _jobs.get(str(job_id or "").strip())
    if job is None:
        raise ToolError("No such job. Jobs are forgotten when the app restarts; get_status lists the current ones.")
    return job


def running() -> list[Job]:
    with _lock:
        return [job for job in _jobs.values() if job.state == RUNNING]


def stop_all(timeout: float = 5.0) -> None:
    """The app closes: ask every job to stop and give them a moment to finish the file at hand."""
    jobs = running()
    for job in jobs:
        job.token.cancel("closing")
    deadline = time.monotonic() + timeout
    for job in jobs:
        job._over.wait(max(0.0, deadline - time.monotonic()))
