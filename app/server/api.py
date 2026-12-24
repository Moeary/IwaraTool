"""``/api/v1``: the JSON interface desktop, Android and WebAssembly clients use (``core/remote``).

``POST /api/v1/pair``   ``{"password", "device"}`` → ``{"token", "version", "name"}``; the
                        token signs the device in (header ``X-IwaraTool-Token`` or
                        ``?iwaratool_token=``) until it is removed from the paired
                        devices (``devices.py``) or the password changes.
``POST /api/v1/unpair`` the device leaves the paired list (disconnecting from the NAS).
``GET  /api/v1/info``   the server's version and name.
``POST /api/v1/call``   ``{"method", "args", "kwargs", "language"}`` → ``{"result"}``: one of
                        ``protocol.MANAGER_METHODS`` on the download manager, a history
                        lookup, or an extra call (the library snapshot, the rules).

Everything but ``pair`` needs the token or a signed-in browser (``auth.AuthMiddleware``).
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ..core import hanime1, providers
from ..core.remote import protocol
from ..logging_setup import get_logger

logger = get_logger(__name__)

API_TOKEN_AGE = 5 * 365 * 24 * 3600  # a paired device stays paired until removed or the password changes


def _manager():
    from ..core.download.manager import download_manager

    return download_manager


def library_snapshot() -> dict[str, Any]:
    """The library as the client's library page reads it, with addresses for its files."""
    from ..core.playback import web_media
    from ..presentation.history import snapshot

    records, states, tags, infos = snapshot.read(_manager())
    media: dict[str, str] = {}
    if web_media.enabled():
        for record in records:
            video_id = str(record.get("video_id", "") or "")
            path = str(record.get("file_path", "") or "")
            if path and states.get(video_id, ("", ""))[1] == "ok":
                media[path] = web_media.file_url(path)
            cover = str(record.get("thumbnail_path", "") or "")
            if cover:
                media[cover] = web_media.file_url(cover)
    return {"records": records, "states": states, "tags": tags, "infos": infos, "media": media}


def rules() -> dict[str, Any]:
    from ..core.rules import active_rule_id, rule_store

    return {"rules": rule_store.list_available(), "active": active_rule_id()}


def rule_payload(rule_id: str) -> dict[str, Any]:
    from ..core.rules import normalize_rule_payload, rule_store

    rule = rule_store.find(rule_id)
    return normalize_rule_payload(rule["payload"] if rule else None)


def _signed(path: str, download: bool = False) -> str:
    from ..core.playback import web_media

    return web_media.file_url(path, download=download) if path and web_media.enabled() and Path(path).is_file() else ""


def downloaded_media(video_id: str) -> str:
    """The address of a recorded video's file, else of its finished temporary copy; '' when there is none."""
    manager = _manager()
    record = manager.history.get_record(video_id) or {}
    found = _signed(str(record.get("file_path", "") or ""))
    return found or _signed(manager.temporary_copy_path(str(video_id or "")))


def download_states(video_ids: list) -> dict[str, dict[str, str]]:
    """What this server has of each video: ``{id: {"status", "task"}}`` for the ones it has anything of.

    ``status`` is a ``SearchDownloadStatus`` value of its record ("downloaded", "moved", "remote")
    checked against its own disk, ``task`` the status of a task for it; IDs it knows nothing of are left out.
    """
    from ..presentation.search.download_status import SearchDownloadStatus, query_download_statuses

    ids = [str(v).strip() for v in (video_ids if isinstance(video_ids, list) else [])
           if str(v or "").strip()][:protocol.STATES_LIMIT]
    manager = _manager()
    statuses = query_download_statuses(manager.history, ids)
    tasks = {task.video_id.lower(): task.status.value for task in manager.get_tasks() if task.video_id}
    states: dict[str, dict[str, str]] = {}
    for video_id in ids:
        status = statuses.get(video_id)
        recorded = status.value if status not in (None, SearchDownloadStatus.NOT_DOWNLOADED) else ""
        task = tasks.get(video_id.lower(), "")
        if recorded or task:
            states[video_id] = {"status": recorded, "task": task}
    return states


def media_link(path: str, download: bool = False) -> str:
    """The address of a file the server downloaded (a library record, a task's file or a temporary
    copy); '' for any other path, so a client cannot read the rest of the server's disk."""
    path = str(path or "")
    if not path:
        return ""
    manager = _manager()
    known = any(str(r.get("file_path", "") or "") == path for r in manager.get_history_records())
    known = known or any(str(t.file_path or "") == path for t in manager.get_tasks())
    known = known or any(str(c.get("path", "") or "") == path for c in manager.list_temporary_copies())
    return _signed(path, download) if known else ""


def import_library(records: list, import_id: str = "") -> dict[str, int]:
    """Records from a device's own library whose files were copied here (``core/remote/library_import``);
    ``import_id`` ties one import's batches together (they share a scan of the download folder)."""
    from ..core.remote import library_import

    return library_import.merge(_manager(), records if isinstance(records, list) else [], str(import_id or "")[:64])


EXTRA = {"library_snapshot": library_snapshot, "rules": rules, "rule_payload": rule_payload,
         "downloaded_media": downloaded_media, "media_link": media_link, "import_library": import_library,
         "download_states": download_states}


def dispatch(method: str, args: list, kwargs: dict, language: str = "") -> Any:
    """Run one allowed call (blocking) and return its JSON-ready result; ``LookupError`` when not allowed."""
    from ..i18n import pinned_language

    if method in protocol.MANAGER_METHODS:
        target = getattr(_manager(), method)
    elif method.startswith("history.") and method.partition(".")[2] in protocol.HISTORY_METHODS:
        target = getattr(_manager().history, method.partition(".")[2])
    elif method in EXTRA:
        target = EXTRA[method]
    else:
        raise LookupError(method)
    args = protocol.decode(args)
    kwargs = protocol.decode(kwargs)
    with pinned_language(language if language in ("en", "zh", "ja") else None):
        result = target(*args, **kwargs)
    return protocol.encode(result, light_tasks=method == "get_tasks")


def _server_name() -> str:
    from .settings import server_name

    return server_name()


def routes(authenticator, throttle) -> list[Route]:
    from ..version import __version__

    async def pair(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except ValueError:
            body = {}
        password = str((body or {}).get("password", "") or "")
        device = str((body or {}).get("device", "") or "")[:80]
        client = request.client.host if request.client else "?"
        if authenticator is not None:
            if throttle.locked(client):
                return JSONResponse({"error": "Too many wrong passwords; try again later."}, status_code=429)
            if not authenticator.check_password(password):
                delay = throttle.failed(client)
                logger.warning("Wrong password from %s pairing %r", client, device)
                await asyncio.sleep(delay)
                return JSONResponse({"error": "Wrong password."}, status_code=401)
            throttle.succeeded(client)
            if authenticator.devices is None:
                return JSONResponse({"error": "Pairing is not available."}, status_code=503)
            paired = authenticator.devices.add(device or "?", client)
            token = authenticator.issue_device(paired.id, max_age=API_TOKEN_AGE)
        else:
            token = "open"  # no password on this server: anything goes
        logger.info("Paired %r from %s", device or "a device", client)
        return JSONResponse({"token": token, "version": __version__, "name": _server_name()})

    async def unpair(request: Request) -> JSONResponse:
        device_id = authenticator.device_of(request.headers.get(protocol.TOKEN_HEADER, "")) if authenticator else ""
        try:
            removed = bool(device_id) and authenticator.devices is not None and authenticator.devices.remove(device_id)
        except OSError:
            logger.exception("Device %s left, but the paired list could not be saved", device_id)
            removed = True  # refused from now on; the list is written again on the next change or at exit
        if removed:
            logger.info("Device %s left the paired list", device_id)
        return JSONResponse({"removed": removed})

    async def info(_request: Request) -> JSONResponse:
        available = providers.choices(enabled_only=True)
        # Importing a library matches video files one by one: ASMR.one works are not offered there yet.
        data = {"version": __version__, "name": _server_name(), "downloads": True,
                "library_sources": [site.key for site in available if site.provider != providers.ASMR]}
        for site in available:
            if site.provider != providers.IWARA:
                data[site.provider] = True
            if site.provider == hanime1.SOURCE:
                data[hanime1.VERSIONS_SUPPORT] = True
        return JSONResponse(data)

    async def call(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except ValueError:
            return JSONResponse({"error": "Expected JSON"}, status_code=400)
        method = str((body or {}).get("method", "") or "")
        args = body.get("args") or []
        kwargs = body.get("kwargs") or {}
        if not isinstance(args, list) or not isinstance(kwargs, dict):
            return JSONResponse({"error": "Bad arguments"}, status_code=400)
        try:
            result = await run_in_threadpool(dispatch, method, args, kwargs, str(body.get("language", "") or ""))
        except LookupError:
            return JSONResponse({"error": f"{method} is not available"}, status_code=400)
        except TypeError as exc:
            return JSONResponse({"error": f"{method}: {exc}"}, status_code=400)
        except Exception as exc:
            logger.exception("API call %s failed", method)
            return JSONResponse({"error": str(exc) or type(exc).__name__}, status_code=500)
        return JSONResponse({"result": result})

    prefix = protocol.API_PREFIX
    return [
        Route(f"{prefix}/pair", pair, methods=["POST"]),
        Route(f"{prefix}/unpair", unpair, methods=["POST"]),
        Route(f"{prefix}/info", info, methods=["GET"]),
        Route(f"{prefix}/call", call, methods=["POST"]),
    ]
