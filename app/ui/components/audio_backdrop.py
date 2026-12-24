"""What the audio player's full view has behind it: a picture, and the page's own color over it."""
from __future__ import annotations

import flet as ft

from ...core.backdrops import COVER, NONE
from ...i18n import tr
from ..services.images import use_cached_image
from ..services.media_urls import browser_src
from ..services.notify import notice
from ..stores.app_state import subscribe, use_shell
from ..theme import palette_for
from ..tokens import DARK, Motion
from . import lyrics_view
from .backdrop_view import BackdropView

EDGE = 0.2  # more of the page's color at the top and the bottom, where the names and the controls are
SHARP = 2560  # pixels across are enough for any page


def small_enough(blur: float) -> int:
    """Flet's stock clients: the picture decoded this wide and stretched over the page looks blurred, and
    costs nothing while the subtitles move."""
    return SHARP if blur <= 0 else round(16 + 624 * (1 - min(blur, 100) / 100) ** 3)


@ft.component
def PageBackdrop(work_key: str, cover: str):
    shell = use_shell()
    backdrop = shell.audio.backdrop
    state = backdrop.state
    subscribe(state)
    palette = palette_for(shell.page)
    cover_path = use_cached_image(shell.images, "video", work_key, cover)

    async def show() -> None:
        await backdrop.show(work_key)

    async def unreadable(event) -> None:
        if await backdrop.unreadable(str(event.data or "")):
            notice(shell.page, "warning", tr("This device cannot show the picture", "这台设备无法显示这张图片",
                                             "この端末では画像を表示できません"),
                   tr("Choose a JPEG or PNG file instead.", "请改用 JPEG 或 PNG 图片。", "JPEG か PNG の画像を選んでください。"))

    ft.use_effect(show, [work_key])
    picture = state.picture
    if state.work_key != work_key or picture.source == NONE:
        path = ""
    else:
        path = browser_src(shell.page, cover_path if picture.source == COVER else picture.path)
    if not path:
        return ft.Container(expand=True)
    if lyrics_view.available(shell.caps):
        drawn: ft.Control = BackdropView(src=path, blur=state.blur, on_tones=lambda e: backdrop.measured(e.data),
                                         on_unreadable=unreadable, left=0, right=0, top=0, bottom=0)
    else:
        drawn = ft.Image(src=path, left=0, right=0, top=0, bottom=0, fit=ft.BoxFit.COVER,
                         cache_width=small_enough(state.blur), filter_quality=ft.FilterQuality.HIGH,
                         gapless_playback=True, exclude_from_semantics=True, error_content=ft.Container())
    veil = backdrop.dim(palette is DARK) / 100
    edge = min(1.0, veil + EDGE)
    return ft.Stack(expand=True, controls=[
        drawn,
        ft.Container(left=0, right=0, top=0, bottom=0, animate=Motion.FAST, gradient=ft.LinearGradient(
            begin=ft.Alignment.TOP_CENTER, end=ft.Alignment.BOTTOM_CENTER, stops=[0.0, 0.18, 0.68, 1.0],
            colors=[ft.Colors.with_opacity(value, palette.surface) for value in (edge, veil, veil, edge)])),
    ])
