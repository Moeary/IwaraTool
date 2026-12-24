"""The server-mode ASGI app and its uvicorn server.

Layout of the app ``build`` returns::

    AuthMiddleware                 sign-in page, cookie check (http and WebSocket)
      FastAPI (Flet's lifespan)    starts / stops the app's services once
        /api/v1/…                  server.api: paired apps (downloads and the library on this server)
        /media/…, /relay/…         server.media
        /mcp                       server.mcp: AI agents, by a token of their own (off by default)
        /                          Flet: the web client, /ws, uploads

The services (download queue, background refreshes, the cached sign-in) start
with the server, not with a tab: a tab that closes leaves downloads running.
"""
from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from starlette.routing import Route

from .. import bootstrap
from ..logging_setup import get_logger
from . import api as api_routes
from . import auth, devices, mcp, media, page
from .settings import ServerSettings

logger = get_logger(__name__)

SESSION_TIMEOUT = 600  # seconds a closed tab's session is kept for it to reconnect
HEALTH_PATH = "/healthz"  # Docker's health check (no password)


async def _health(_request):
    from starlette.responses import PlainTextResponse

    return PlainTextResponse("ok")


async def _start_services() -> None:
    from ..core import account, backdrop_pictures
    from ..core.download.manager import download_manager

    await asyncio.to_thread(bootstrap.prepare, frontend="web")
    try:
        await asyncio.to_thread(backdrop_pictures.forget_left_over)
    except Exception:
        logger.exception("Clearing the pictures browsers left failed")
    await asyncio.to_thread(bootstrap.start_services)
    try:
        await asyncio.to_thread(account.restore_login, download_manager)
    except Exception:
        logger.exception("Signing in at start-up failed")


async def _stop_services() -> None:
    if devices.current() is not None:
        devices.current().flush()  # when each device was last seen
    from ..mcp import jobs

    await asyncio.to_thread(jobs.stop_all)
    try:
        await asyncio.to_thread(bootstrap.stop, wait=True)
    except Exception:
        logger.exception("Shutdown did not finish cleanly")


def build(main: Callable[[Any], Any], settings: ServerSettings) -> Any:
    """The ASGI app serving ``main`` (one call per browser tab)."""
    import flet_web
    import flet_web.fastapi as flet_fastapi

    from ..core.playback import preview_stream, web_media
    from ..paths import app_data_dir
    from ..ui.platform.capabilities import HOST_SERVER, HOST_VARIABLE

    os.environ[HOST_VARIABLE] = HOST_SERVER
    secret = auth.load_secret(app_data_dir())
    web_media.enable(secret)
    preview_stream.get_proxy().publish_at(web_media.prefix())

    api = flet_fastapi.FastAPI(on_startup=[_start_services], on_shutdown=[_stop_services],
                               docs_url=None, redoc_url=None, openapi_url=None)
    api.router.routes.append(Route(HEALTH_PATH, _health, methods=["GET", "HEAD"]))
    authenticator = auth.Authenticator(settings.password, secret) if settings.password else None
    if authenticator is not None:
        authenticator.devices = devices.Devices(app_data_dir() / devices.FILE_NAME, authenticator.devices_key())
        devices.use(authenticator.devices)
    throttle = auth.Throttle()
    for route in [*api_routes.routes(authenticator, throttle), *media.routes(web_media.prefix()), *mcp.routes()]:
        api.router.routes.append(route)
    api.mount("/", flet_fastapi.app(
        main,
        assets_dir=str(page.assets(Path(flet_web.get_package_web_dir()))),
        session_timeout_seconds=int(os.environ.get("FLET_SESSION_TIMEOUT", "") or SESSION_TIMEOUT),
    ))
    from ..core.remote.protocol import API_PREFIX
    from ..mcp.access import ENDPOINT

    return auth.AuthMiddleware(
        api, authenticator, open_prefixes=("/favicon.png", HEALTH_PATH), open_paths=(f"{API_PREFIX}/pair",),
        token_prefixes=(API_PREFIX + "/", web_media.prefix() + "/", media.RELAY_PREFIX + "/"),
        allowed_origins=settings.allowed_origins, throttle=throttle, own_paths=(ENDPOINT,))


def serve(main: Callable[[Any], Any], settings: ServerSettings) -> None:
    import uvicorn

    problem = settings.problem()
    if problem:
        raise SystemExit(problem)
    app = build(main, settings)
    shown = "localhost" if settings.host in ("0.0.0.0", "::", "") else settings.host
    print(f"IwaraTool web: http://{shown}:{settings.port}"
          + ("" if settings.auth_required else "  (no password)"), flush=True)
    uvicorn.run(app, host=settings.host, port=settings.port, proxy_headers=True,
                log_level=os.environ.get("IWARATOOL_WEB_LOG_LEVEL", "warning").lower(),
                forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1"),
                ws_max_size=64 * 1024 * 1024, timeout_graceful_shutdown=20)
