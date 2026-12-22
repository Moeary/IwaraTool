"""Tool arguments: short builders for their JSON Schema and the checks behind it.

Only what the tools use: strings (with choices), integers, booleans and lists
of strings or integers.
"""
from __future__ import annotations

from typing import Any


class ToolError(Exception):
    """Something the agent can act on; its text is the tool's answer."""


def text(description: str, *, choices: tuple[str, ...] = (), default: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "string", "description": description}
    if choices:
        out["enum"] = list(choices)
    if default is not None:
        out["default"] = default
    return out


def number(description: str, *, low: int = 0, high: int = 1_000_000_000, default: int | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "integer", "description": description, "minimum": low, "maximum": high}
    if default is not None:
        out["default"] = default
    return out


def flag(description: str, *, default: bool = False) -> dict[str, Any]:
    return {"type": "boolean", "description": description, "default": default}


def texts(description: str, *, most: int = 500) -> dict[str, Any]:
    return {"type": "array", "items": {"type": "string"}, "maxItems": most, "description": description}


def numbers(description: str, *, most: int = 5000) -> dict[str, Any]:
    return {"type": "array", "items": {"type": "integer"}, "maxItems": most, "description": description}


_TYPES = {"string": str, "integer": int, "boolean": bool, "array": list}


def _value(name: str, spec: dict[str, Any], value: Any) -> Any:
    kind = spec["type"]
    if kind == "integer" and isinstance(value, float) and value.is_integer():
        value = int(value)
    if not isinstance(value, _TYPES[kind]) or (kind == "integer" and isinstance(value, bool)):
        raise ToolError(f"{name} must be of type {kind}.")
    if kind == "integer" and not spec["minimum"] <= value <= spec["maximum"]:
        raise ToolError(f"{name} must be between {spec['minimum']} and {spec['maximum']}.")
    if kind == "string" and "enum" in spec and value not in spec["enum"]:
        raise ToolError(f"{name} must be one of: {', '.join(spec['enum'])}.")
    if kind == "array":
        if len(value) > spec["maxItems"]:
            raise ToolError(f"{name} takes at most {spec['maxItems']} entries.")
        item = spec["items"]["type"]
        if any(not isinstance(v, _TYPES[item]) or isinstance(v, bool) for v in value):
            raise ToolError(f"{name} must be a list of {item} values.")
    return value


def check(properties: dict[str, dict[str, Any]], required: tuple[str, ...], given: Any) -> dict[str, Any]:
    """The arguments with their defaults filled in; ``ToolError`` says what is wrong."""
    if given is None:
        given = {}
    if not isinstance(given, dict):
        raise ToolError("Arguments must be an object.")
    unknown = sorted(set(given) - set(properties))
    if unknown:
        raise ToolError(f"Unknown arguments: {', '.join(unknown)}. Known: {', '.join(properties) or 'none'}.")
    out: dict[str, Any] = {}
    for name, spec in properties.items():
        if given.get(name) is not None:
            out[name] = _value(name, spec, given[name])
        elif name in required:
            raise ToolError(f"{name} is required.")
        else:
            out[name] = spec.get("default")
    return out
