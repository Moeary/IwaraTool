"""``/mcp`` on the server: the MCP endpoint of ``app/mcp`` for agents on the network.

It answers only the agents' own token (Settings → System → AI agents), never a
browser's cookie, and is 404 until turned on there.
"""
from __future__ import annotations

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from ..mcp import access, protocol
from . import auth


async def _endpoint(request: Request) -> Response:
    headers = {name.lower(): value for name, value in request.headers.items()}
    if not auth._same_origin(headers):  # a page of another site (DNS rebinding included)
        return Response(status_code=403)
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > protocol.MAX_BODY:
            return Response(status_code=413)
    answer = await run_in_threadpool(protocol.handle, request.method, headers, body)
    return Response(answer.body, status_code=answer.status, headers=answer.headers)


def routes() -> list[Route]:
    return [Route(access.ENDPOINT, _endpoint, methods=["GET", "POST", "DELETE"])]
