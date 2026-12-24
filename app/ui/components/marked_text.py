"""A text with the words looked for in it colored."""
from __future__ import annotations

import flet as ft


def looks(palette) -> tuple[ft.TextStyle, ft.TextStyle]:
    """How the current match shows, and the others."""
    return (ft.TextStyle(color=palette.on_primary, bgcolor=palette.primary),
            ft.TextStyle(color=palette.on_primary_container, bgcolor=palette.primary_container))


def words_in(style: ft.TextStyle, align=None, text: str = "", **more) -> ft.Text:
    return ft.Text(text, style=style, color=style.color, text_align=align, **more)  # (spans take no color from a style)


def mark(control: ft.Text, text: str, starts: list[int], length: int, look, current: int = -1) -> None:
    """Show ``text`` with its matches (``length`` characters from each of ``starts``) colored; ``current``: which
    of them is the current one."""
    now, other = look
    spans, at = [], 0
    for start in starts:
        if start > at:
            spans.append(ft.TextSpan(text[at:start]))
        at = start + length
        spans.append(ft.TextSpan(text[start:at], style=now if start == current else other))
    if spans and at < len(text):
        spans.append(ft.TextSpan(text[at:]))
    control.value, control.spans = "" if spans else text, spans
