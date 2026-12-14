"""``/media`` (files and streams for the browser) and ``/relay`` (the WebAssembly page's API relay).

``/media/f/<token>/<name>``  a server file the app handed out (``core/playback/web_media.py``),
                             with Range requests; ``?download=1`` saves it instead of showing it.
``/media/s/<token>``         an Iwara video through the stream proxy (signing, account token,
                             renewal of expired links, the app's proxy settings).
``/relay/<host>/<path>``     forwards a request to an Iwara host for the WebAssembly page, which
                             the API's CORS rules would otherwise refuse (it answers only
                             ``https://www.iwara.tv``).  Like ``/api``, it needs a paired token
                             (``X-IwaraTool-Token`` or ``?iwaratool_token=``); the sign-in check
                             and the CORS headers come from ``auth.AuthMiddleware``.
"""
from __future__ import annotations

import re
import threading
from urllib.parse import urlencode, urljoin, urlsplit

from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, Response, StreamingResponse
from starlette.routing import Route

from ..core.playback import preview_stream, web_media
from ..core.playback.stream_proxy import open_upstream, relayed_headers
from ..logging_setup import get_logger

logger = get_logger(__name__)

_CHUNK = 64 * 1024
RELAY_DOMAINS = ("iwara.tv", "iwara.ai", "oreno3d.com")  # these and their subdomains
RELAY_MAX_REDIRECTS = 5
_HOST_NAME = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$")
# Request headers the relay passes on; the browser may not set Origin / Referer / User-Agent itself.
# Not Accept: Cloudflare challenges the API's requests that accept only "*/*" (a browser's fetch default).
RELAY_REQUEST_HEADERS = ("authorization", "x-version", "x-site", "content-type", "range", "accept-language")
RELAY_RESPONSE_HEADERS = ("content-type", "content-range", "accept-ranges", "content-length", "cache-control",
                          "last-modified", "etag", "retry-after")


async def serve_file(request: Request) -> Response:
    path = web_media.resolve(request.path_params["token"])
    if path is None:
        return Response("Not found", status_code=404)
    if not await run_in_threadpool(path.is_file):
        return Response("Gone", status_code=410)
    import mimetypes

    kind = (mimetypes.guess_type(path.name)[0] or "").lower()
    # A downloaded file is media or a download, never a page of this origin (a work may ship an
    # HTML or SVG file): anything else is served as bytes to save.
    media = kind.startswith(_INLINE_TYPES) and kind != "image/svg+xml"
    disposition = "attachment" if request.query_params.get("download") == "1" or not media else "inline"
    return FileResponse(path, filename=path.name, content_disposition_type=disposition,
                        media_type=kind if media else "application/octet-stream",
                        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "sandbox; default-src 'none'"})


async def serve_stream(request: Request) -> Response:
    proxy = preview_stream.get_proxy()
    source = proxy.source_for("/s/" + request.path_params["token"])
    if source is None:
        return Response("Not found", status_code=404)
    head = request.method == "HEAD"
    range_header = request.headers.get("range")

    def open_it():
        return open_upstream(proxy.session_factory(), source, range_header, head)

    try:
        upstream = await run_in_threadpool(open_it)
    except Exception:
        logger.warning("Streaming failed", exc_info=True)
        return Response("Upstream failed", status_code=502)
    headers = _isolated(dict(relayed_headers(upstream)))
    if head or upstream.status_code in (204, 304):
        upstream.close()
        return Response(status_code=upstream.status_code, headers=headers)

    def chunks():
        try:
            for chunk in upstream.iter_content(chunk_size=_CHUNK):
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    return StreamingResponse(chunks(), status_code=upstream.status_code, headers=headers,
                             background=BackgroundTask(upstream.close))


_INLINE_TYPES = ("audio/", "video/", "image/", "text/plain", "text/vtt", "application/octet-stream",
                 "application/vnd.apple.mpegurl", "application/x-mpegurl", "application/dash+xml")


def _isolated(headers: dict[str, str]) -> dict[str, str]:
    """A relayed body is media, never a page of this origin: an upstream that answers with HTML
    (or script) gets it served as plain bytes in a sandbox."""
    names = {name.lower(): name for name in headers}
    kind = str(headers.get(names.get("content-type", ""), "") or "").split(";", 1)[0].strip().lower()
    if not kind.startswith(_INLINE_TYPES) or kind in ("image/svg+xml",):
        headers.pop(names.get("content-type", "content-type"), None)
        headers["Content-Type"] = "application/octet-stream"
    headers["X-Content-Type-Options"] = "nosniff"
    headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return headers


# ── relay ──────────────────────────────────────────────────────────────────

_local = threading.local()


def _relay_session():
    session = getattr(_local, "session", None)
    if session is None:
        import cloudscraper

        session = _local.session = cloudscraper.create_scraper(
            browser={"browser": "chrome", "platform": "windows", "mobile": False})
    return session


def relay_host_allowed(host: str) -> bool:
    """A plain host name (no port, user or other URL parts) that is one of ``RELAY_DOMAINS`` or under one."""
    host = str(host or "").lower()
    if not _HOST_NAME.match(host):
        return False
    return any(host == domain or host.endswith("." + domain) for domain in RELAY_DOMAINS)


def _relay_url_allowed(url: str) -> bool:
    parts = urlsplit(url)
    return (parts.scheme == "https" and not parts.username and not parts.password and parts.port in (None, 443)
            and relay_host_allowed(parts.hostname or ""))


def _site_origin(headers) -> str:
    site = (headers.get("x-site") or "www.iwara.tv").strip().lower()
    return f"https://{site}" if relay_host_allowed(site) else "https://www.iwara.tv"


async def relay(request: Request) -> Response:
    from ..core.remote.protocol import TOKEN_PARAM

    host = request.path_params["host"]
    if not relay_host_allowed(host):
        return Response("Host not allowed", status_code=403)
    query = [(k, v) for k, v in request.query_params.multi_items() if k != TOKEN_PARAM]
    url = f"https://{host}/{request.path_params['path']}" + (f"?{urlencode(query)}" if query else "")
    headers = {k: v for k, v in request.headers.items() if k.lower() in RELAY_REQUEST_HEADERS}
    origin = _site_origin(request.headers)
    headers.update({"Origin": origin, "Referer": origin + "/"})
    body = await request.body()

    def forward():
        # Redirects are followed here, each hop checked, so the relay never reaches a host off the list.
        session, method, target, data = _relay_session(), request.method, url, body or None
        sent = dict(headers)
        for _hop in range(RELAY_MAX_REDIRECTS + 1):
            upstream = session.request(method, target, headers=sent, data=data, timeout=30, allow_redirects=False)
            location = upstream.headers.get("location") if upstream.is_redirect else None
            if not location:
                return upstream
            upstream.close()
            previous, target = target, urljoin(target, location)
            if not _relay_url_allowed(target):
                raise PermissionError(f"redirect to {urlsplit(target).hostname!r} refused")
            if urlsplit(target).hostname != urlsplit(previous).hostname:
                # The account token is for the host it was sent to (as requests does on its own redirects).
                sent = {k: v for k, v in sent.items() if k.lower() != "authorization"}
            # requests' rules: 302 / 303 turn anything but HEAD into GET, 301 only POST; 307 / 308 keep all.
            if (upstream.status_code in (302, 303) and method != "HEAD") or \
                    (upstream.status_code == 301 and method == "POST"):
                method, data = "GET", None
                sent = {k: v for k, v in sent.items() if k.lower() != "content-type"}
        raise PermissionError("too many redirects")

    try:
        upstream = await run_in_threadpool(forward)
    except PermissionError as exc:
        logger.warning("Relay to %s refused: %s", host, exc)
        return Response("Redirect not allowed", status_code=502)
    except Exception:
        logger.warning("Relay to %s failed", host, exc_info=True)
        return Response("Upstream failed", status_code=502)
    out = {k: v for k, v in upstream.headers.items()
           if k.lower() in RELAY_RESPONSE_HEADERS and k.lower() != "content-length"}
    return Response(upstream.content, status_code=upstream.status_code, headers=out)


RELAY_PREFIX = "/relay"


def routes(prefix: str) -> list[Route]:
    return [
        Route(f"{prefix}/f/{{token}}/{{name:path}}", serve_file, methods=["GET", "HEAD"]),
        Route(f"{prefix}/s/{{token}}", serve_stream, methods=["GET", "HEAD"]),
        Route(RELAY_PREFIX + "/{host}/{path:path}", relay, methods=["GET", "POST", "PUT", "DELETE"]),
    ]
