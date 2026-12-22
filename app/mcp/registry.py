"""The table of tools: a decorator that adds one, the listing agents read, and the call."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..core.diagnostics import redact
from ..logging_setup import get_logger
from . import host
from .schema import ToolError, check, number

logger = get_logger(__name__)

WAIT = number("Seconds to wait for the result before a job_id is returned to follow with get_job.", high=25, default=20)


@dataclass(frozen=True)
class Tool:
    name: str
    title: str
    description: str
    properties: dict[str, dict[str, Any]]
    required: tuple[str, ...]
    run: Callable[..., Any]
    read_only: bool
    destructive: bool
    online: bool

    def describe(self) -> dict[str, Any]:
        schema: dict[str, Any] = {"type": "object", "properties": self.properties, "additionalProperties": False}
        if self.required:
            schema["required"] = list(self.required)
        return {"name": self.name, "title": self.title, "description": self.description, "inputSchema": schema,
                "annotations": {"title": self.title, "readOnlyHint": self.read_only,
                                "destructiveHint": self.destructive, "openWorldHint": self.online}}


REGISTRY: dict[str, Tool] = {}


def tool(title: str, description: str, /, *, required: tuple[str, ...] = (), read_only: bool = False,
         destructive: bool = False, online: bool = False, **properties: dict[str, Any]):
    """Register the function under its own name; ``properties`` are its arguments (``schema``)."""

    def add(function: Callable[..., Any]) -> Callable[..., Any]:
        name = function.__name__
        REGISTRY[name] = Tool(name, title, " ".join(description.split()), properties, required, function,
                              read_only, destructive, online)
        return function

    return add


def listing() -> list[dict[str, Any]]:
    return [entry.describe() for entry in REGISTRY.values()]


def call(name: str, arguments: Any) -> tuple[bool, Any]:
    """``(worked, answer)``; what goes wrong is an answer too, so the agent can correct itself."""
    entry = REGISTRY[name]
    ok = False
    try:
        answer = entry.run(**check(entry.properties, entry.required, arguments))
        ok = True
    except ToolError as exc:
        answer = str(exc)
    except Exception as exc:
        logger.exception("MCP tool %s failed", name)
        answer = redact(f"{type(exc).__name__}: {exc}")
    host.note_call(name, ok)
    logger.info("MCP tool %s: %s", name, "ok" if ok else "failed")  # never the arguments: they may hold a password
    return ok, answer


def page(rows: list[Any], limit: int, offset: int) -> dict[str, Any]:
    """One page of a long list, with where the next one starts."""
    out: dict[str, Any] = {"total": len(rows), "offset": offset, "items": rows[offset:offset + limit]}
    if offset + limit < len(rows):
        out["next_offset"] = offset + limit
    return out


LIMIT = number("How many to return.", low=1, high=200, default=50)
OFFSET = number("Where to start (next_offset of the page before).", default=0)
