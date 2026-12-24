"""The audio player's queue: its tracks, with the one that plays in view when the list opens."""
from __future__ import annotations

import asyncio

import flet as ft

from ...logging_setup import get_logger
from ..icons import AppIcon
from ..stores.app_state import use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Motion, Radius, Size, Space
from .audio_controls import clock

logger = get_logger(__name__)

ABOVE = 2  # tracks shown before the one that plays
SETTLE = 0.08  # seconds for the list's first frame, before which it cannot scroll


@ft.component
def Queue(serial: int, tracks: tuple, index: int, look: tuple):
    """``look``: the theme and language, which draw the rows anew.  It moves to the track that plays when it
    opens and when the queue goes on by itself; one picked in the list is in view already."""
    shell = use_shell()
    palette = palette_for(shell.page)
    view = ft.use_ref(None)
    shown = ft.use_ref(None)  # the queue and track it last moved to

    async def show(at: int, opening: bool) -> None:
        if opening:
            await asyncio.sleep(SETTLE)
        try:
            await view.current.scroll_to(scroll_key=_key(serial, max(0, at - ABOVE)),
                                         duration=0 if opening else Motion.SLOW)
        except Exception:  # closed meanwhile
            logger.debug("Could not move the queue", exc_info=True)

    def follow() -> None:
        before, shown.current = shown.current, (serial, index)
        opening = before is None or before[0] != serial
        if before != shown.current and not (opening and index <= ABOVE):
            shell.page.run_task(show, index, opening)

    ft.use_effect(follow, [serial, index])

    def play(at: int) -> None:
        shown.current = (serial, at)
        shell.page.run_task(shell.audio.jump, at)

    def row(at: int, track) -> ft.Control:
        active = at == index
        return ft.Container(
            key=_key(serial, at), border_radius=Radius.CONTROL, bgcolor=palette.primary_container if active else None,
            padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=Space.SM), on_click=lambda _e: play(at),
            content=ft.Row(spacing=Space.SM, controls=[
                ft.Icon(AppIcon.NOW_PLAYING if active else AppIcon.AUDIO, size=Size.ICON_SM,
                        color=palette.primary if active else palette.on_surface_variant),
                ft.Text(track.name, style=text_style(TYPE.body), expand=True, max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS),
                *([ft.Icon(AppIcon.SUBTITLES, size=Size.ICON_SM, color=palette.on_surface_variant)]
                  if track.subtitle else []),
                ft.Text(clock(int(track.duration * 1000)) if track.duration else "",
                        style=text_style(TYPE.meta, color=palette.on_surface_variant)),
            ]))

    # (A column, not a list view: only one that has built every row can move to one of them.)
    return ft.Column(ref=view, expand=True, spacing=2, scroll=ft.ScrollMode.AUTO,
                     horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                     controls=[row(at, track) for at, track in enumerate(tracks)])


def _key(serial: int, at: int) -> ft.ScrollKey:
    return ft.ScrollKey(f"queue:{serial}:{at}")


MemoQueue = ft.memo(Queue)  # (the player draws its view twice a second)
