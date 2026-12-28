"""Text helpers for the detail view: links in descriptions and short dates."""

from __future__ import annotations

import re


_URL_RE = re.compile(r"(https?://[^\s<>\"']+)")


def link_segments(text: str) -> list[tuple[str, str]]:
    """``text`` split into ``(piece, url)``: ``url`` is "" for plain text."""

    text = str(text or "").replace("\r\n", "\n")
    segments: list[tuple[str, str]] = []
    last = 0
    for match in _URL_RE.finditer(text):
        if match.start() > last:
            segments.append((text[last:match.start()], ""))
        segments.append((match.group(1), match.group(1)))
        last = match.end()
    if last < len(text):
        segments.append((text[last:], ""))
    return segments


def format_date(value: str) -> str:
    return str(value or "")[:10]
