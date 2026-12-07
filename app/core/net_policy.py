"""Shared request policy for Iwara API sessions.

Adds three things the bare cloudscraper session lacks:

* a minimum interval between requests to the same host (cheap rate limiting),
* exponential back-off retries for transient failures,
* ``Retry-After`` handling for HTTP 429/503,
* a shared pause after HTTP 429: every request to that host waits, longer
  after each 429 in a row, instead of each thread retrying on its own, and
* cancellation: a request whose ``CancelToken`` was cancelled, or made from
  a QThread whose interruption was requested (a page closing, the app
  exiting), gives up before its next attempt, and its back-off wait ends
  early, instead of sleeping on.

Streaming downloads are deliberately not routed through here.
"""
from __future__ import annotations

import threading
import time
from email.utils import parsedate_to_datetime
from typing import Any, Callable
from urllib.parse import urlparse

from ..logging_setup import get_logger
from .cancellation import token_cancelled

logger = get_logger(__name__)

RETRY_STATUSES = frozenset({429, 502, 503, 504})
MAX_RETRY_AFTER_SECONDS = 30.0
BASE_BACKOFF_SECONDS = 1.0
MAX_HOST_PAUSE_SECONDS = 60.0  # the doubling pause after 429s in a row stops growing here
# A 429's Retry-After may pause the host longer, up to this: well inside a NAS call's time limit
# (core/remote/client.CALL_TIMEOUT), with room for the retries and the work itself.
MAX_HOST_RETRY_AFTER_SECONDS = 120.0
RATE_LIMITED_INTERVAL_SECONDS = 0.5  # spacing per host after a 429 until it answers normally again
CANCEL_POLL_SECONDS = 0.1


class RequestCancelled(Exception):
    """The thread making the request was asked to stop."""


def cancellation_requested() -> bool:
    """Whether the current work was asked to stop.

    True when the context's ``CancelToken`` (see ``cancellation.cancel_scope``)
    was cancelled.
    """
    return token_cancelled()


def _raise_if_cancelled(method: str, host: str) -> None:
    if cancellation_requested():
        raise RequestCancelled(f"{method} {host} cancelled")


def cancellable_sleep(seconds: float) -> None:
    """``time.sleep`` that returns early (raising) once the thread is asked to stop."""
    deadline = time.monotonic() + max(0.0, float(seconds))
    while True:
        if cancellation_requested():
            raise RequestCancelled("wait cancelled")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(CANCEL_POLL_SECONDS, remaining))


def parse_retry_after(value: Any, now: float | None = None) -> float | None:
    """Seconds to wait from a ``Retry-After`` header (delta or HTTP date)."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    current = time.time() if now is None else now
    return max(0.0, when.timestamp() - current)


def backoff_delay(attempt: int, retry_after: float | None = None) -> float:
    """Delay before retry number ``attempt`` (1-based), capped."""
    if retry_after is not None:
        return min(retry_after, MAX_RETRY_AFTER_SECONDS)
    return min(BASE_BACKOFF_SECONDS * (2 ** (attempt - 1)), MAX_RETRY_AFTER_SECONDS)


class HostThrottle:
    """Spacing between requests per host, and a pause every request to a host waits out
    after it answered 429 (thread-safe)."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._next_slot: dict[str, float] = {}
        self._paused_until: dict[str, float] = {}
        self._strikes: dict[str, int] = {}

    def wait(self, host: str, min_interval: float, sleep: Callable[[float], None] | None = None) -> float:
        """Block until ``host`` may be hit again; returns the time slept.

        A pause that starts while this request waits for its turn (another thread's 429) is
        waited out too: the turn is taken again after it."""
        if not host:
            return 0.0
        total = 0.0
        while True:
            with self._lock:
                now = self._clock()
                paused = self._paused_until.get(host, 0.0)
                spacing = min_interval
                if self._strikes.get(host):
                    # Leaving a pause one by one, so the threads that waited do not all ask at once.
                    spacing = max(spacing, RATE_LIMITED_INTERVAL_SECONDS)
                if spacing <= 0 and paused <= now:
                    return total
                slot = max(now, paused, self._next_slot.get(host, 0.0))
                self._next_slot[host] = slot + max(0.0, spacing)
            delay = slot - now
            if delay > 0:
                (sleep or self._sleep)(delay)
                total += delay
            with self._lock:
                if self._paused_until.get(host, 0.0) <= max(slot, self._clock()):
                    return total

    def rate_limited(self, host: str, retry_after: float | None = None) -> float:
        """``host`` answered 429: pause every request to it, twice as long as the last time
        while the 429s keep coming (or as long as ``Retry-After`` asks); returns the pause."""
        with self._lock:
            now = self._clock()
            until = self._paused_until.get(host, 0.0)
            strikes = self._strikes.get(host, 0)
            if until <= now:
                # A 429 for a request sent during the pause (several threads at once) is not a new strike.
                strikes += 1
                self._strikes[host] = strikes
            pause = min(BASE_BACKOFF_SECONDS * (2 ** (max(strikes, 1) - 1)), MAX_HOST_PAUSE_SECONDS)
            if retry_after is not None:
                pause = max(pause, min(retry_after, MAX_HOST_RETRY_AFTER_SECONDS))
            self._paused_until[host] = max(until, now + pause)
            return self._paused_until[host] - now

    def answered(self, host: str) -> None:
        """``host`` answered without 429: the next 429 starts from a short pause again."""
        if self._strikes.get(host):
            with self._lock:
                self._strikes.pop(host, None)


_throttle = HostThrottle()


def install(
    session: Any,
    *,
    min_interval: Callable[[], float],
    max_retries: Callable[[], int],
    sleep: Callable[[float], None] = cancellable_sleep,
    throttle: HostThrottle | None = None,
) -> Any:
    """Wrap ``session.request`` (used by get/post/...) with the policy.

    ``min_interval`` (seconds) and ``max_retries`` are callables so settings
    changes apply without rebuilding the session.
    """
    original = getattr(session, "request", None)
    if not callable(original):
        return session
    gate = throttle or _throttle

    def request(method, url, *args, **kwargs):
        host = urlparse(str(url)).netloc.lower()
        retries = max(0, int(max_retries()))
        attempt = 0
        while True:
            _raise_if_cancelled(method, host)
            gate.wait(host, float(min_interval()), sleep)
            try:
                response = original(method, url, *args, **kwargs)
            except Exception as exc:
                if attempt >= retries or not _is_transient_error(exc) or cancellation_requested():
                    raise
                attempt += 1
                delay = backoff_delay(attempt)
                logger.warning(
                    "%s %s failed (%s); retry %d/%d in %.1fs",
                    method, host, exc.__class__.__name__, attempt, retries, delay,
                )
                sleep(delay)
                continue

            status = getattr(response, "status_code", 0)
            retry_after = parse_retry_after(
                getattr(response, "headers", {}).get("Retry-After")
            ) if status in RETRY_STATUSES else None
            if status == 429:
                # The pause holds every thread's next request to this host, this one's retry too.
                pause = gate.rate_limited(host, retry_after)
            else:
                gate.answered(host)
            if status not in RETRY_STATUSES or attempt >= retries or cancellation_requested():
                return response
            attempt += 1
            delay = pause if status == 429 else backoff_delay(attempt, retry_after)
            logger.warning(
                "%s %s -> HTTP %s; retry %d/%d in %.1fs",
                method, host, status, attempt, retries, delay,
            )
            try:
                response.close()
            except Exception:
                pass
            if status != 429:  # after a 429 the gate waits out the host's pause before the retry
                sleep(delay)

    session.request = request
    return session


def _is_transient_error(exc: Exception) -> bool:
    try:
        import requests

        return isinstance(
            exc,
            (requests.exceptions.ConnectionError, requests.exceptions.Timeout),
        ) and not isinstance(exc, requests.exceptions.SSLError)
    except Exception:  # pragma: no cover
        return False
