"""The audio player's row of tools, above the seek bar: the volume, repeating a part, marking a moment."""
from __future__ import annotations

import asyncio

import flet as ft

from ...i18n import tr
from ..icons import AppIcon, volume_icon
from ..stores.app_state import use_shell
from ..theme import palette_for
from ..tokens import Size, Space
from .audio_controls import moment_buttons, speed_button, volume_controls
from .audio_panels import panel_choices

BUTTON = Size.TOUCH_TARGET
LOOP_WIDTH = BUTTON + Space.SM  # "A-B" takes more than an icon
SPEED_WIDTH = 56  # "1.25×": in a wide view; an upright one has it under "More"
SLIDER_LEAST, SLIDER_MOST = 110.0, 220.0
SLIDER_STAYS = 4.0  # seconds a narrow row shows the volume's slider after the last change


def panel_buttons(shell, chosen: str) -> list[ft.Control]:
    """Upright: what the page shows instead of the cover; the one chosen leads back to it."""
    palette = palette_for(shell.page)
    return [ft.IconButton(
        icon=icon, tooltip=label, icon_color=palette.primary if value == chosen else palette.on_surface_variant,
        bgcolor=ft.Colors.with_opacity(0.14, palette.primary) if value == chosen else None,
        on_click=lambda _e, value=value: shell.audio.set_panel("cover" if value == chosen else value))
        for value, icon, label in panel_choices(shell)]


@ft.component
def ToolRow(width: float, chosen: str = ""):
    """``chosen``: what an upright page shows, with the buttons that change it (a wide one has tabs for that)."""
    shell = use_shell()
    turned, set_turned = ft.use_state(False)  # a narrow row: the volume's slider in place of the buttons
    palette = palette_for(shell.page)
    level = shell.audio.state.volume

    def watch():
        if not turned:
            return None
        waiting = [True]

        async def close() -> None:
            await asyncio.sleep(SLIDER_STAYS)
            if waiting:
                set_turned(False)

        shell.page.run_task(close)
        return waiting.clear

    ft.use_effect(watch, [turned, level])
    (loop, mark), panels = moment_buttons(shell), panel_buttons(shell, chosen) if chosen else []
    icons = [mark, *panels]
    each = min(BUTTON, (width - LOOP_WIDTH) / (1 + len(icons)))  # (a phone with a large display size: 320 wide)
    loop.width = LOOP_WIDTH
    for button in icons:
        button.width = each
    room = width - LOOP_WIDTH - each * (1 + len(icons)) - Space.MD - (0 if chosen else SPEED_WIDTH)
    if turned and room < SLIDER_LEAST:
        mute, slider = volume_controls(shell, width - 2 * each)
        mute.width = each
        return ft.Row(spacing=0, controls=[mute, slider, ft.IconButton(
            icon=AppIcon.CHECK, tooltip=tr("Done", "完成", "完了"), width=each, on_click=lambda _e: set_turned(False))])
    if room >= SLIDER_LEAST:
        volume = volume_controls(shell, min(SLIDER_MOST, room))
    else:
        volume = [ft.IconButton(icon=volume_icon(level), icon_color=palette.on_surface_variant,
                                width=each, tooltip=tr(f"Volume {level:.0f}%", f"音量 {level:.0f}%", f"音量 {level:.0f}%"),
                                on_click=lambda _e: set_turned(True))]
    # What acts on the sound at the left, what the page shows at the right (wide, the sound's level alone at the left).
    left, right = ([*volume, loop, mark], panels) if chosen else (volume, [speed_button(shell), loop, mark])
    return ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, spacing=0, controls=[
        ft.Row(spacing=0, tight=True, controls=left), ft.Row(spacing=0, tight=True, controls=right)])
