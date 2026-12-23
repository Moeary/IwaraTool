"""The audio player's full view: one page over the cover's colors, upright or wide."""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from ..icons import AppIcon, StateIcon
from ..services.images import use_cached_image
from ..services.media_urls import browser_src
from ..stores.app_state import use_shell
from ..theme import palette_for, text_style
from ..tokens import DARK, TYPE, Radius, Space
from .audio_controls import (SeekBar, floating_menu, moment_buttons, open_work, repeat_button, sleep_menu,
                             sleep_name, transport_buttons, volume_controls)
from .audio_more import open_more
from .audio_panels import LYRIC_ROW, panel_body, panel_choice, panel_choices, panel_tabs
from .cover import Cover
from .player import sleep_choice


THUMBNAIL = 48
SEEK_HEIGHT = 68
CONTROLS_WIDTH = 520  # portrait: the controls on a tablet
BACKDROP_PIXELS = 16  # the cover is decoded this small: stretched over the page only its colors are left


@ft.component
def Backdrop(key: str, url: str):
    """The cover's colors behind the full view, faint enough for text and fading into the page at its
    edges.  A blur would be worked out again with every frame the subtitles move; this is a tiny picture."""
    shell = use_shell()
    palette = palette_for(shell.page)
    path = browser_src(shell.page, use_cached_image(shell.images, "video", key, url))
    if not path:
        return ft.Container(expand=True)
    veil = 0.74 if palette is DARK else 0.8
    return ft.Stack(expand=True, controls=[
        ft.Image(src=path, left=0, right=0, top=0, bottom=0, fit=ft.BoxFit.COVER, cache_width=BACKDROP_PIXELS,
                 filter_quality=ft.FilterQuality.HIGH, gapless_playback=True, exclude_from_semantics=True,
                 error_content=ft.Container()),
        ft.Container(left=0, right=0, top=0, bottom=0, gradient=ft.LinearGradient(
            begin=ft.Alignment.TOP_CENTER, end=ft.Alignment.BOTTOM_CENTER, stops=[0.0, 0.3, 0.7, 1.0],
            colors=[palette.surface, ft.Colors.with_opacity(veil, palette.surface),
                    ft.Colors.with_opacity(veil, palette.surface), palette.surface])),
    ])


def _collapse_button(shell) -> ft.Control:
    return ft.IconButton(icon=StateIcon.EXPAND.rest, tooltip=tr("Collapse", "收起", "閉じる"),
                         on_click=lambda _e: shell.audio.set_expanded(False))


def _transport(shell) -> ft.Control:
    return ft.Row(alignment=ft.MainAxisAlignment.CENTER, spacing=Space.XS, controls=transport_buttons(shell, large=True))


def _portrait(shell, width: float, height: float) -> ft.Control:
    """One page: the track's name, what is chosen of it, and the controls at the bottom."""
    session = shell.audio
    state = session.state
    palette = palette_for(shell.page)
    track = session.track
    chosen = panel_choice(shell, cover=True)
    top, transport, tools = 64, 64, 48
    room = height - top - SEEK_HEIGHT - transport - 2 * Space.SM
    with_tools = room - tools >= 2 * LYRIC_ROW  # (a phone's split screen: the panel first)
    stage = max(LYRIC_ROW * 1.5, room - (tools if with_tools else 0))
    column = min(width - 2 * Space.LG, CONTROLS_WIDTH)

    def pulled(event) -> None:  # the name pulled down closes the view, like its arrow
        if float(event.primary_velocity or 0) > 300:
            session.set_expanded(False)

    header = ft.GestureDetector(on_vertical_drag_end=pulled, content=ft.Container(
        height=top, padding=ft.Padding.symmetric(horizontal=Space.XS), content=ft.Row(spacing=Space.XS, controls=[
            _collapse_button(shell),
            *([] if chosen == "cover" else [ft.Container(
                tooltip=tr("Cover", "封面", "表紙"), border_radius=Radius.CHIP,
                on_click=lambda _e: session.set_panel("cover"),
                content=Cover("video", state.work_key, state.cover, THUMBNAIL, aspect=1, radius=Radius.CHIP,
                              icon=AppIcon.AUDIO))]),
            ft.Container(expand=True, padding=ft.Padding.symmetric(horizontal=Space.SM), border_radius=Radius.CONTROL,
                         on_click=lambda _e: open_work(shell), content=ft.Column(
                spacing=0, alignment=ft.MainAxisAlignment.CENTER, controls=[
                    ft.Text(track.title if track else "", style=text_style(TYPE.subtitle), max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS),
                    ft.Text(state.error or state.work_title, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                            style=text_style(TYPE.meta, color=palette.danger.fg if state.error
                                             else palette.on_surface_variant)),
                ])),
            *([ft.IconButton(icon=AppIcon.SLEEP_TIMER, icon_color=palette.primary, tooltip=sleep_name(),
                             on_click=lambda _e: open_more(shell))] if sleep_choice(shell.page) else []),
            ft.IconButton(icon=AppIcon.MORE, tooltip=tr("More", "更多", "その他"), on_click=lambda _e: open_more(shell)),
        ])))
    panels = [ft.IconButton(
        icon=icon, tooltip=label, icon_color=palette.primary if value == chosen else palette.on_surface_variant,
        bgcolor=ft.Colors.with_opacity(0.14, palette.primary) if value == chosen else None,
        on_click=lambda _e, value=value: session.set_panel(value)) for value, icon, label in panel_choices(shell)]
    return ft.Column(spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
        header,
        ft.Container(width=width, height=stage, content=panel_body(shell, chosen, width, stage)),
        ft.Container(height=Space.SM),
        ft.Container(width=column, height=SEEK_HEIGHT, content=SeekBar(column, key=f"seek:{state.serial}")),
        ft.Container(height=transport, alignment=ft.Alignment.CENTER, content=_transport(shell)),
        *([ft.Container(width=column, height=tools, content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN, spacing=0,
            controls=[*panels, *moment_buttons(shell), repeat_button(shell)]))] if with_tools else []),
    ])


def _landscape(shell, width: float, height: float) -> ft.Control:
    """The track and its controls on the left, the panel on the right."""
    session = shell.audio
    state = session.state
    track = session.track
    chosen = panel_choice(shell, cover=False)
    header_height = 48
    room = height - header_height - 2 * Space.MD - Space.MD  # below the header
    controls_height = 32 + 56 + 56 + 48 + 4 * Space.SM  # title, seek bar, buttons, volume
    cover_size = min(420.0, room - controls_height, width * 0.36)
    small = cover_size < 120  # a phone on its side: the cover sits beside the title
    if small:
        cover_size = float(THUMBNAIL)
    header = ft.Row(spacing=Space.XS, height=header_height, controls=[
        _collapse_button(shell),
        ft.Text(state.work_title, style=text_style(TYPE.label), expand=True, max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS),
        ft.IconButton(icon=AppIcon.OPEN_IN_NEW, tooltip=tr("Work page", "作品页", "作品ページ"),
                      on_click=lambda _e: open_work(shell)),
        repeat_button(shell),
        *floating_menu(shell),
        sleep_menu(shell),
        ft.IconButton(icon=AppIcon.CLOSE, tooltip=tr("Stop playing", "停止播放", "再生を停止"),
                      on_click=lambda _e: session.stop()),
    ])
    cover = Cover("video", state.work_key, state.cover, cover_size, aspect=1,
                  radius=Radius.CHIP if small else Radius.CARD, icon=AppIcon.AUDIO)
    title = ft.Text(track.title if track else "", style=text_style(TYPE.section_title_compact), max_lines=2,
                    text_align=ft.TextAlign.START if small else ft.TextAlign.CENTER, overflow=ft.TextOverflow.ELLIPSIS)
    column = max(cover_size, 280) + Space.XL
    now = ft.Column(spacing=Space.SM, tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
        *([ft.Container(width=column, content=ft.Row(spacing=Space.MD, controls=[
            cover, ft.Container(expand=True, content=title)]))] if small else [cover, title]),
        ft.Container(width=column, content=SeekBar(column, key=f"seek:{state.serial}")),
        _transport(shell),
        ft.Row(alignment=ft.MainAxisAlignment.CENTER, spacing=0, controls=[
            *volume_controls(shell, 200 if column >= 400 else 120), ft.Container(width=Space.SM), *moment_buttons(shell)]),
    ])
    side = column + Space.XL
    panel_width = width - 2 * Space.LG - side - Space.XL
    tabs = 48
    return ft.Container(
        padding=ft.Padding.symmetric(horizontal=Space.LG, vertical=Space.MD),
        content=ft.Column(expand=True, spacing=Space.MD, controls=[header, ft.Row(expand=True, spacing=Space.XL, controls=[
            ft.Container(width=side, alignment=ft.Alignment.CENTER, content=now),
            ft.Column(expand=True, spacing=Space.SM, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                ft.Container(height=tabs, alignment=ft.Alignment.CENTER, content=panel_tabs(shell, chosen)),
                panel_body(shell, chosen, panel_width, max(LYRIC_ROW * 3, room - tabs - Space.SM))]),
        ])]))


def full_view(shell) -> ft.Control:
    """The full view over the cover's colors."""
    view = shell.state.layout
    state = shell.audio.state
    wide = view.width >= 700 and view.width > view.height
    page = (_landscape if wide else _portrait)(shell, view.width, view.usable_height)
    return ft.Container(
        left=0, right=0, top=0, bottom=0, bgcolor=palette_for(shell.page).surface,
        content=ft.Stack(expand=True, controls=[
            ft.Container(left=0, right=0, top=0, bottom=0,
                         content=Backdrop(state.work_key, state.cover, key=f"backdrop:{state.work_key}")),
            ft.Container(left=0, right=0, top=0, bottom=0, content=page),
        ]))
