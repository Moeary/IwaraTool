"""A cover from the image cache: placeholder until it lands, then the picture (fades in)."""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from ...presentation.formatting import _format_duration
from ..icons import AppIcon
from ..services.images import client_fallback, use_cached_image
from ..services.media_urls import browser_src
from ..stores.app_state import subscribe, use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Motion, Radius, Size, Space


def _with_progress(content, point, palette, show_time: bool):
    stamp = _format_duration(point.position_ms / 1000)
    label = tr(f"Watched to {stamp}", f"已看至 {stamp}", f"{stamp} まで再生")
    layers = [ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=content)]
    if show_time:
        layers.append(ft.Container(
            left=Space.SM, bottom=Space.SM, padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=Space.XS),
            border_radius=Radius.BADGE, bgcolor=palette.cover_scrim,
            content=ft.Text(label, style=text_style(TYPE.meta, color=palette.on_cover_scrim))))
    layers.append(ft.ProgressBar(
        left=0, right=0, bottom=0, bar_height=Size.PROGRESS_BAR + 1, value=point.fraction,
        bgcolor=palette.cover_scrim, color=palette.primary, semantics_label=label))
    return ft.Stack(expand=True, controls=layers)


@ft.component
def Cover(
    kind: str,
    key: str,
    url: str,
    width: float,
    local: str = "",
    *,
    aspect: float = 16 / 9,
    round: bool = False,
    progress_id: str = "",
    show_time: bool = False,
    icon=AppIcon.VIDEO,
    radius: float = Radius.CHIP,
    fit: ft.BoxFit = ft.BoxFit.COVER,  # CONTAIN shows the whole picture (the library's cover viewer)
    placeholder=None,  # background behind the picture; the cover placeholder color by default
    fallback_url: str = "",  # an alternate thumbnail when the preferred source cannot be cached
):
    from ...core.remote import connection

    shell = use_shell()
    subscribe(shell.progress.state)
    # A NAS's library lists its thumbnails with signed addresses: those first (custom covers, and
    # covers whose post is gone), not a look on this device's disk for the NAS's path.
    nas = connection.media_url(local) if local else ""
    cached = use_cached_image(shell.images, kind, key, url, "" if nas else local, fallback_url=fallback_url)
    path = nas or browser_src(shell.page, cached)
    # The NAS's file may be gone (410): then the cached or online cover, when there is one.
    fallback = browser_src(shell.page, cached) if nas and cached else client_fallback(url, fallback_url)
    palette = palette_for(shell.page)
    height = width / aspect
    if round:
        side = min(width, height) * 0.72
        picture = ft.Container(
            width=side,
            height=side,
            border_radius=Radius.FULL,
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
            bgcolor=palette.field,
            alignment=ft.Alignment.CENTER,
            content=ft.Image(src=path, width=side, height=side, fit=ft.BoxFit.COVER, gapless_playback=True,
                             error_content=ft.Image(src=fallback, width=side, height=side, fit=ft.BoxFit.COVER,
                                                    error_content=ft.Icon(icon)) if fallback else ft.Icon(icon))
            if path else ft.Icon(icon),
        )
        return ft.Container(width=width, height=height, alignment=ft.Alignment.CENTER, content=picture)
    content = (
        ft.Image(
            src=path,
            width=width,
            height=height,
            fit=fit,
            gapless_playback=True,
            fade_in_animation=Motion.COVER_FADE,
            cache_width=int(width * 2),  # decode at display size (HiDPI), not the original
            error_content=ft.Image(src=fallback, width=width, height=height, fit=fit, cache_width=int(width * 2),
                                   error_content=ft.Icon(icon, color=palette.on_surface_variant))
            if fallback else ft.Icon(icon, color=palette.on_surface_variant),
        )
        if path
        else ft.Icon(icon, color=palette.on_surface_variant)
    )
    if point := shell.progress.get(progress_id):
        content = _with_progress(content, point, palette, show_time)
    return ft.Container(
        width=width,
        height=height,
        border_radius=radius,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        alignment=ft.Alignment.CENTER,
        bgcolor=palette.cover_placeholder if placeholder is None else placeholder,
        content=content,
    )
