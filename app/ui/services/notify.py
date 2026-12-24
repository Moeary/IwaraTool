"""In-app notices (SnackBar) with the four kinds the presentation layer uses."""
from __future__ import annotations

from collections.abc import Callable

import flet as ft

from ..icons import AppIcon
from ..theme import palette_for, text_style
from ..tokens import DARK, LIGHT, TYPE, Size, Space

KINDS = ("info", "success", "warning", "error")

# The width between the phone's own bars and whether a bottom bar is showing, set by
# the shell on every layout change (``page.width`` lags behind at start-up).
_FRAMES: dict[int, tuple[float, float]] = {}
_PLAYERS: dict[int, tuple[float, float]] = {}  # what the audio player needs at the left and at the bottom


def set_frame(page: ft.Page, *, width: float, bottom_inset: float) -> None:
    _FRAMES[id(page)] = (float(width), float(bottom_inset))


def set_player(page: ft.Page, *, left: float, bottom: float) -> None:
    """The audio player's bar, or the buttons of its full view, reach this far: notices go above or beside them."""
    _PLAYERS[id(page)] = (float(left), float(bottom))


def _place(page: ft.Page) -> dict:
    """In the middle at the bottom, over the bars that are there.  Flutter takes either a width or a margin."""
    width, bottom = _FRAMES.get(id(page), (float(page.width or 0), 0.0))
    left, player = _PLAYERS.get(id(page), (0.0, 0.0))
    spare = width - left - Size.DIALOG_MAX_WIDTH
    if spare > 2 * Space.LG and not left and not player:
        return {"width": Size.DIALOG_MAX_WIDTH}
    side = max(Space.SM, spare / 2)
    return {"margin": ft.Margin.only(left=left + side, right=side, bottom=max(bottom, player) + Space.SM)}


def _icon(kind: str):
    return {"success": AppIcon.SUCCESS, "warning": AppIcon.WARNING, "error": AppIcon.ERROR}.get(kind, AppIcon.INFO)


def _color(page: ft.Page, kind: str) -> str:
    # The bar has the other brightness's background (inverse surface): so has its icon.
    p = LIGHT if palette_for(page) is DARK else DARK
    role = {"success": p.success, "warning": p.warning, "error": p.danger}.get(kind, p.info)
    return role.fg


def notice(
    page: ft.Page,
    kind: str,
    title: str,
    content: str = "",
    *,
    action: str = "",
    on_action: Callable[[], None] | None = None,
    duration_ms: int = 0,
) -> ft.SnackBar:
    """``duration_ms``: how long it shows; unless given, 3.5 seconds, and 6 with a button to press."""
    texts: list[ft.Control] = [ft.Text(title, style=text_style(TYPE.label))]
    if content:
        texts.append(ft.Text(content, style=text_style(TYPE.meta), max_lines=3, overflow=ft.TextOverflow.ELLIPSIS))
    bar = ft.SnackBar(
        behavior=ft.SnackBarBehavior.FLOATING,
        show_close_icon=True,
        **_place(page),
        duration=ft.Duration(milliseconds=duration_ms or (6000 if action else 3500)),
        persist=False,  # by itself Flutter keeps a notice with a button until somebody closes it
        action=action or None,
        on_action=(lambda _e: on_action()) if on_action else None,
        content=ft.Row(
            spacing=Space.MD,
            controls=[
                ft.Icon(_icon(kind), color=_color(page, kind), size=Size.ICON_LG),
                ft.Column(spacing=0, tight=True, expand=True, controls=texts),
            ],
        ),
    )
    page.show_dialog(bar)
    return bar
