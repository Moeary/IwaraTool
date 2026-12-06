"""``/media`` (files and streams for the browser) and ``/relay`` (the WebAssembly page's API relay).

``/media/f/<token>/<name>``  a server file the app handed out (``core/playback/web_media.py``),
                             with Range requests; ``?download=1`` saves it instead of showing it.
``/media/s/<token>``         an Iwara video through the stream proxy (signing, account token,
                             renewal of expired links, the app's proxy settings).
``/relay/<host>/<path>``     only with ``IWARATOOL_WEB_RELAY_KEY``: forwards a request to an Iwara
                             host for the WebAssembly page, which the API's CORS rules would
                             otherwise refuse (it answers only ``https://www.iwara.tv``).  The key
                             comes as ``X-Relay-Key`` or ``?relay_key=`` (pictures cannot send
                             headers).  Same protocol as ``scripts/relay/cloudflare-worker.js``.
"""
from __future__ import annotations

import hmac
import threading
from urllib.parse import urlencode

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
RELAY_KEY_HEADER = "x-relay-key"
RELAY_KEY_PARAM = "relay_key"
RELAY_SUFFIXES = (".iwara.tv", ".iwara.ai", "oreno3d.com")
# Request headers the relay passes on; the browser may not set Origin / Referer / User-Agent itself.
# Not Accept: Cloudflare challenges the API's requests that accept only "*/*" (a browser's fetch default).
RELAY_REQUEST_HEADERS = ("authorization", "x-version", "x-site", "content-type", "range", "accept-language")
RELAY_RESPONSE_HEADERS = ("content-type", "content-range", "accept-ranges", "content-length", "cache-control",
                          "last-modified", "etag")
RELAY_ALLOW_HEADERS = "authorization, x-version, x-site, content-type, accept, range, x-relay-key"


async def serve_file(request: Request) -> Response:
    path = web_media.resolve(request.path_params["token"])
    if path is None:
        return Response("Not found", status_code=404)
    if not await run_in_threadpool(path.is_file):
        return Response("Gone", status_code=410)
    disposition = "attachment" if request.query_params.get("download") == "1" else "inline"
    return FileResponse(path, filename=path.name, content_disposition_type=disposition,
                        headers={"Cache-Control": "private, max-age=3600"})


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
    headers = dict(relayed_headers(upstream))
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
    host = host.lower()
    return any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in RELAY_SUFFIXES)


def _site_origin(headers) -> str:
    site = (headers.get("x-site") or "www.iwara.tv").strip().lower()
    return f"https://{site}" if relay_host_allowed(site) else "https://www.iwara.tv"


class Relay:
    def __init__(self, key: str, origins: tuple[str, ...] = ()):
        self.key = key
        self.origins = origins

    def _cors(self, request: Request) -> dict[str, str]:
        origin = request.headers.get("origin", "")
        if not origin:
            return {}
        if "*" not in self.origins and self.origins and origin.rstrip("/") not in self.origins:
            return {}
        return {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": RELAY_ALLOW_HEADERS,
            "Access-Control-Expose-Headers": ", ".join(RELAY_RESPONSE_HEADERS),
            "Access-Control-Max-Age": "86400",
            "Vary": "Origin",
        }

    def _authorized(self, request: Request) -> bool:
        given = request.headers.get(RELAY_KEY_HEADER) or request.query_params.get(RELAY_KEY_PARAM) or ""
        return bool(self.key) and hmac.compare_digest(given.encode(), self.key.encode())

    async def handle(self, request: Request) -> Response:
        cors = self._cors(request)
        if request.method == "OPTIONS":
            return Response(status_code=204, headers=cors)
        if not self._authorized(request):
            return Response("Relay key required", status_code=401, headers=cors)
        host = request.path_params["host"]
        if not relay_host_allowed(host):
            return Response("Host not allowed", status_code=403, headers=cors)
        query = [(k, v) for k, v in request.query_params.multi_items() if k != RELAY_KEY_PARAM]
        url = f"https://{host}/{request.path_params['path']}" + (f"?{urlencode(query)}" if query else "")
        headers = {k: v for k, v in request.headers.items() if k.lower() in RELAY_REQUEST_HEADERS}
        origin = _site_origin(request.headers)
        headers.update({"Origin": origin, "Referer": origin + "/"})
        body = await request.body()

        def forward():
            session = _relay_session()
            return session.request(request.method, url, headers=headers, data=body or None, timeout=30,
                                   allow_redirects=True)

        try:
            upstream = await run_in_threadpool(forward)
        except Exception:
            logger.warning("Relay to %s failed", host, exc_info=True)
            return Response("Upstream failed", status_code=502, headers=cors)
        out = {k: v for k, v in upstream.headers.items() if k.lower() in RELAY_RESPONSE_HEADERS and k.lower() != "content-length"}
        return Response(upstream.content, status_code=upstream.status_code, headers={**out, **cors})


def routes(prefix: str, relay: Relay | None) -> list[Route]:
    items = [
        Route(f"{prefix}/f/{{token}}/{{name:path}}", serve_file, methods=["GET", "HEAD"]),
        Route(f"{prefix}/s/{{token}}", serve_stream, methods=["GET", "HEAD"]),
    ]
    if relay is not None:
        items.append(Route("/relay/{host}/{path:path}", relay.handle, methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"]))
    return items
