"""Make the desktop core run in Pyodide: no threads, network only through the relay.

``install()`` runs once before ``app`` modules are imported:

- ``ThreadPoolExecutor.submit`` runs the work in place and returns a finished
  future (``asyncio.to_thread`` already does so on Pyodide's event loop);
- ``threading.Timer`` waits on the event loop (``call_later``);
- other threads: daemon threads are the core's background loops (download
  watchdog, timed refreshes), which have nothing to do here and are not
  started; a non-daemon thread runs its target soon on the event loop;
- ``requests``: Iwara addresses go to the relay with its key, without the
  headers a browser refuses to set and without proxies.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import threading

from . import relay

logger = logging.getLogger("iwaratool.browser")

# Headers a browser sets itself (XMLHttpRequest / fetch refuse them).
FORBIDDEN_HEADERS = frozenset({
    "accept-charset", "accept-encoding", "access-control-request-headers", "access-control-request-method",
    "connection", "content-length", "cookie", "date", "dnt", "expect", "host", "keep-alive", "origin",
    "referer", "te", "trailer", "transfer-encoding", "upgrade", "user-agent", "via",
})

_installed = False


def _submit(self, fn, /, *args, **kwargs):
    future: concurrent.futures.Future = concurrent.futures.Future()
    if not future.set_running_or_notify_cancel():
        return future
    try:
        future.set_result(fn(*args, **kwargs))
    except BaseException as exc:  # noqa: BLE001 - handed to the future like a worker thread would
        future.set_exception(exc)
    return future


def _mark_finished(thread: threading.Thread) -> None:
    """``is_alive()`` False and ``join()`` returning at once."""
    thread._started.set()  # type: ignore[attr-defined]
    thread._is_stopped = True  # type: ignore[attr-defined]


def _loop():
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.get_event_loop()


def _timer_start(self) -> None:
    _mark_finished(self)
    handle = _loop().call_later(max(0.0, float(self.interval)), self.function, *self.args, **(self.kwargs or {}))
    self._iwara_handle = handle


def _timer_cancel(self) -> None:
    handle = getattr(self, "_iwara_handle", None)
    if handle is not None:
        handle.cancel()
    self.finished.set()


def _thread_start(self) -> None:
    _mark_finished(self)
    if self.daemon:
        logger.debug("Not starting background thread %s in the browser", self.name)
        return
    _loop().call_soon(self.run)


def _patch_threads() -> None:
    concurrent.futures.ThreadPoolExecutor.submit = _submit  # type: ignore[method-assign]
    threading.Timer.start = _timer_start  # type: ignore[method-assign]
    threading.Timer.cancel = _timer_cancel  # type: ignore[method-assign]
    threading.Thread.start = _thread_start  # type: ignore[method-assign]


def prepare_request(request) -> None:
    """Point a prepared ``requests`` request at the relay and drop what a browser refuses."""
    config = relay.current()
    relayed = relay.rewrite(request.url, config)
    if relayed != request.url:
        request.url = relayed
        if config.key:
            request.headers[relay.KEY_HEADER] = config.key
    for name in list(request.headers):
        if name.lower() in FORBIDDEN_HEADERS:
            del request.headers[name]


def _patch_requests() -> None:
    from requests.adapters import HTTPAdapter

    original = HTTPAdapter.send

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        prepare_request(request)
        return original(self, request, stream=stream, timeout=timeout, verify=verify, cert=cert, proxies=None)

    HTTPAdapter.send = send  # type: ignore[method-assign]


def install() -> None:
    global _installed
    if _installed:
        return
    _installed = True
    _patch_threads()
    _patch_requests()
