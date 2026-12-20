"""Loopback HTTP proxy that lets the media player stream an Iwara file.

QMediaPlayer cannot attach an ``Authorization`` header, send the user's proxy
settings or re-sign an expired URL. The player therefore talks to
``http://127.0.0.1:<port>/s/<token>`` and this server forwards each Range
request upstream with the right headers.

An HLS playlist (a media server's transcoded stream) is read whole and every address in it,
resolved against the upstream one, is handed to the player as another proxy URL that fetches it
with the same headers: the player never sees an upstream address or the token that opens it.

In server mode (``app/server``) the browser cannot reach the server's
loopback, so ``publish_at("/media")`` makes ``register`` hand out
``/media/s/<token>`` instead and the web server answers those paths with
``open_upstream`` (same signing, renewal and relayed headers).
"""
from __future__ import annotations

import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import urljoin, urlsplit

from ...logging_setup import get_logger

logger = get_logger(__name__)

# Upstream headers that describe the byte range / body and must reach the player.
_RELAYED_HEADERS = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Last-Modified", "ETag")
_CHUNK = 64 * 1024
_PLAYLIST_TYPES = ("application/vnd.apple.mpegurl", "application/x-mpegurl", "audio/mpegurl", "audio/x-mpegurl")
_MAX_PLAYLIST = 8 * 1024 * 1024
_URI_ATTRIBUTE = re.compile(r'URI="([^"]*)"')


class StreamSource:
    """One streamable file: how to fetch it and how to refresh its URL."""

    def __init__(
        self,
        url: str,
        *,
        refresh: Callable[[], str] | None = None,
        headers: Callable[[], dict[str, str]] | None = None,
        proxies: Callable[[], dict[str, str] | None] | None = None,
        fetch: Callable | None = None,
        root: str = "",
        closed: Callable[[], None] | None = None,
    ):
        self.url = url
        self.closed = closed  # called (on a worker thread) once the player lets it go
        self.refresh = refresh
        self.headers = headers or (lambda: {})
        self.proxies = proxies or (lambda: None)
        self.fetch = fetch
        self.root = root  # the token of the playlist this address came from ("" for a registered source)
        self._lock = threading.Lock()

    def renew(self, failed_url: str) -> str:
        """Fresh URL after a 401/403/410; only one caller refreshes at a time."""
        with self._lock:
            if self.url != failed_url or self.refresh is None:
                return self.url
            self.url = self.refresh() or self.url
            return self.url


class StreamProxy:
    def __init__(self, session_factory: Callable[[], Any]):
        self._session_factory = session_factory
        self._sources: dict[str, StreamSource] = {}
        self._children: dict[str, dict[str, str]] = {}  # a playlist's token -> {upstream address: its token}
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._public_base = ""

    def publish_at(self, base: str) -> None:
        """Hand out ``<base>/s/<token>`` (served by the web server) instead of loopback URLs."""
        self._public_base = base.rstrip("/")

    @property
    def session_factory(self) -> Callable[[], Any]:
        return self._session_factory

    # ── lifecycle ────────────────────────────────────────────────────────────

    def start(self) -> int:
        with self._lock:
            if self._server is None:
                proxy = self

                class Handler(_Handler):
                    owner = proxy

                server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
                server.daemon_threads = True
                self._server = server
                self._thread = threading.Thread(
                    target=server.serve_forever, name="iwara-stream-proxy", daemon=True
                )
                self._thread.start()
            return self._server.server_address[1]

    def stop(self) -> None:
        with self._lock:
            server, self._server = self._server, None
            self._sources.clear()
        if server is not None:
            server.shutdown()
            server.server_close()

    # ── sources ──────────────────────────────────────────────────────────────

    def register(self, source: StreamSource) -> str:
        """Add ``source`` and return the loopback URL (or the web server's path) to hand to the player."""
        token = secrets.token_urlsafe(16)
        with self._lock:
            self._sources[token] = source
        return self._url(token)

    def _url(self, token: str) -> str:
        if self._public_base:
            return f"{self._public_base}/s/{token}"
        port = self.start()
        return f"http://127.0.0.1:{port}/s/{token}"

    def register_child(self, parent: StreamSource, url: str) -> str:
        """An address inside ``parent``'s playlist, fetched as ``parent`` is (one URL per address)."""
        with self._lock:
            parent_token = next((token for token, source in self._sources.items() if source is parent), "")
            root = parent.root or parent_token
            children = self._children.setdefault(root, {})
            token = children.get(url)
            if token is None or token not in self._sources:
                token = secrets.token_urlsafe(16)
                children[url] = token
                # The parent's headers (which may carry an account's token) go only to its own origin.
                # Its fetch stays: a source's fetch signs only its own server and keeps its rules
                # (https only elsewhere, the site still on) for any address.
                same = _origin(url) == _origin(parent.url)
                self._sources[token] = StreamSource(url, headers=parent.headers if same else None,
                                                    proxies=parent.proxies, fetch=parent.fetch, root=root)
        return self._url(token)

    def unregister(self, url: str) -> None:
        """Drop the source behind one URL that ``register`` returned (and what its playlists named)."""
        token = str(url or "").rsplit("/s/", 1)[-1].split("?", 1)[0]
        with self._lock:
            source = self._sources.pop(token, None)
            for child in self._children.pop(token, {}).values():
                self._sources.pop(child, None)
        if source is not None and source.closed is not None:
            threading.Thread(target=_quietly, args=(source.closed,), name="stream-closed", daemon=True).start()

    def unregister_all(self) -> None:
        with self._lock:
            self._sources.clear()
            self._children.clear()

    def source_for(self, path: str) -> StreamSource | None:
        prefix = "/s/"
        if not path.startswith(prefix):
            return None
        with self._lock:
            return self._sources.get(path[len(prefix):].split("?", 1)[0])


def _origin(url: str) -> tuple[str, str, int | None]:
    parts = urlsplit(str(url or ""))
    try:
        port = parts.port or {"http": 80, "https": 443}.get(parts.scheme.lower())
    except ValueError:
        port = None
    return parts.scheme.lower(), (parts.hostname or "").lower(), port


class _Handler(BaseHTTPRequestHandler):
    owner: StreamProxy
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002 - silence default stderr logging
        logger.debug("proxy: " + format, *args)

    def do_HEAD(self):
        self._serve(head_only=True)

    def do_GET(self):
        self._serve(head_only=False)

    def _serve(self, *, head_only: bool) -> None:
        source = self.owner.source_for(self.path)
        if source is None:
            self.send_error(404)
            return
        range_header = self.headers.get("Range")
        session = self.owner._session_factory()
        response = None
        try:
            response = open_upstream(session, source, range_header, head_only)
            if not head_only and range_header and response.status_code == 206 and is_playlist(response, source.url):
                # A playlist is rewritten whole: read it again without the player's range.
                response.close()
                response = open_upstream(session, source, None, head_only)
            if not head_only and response.status_code == 200 and is_playlist(response, source.url):
                body = rewrite_playlist(read_playlist(response), str(getattr(response, "url", "") or source.url),
                                        lambda address: self.owner.register_child(source, address))
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.apple.mpegurl")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_response(response.status_code)
            for name, value in relayed_headers(response):
                self.send_header(name, value)
            self.send_header("Connection", "close")
            self.end_headers()
            if head_only or response.status_code in (204, 304):
                return
            for chunk in response.iter_content(chunk_size=_CHUNK):
                if chunk:
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # the player closed the connection (seek / stop)
        except Exception:
            logger.warning("Stream proxy failed", exc_info=True)
            try:
                self.send_error(502)
            except Exception:
                pass
        finally:
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass
            self.close_connection = True


def _quietly(function: Callable[[], None]) -> None:
    try:
        function()
    except Exception:
        logger.debug("Closing a stream upstream failed", exc_info=True)


def is_playlist(response, url: str) -> bool:
    content_type = str(response.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
    return content_type in _PLAYLIST_TYPES or urlsplit(str(url or "")).path.lower().endswith(".m3u8")


def read_playlist(response) -> str:
    data = b""
    for chunk in response.iter_content(chunk_size=_CHUNK):
        data += chunk
        if len(data) > _MAX_PLAYLIST:
            raise ValueError("playlist too large")
    return data.decode("utf-8", "replace")


def rewrite_playlist(text: str, base: str, register: Callable[[str], str]) -> str:
    """Every address in an HLS playlist (its lines and ``URI="…"`` attributes) as a proxy URL."""
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            lines.append(line)
        elif stripped.startswith("#"):
            lines.append(_URI_ATTRIBUTE.sub(lambda m: f'URI="{register(urljoin(base, m.group(1)))}"', line)
                         if 'URI="' in line else line)
        else:
            lines.append(register(urljoin(base, stripped)))
    return "\n".join(lines) + "\n"


def relayed_headers(response) -> list[tuple[str, str]]:
    """The upstream headers that describe the body and must reach the player."""
    return [(name, value) for name in _RELAYED_HEADERS if (value := response.headers.get(name)) is not None]


def open_upstream(session, source: StreamSource, range_header: str | None, head_only: bool):
    """Fetch ``source`` (one Range) upstream, renewing its URL once after a 401/403/410.

    Returns a streaming ``requests`` response the caller must close.
    """
    url = source.url
    response = _fetch(session, source, url, range_header, head_only)
    if response.status_code in (401, 403, 410):
        renewed = source.renew(url)
        if renewed != url:
            response.close()
            response = _fetch(session, source, renewed, range_header, head_only)
    return response


def _fetch(session, source: StreamSource, url: str, range_header: str | None, head_only: bool):
    headers = dict(source.headers())
    if range_header:
        headers["Range"] = range_header
    # Upstream HEAD is often rejected by signed URLs; ask for one byte.
    if head_only and not range_header:
        headers["Range"] = "bytes=0-0"
    if source.fetch:
        response = source.fetch(url, headers=headers, timeout=30, proxies=source.proxies())
    else:
        response = session.get(url, headers=headers, stream=True, timeout=30, proxies=source.proxies())
    if head_only and not range_header and response.status_code == 206:
        # Report the full resource like a real HEAD would.
        total = str(response.headers.get("Content-Range", "")).rsplit("/", 1)[-1]
        if total.isdigit():
            response.headers["Content-Length"] = total
            response.headers.pop("Content-Range", None)
            response.status_code = 200
    return response
