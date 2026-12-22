"""The desktop app's MCP address: ``http://127.0.0.1:<port>/mcp``, for programs on this computer only.

The packaged app has no web framework, so this is the standard library's
server.  A web page cannot use it either: requests naming another host
(DNS rebinding) or sent by a page of another site are refused, before the
token is looked at.
"""
from __future__ import annotations

import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from ..config import app_config
from ..i18n import tr
from ..logging_setup import get_logger
from . import access, jobs

logger = get_logger(__name__)

HOST = "127.0.0.1"
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
IDLE_SECONDS = 60


def _local(value: str) -> bool:
    try:
        return (urlsplit(value if "://" in value else f"//{value}").hostname or "") in LOOPBACK
    except ValueError:
        return False


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "IwaraTool"
    sys_version = ""
    timeout = IDLE_SECONDS

    def _answer(self) -> None:
        from . import protocol  # with every tool: only once an agent calls

        headers = {name.lower(): value for name, value in self.headers.items()}
        if not _local(headers.get("host", "")) or (headers.get("origin") and not _local(headers["origin"])):
            return self._send(protocol.Response(403))
        if self.path.split("?")[0].rstrip("/") != access.ENDPOINT:
            return self._send(protocol.Response(404))
        try:
            length = int(headers.get("content-length", "0") or 0)
        except ValueError:
            length = -1
        if "transfer-encoding" in headers or not 0 <= length <= protocol.MAX_BODY:
            return self._send(protocol.Response(411 if "transfer-encoding" in headers else 413))
        body = self.rfile.read(length)
        try:
            answer = protocol.handle(self.command, headers, body)
        except Exception:
            logger.exception("Answering an MCP request failed")
            answer = protocol.Response(500)
        self._send(answer, keep=True)

    do_POST = do_GET = do_DELETE = do_PUT = do_HEAD = do_OPTIONS = _answer

    def _send(self, answer, *, keep: bool = False) -> None:
        self.send_response(answer.status)
        for name, value in answer.headers.items():
            self.send_header(name, value)
        if answer.status != 204:
            self.send_header("Content-Length", str(len(answer.body)))
        if not keep:  # the body was not read: the connection cannot carry another request
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if answer.body and self.command != "HEAD":
            self.wfile.write(answer.body)

    def log_message(self, *_args) -> None:
        return None  # tool calls are logged by name (tools.call); never request lines


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let another program take the same port.
    allow_reuse_address = sys.platform != "win32"

    def handle_error(self, _request, _client) -> None:
        logger.debug("An MCP connection broke off", exc_info=True)


_lock = threading.Lock()
_server: _Server | None = None
_error = ""


def url() -> str:
    return f"http://{HOST}:{app_config.mcp_port}{access.ENDPOINT}"


def running() -> bool:
    return _server is not None


def error() -> str:
    return _error


def _close() -> None:
    global _server
    server, _server = _server, None
    if server is not None:
        server.shutdown()
        server.server_close()


def sync() -> bool:
    """Listen, or stop listening, as Settings say; False when it should but cannot (``error()`` says why)."""
    global _server, _error
    with _lock:
        wanted = access.enabled()
        port = app_config.mcp_port
        _error = ""
        if _server is not None and wanted and _server.server_address[1] == port:
            return True
        _close()
        if not wanted:
            return True
        try:
            access.token()
        except OSError as exc:
            _error = tr("The data folder cannot be written to.", "无法写入数据目录。", "データフォルダーに書き込めません。")
            logger.warning("The MCP token could not be saved: %s", exc)
            return False
        try:
            server = _Server((HOST, port), _Handler)
        except OSError as exc:
            _error = tr(f"Port {port} is in use by another program. Choose another one.",
                        f"端口 {port} 已被其他程序占用，请换一个。",
                        f"ポート {port} は他のプログラムが使用中です。別のポートを選んでください。")
            logger.warning("The MCP server could not listen on port %s: %s", port, exc)
            return False
        threading.Thread(target=server.serve_forever, name="mcp-server", daemon=True).start()
        _server = server
        logger.info("MCP server listening on %s:%s", HOST, port)
        return True


def stop() -> None:
    """The app closes."""
    with _lock:
        _close()
    jobs.stop_all()
