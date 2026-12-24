"""The audio player's full view: one page over the work's picture, upright or wide (``audio_layout``)."""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from ..icons import AppIcon, StateIcon
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Space
from . import audio_layout as at
from .audio_backdrop import PageBackdrop
from .audio_backdrop_sheet import background_name, open_backdrop
from .audio_controls import SeekBar, floating_menu, open_work, transport_row
from .audio_more import open_more
from .audio_panels import big_cover, lines_under_cover, panel_body, panel_choice, panel_tabs
from .audio_tools import ToolRow
from .cover import Cover

THUMBNAIL = 48


def _collapse_button(shell) -> ft.Control:
    return ft.IconButton(icon=StateIcon.EXPAND.rest, tooltip=tr("Collapse", "收起", "閉じる"),
                         on_click=lambda _e: shell.audio.set_expanded(False))


def _controls(shell, width: float, chosen: str = "", *, tools: bool = True) -> list[ft.Control]:
    """The tools, the seek bar under them and the buttons at the bottom."""
    return [
        *([ft.Container(width=width, height=at.TOOLS, content=ToolRow(width, chosen))] if tools else []),
        ft.Container(width=width, height=at.SEEK, content=SeekBar(width, key=f"seek:{shell.audio.state.serial}")),
        ft.Container(height=at.BUTTONS, alignment=ft.Alignment.CENTER, content=transport_row(shell, width)),
    ]


def _portrait(shell, width: float, height: float) -> ft.Control:
    """One page: the track's name, the cover and the lines spoken (or what is chosen instead), the controls."""
    session = shell.audio
    state = session.state
    palette = palette_for(shell.page)
    track = session.track
    plan = at.upright(width, height, lines=session.has_subtitle)
    chosen = panel_choice(shell, cover=True)
    covered = chosen == "cover" and plan.cover > 0

    def pulled(event) -> None:  # the name or the cover pulled down closes the view, like its arrow
        if float(event.primary_velocity or 0) > 300:
            session.set_expanded(False)

    header = ft.GestureDetector(on_vertical_drag_end=pulled, content=ft.Container(
        height=at.NAME, padding=ft.Padding.symmetric(horizontal=Space.XS), content=ft.Row(spacing=Space.XS, controls=[
            _collapse_button(shell),
            *([] if covered else [ft.Container(
                tooltip=tr("Cover", "封面", "表紙"), border_radius=Radius.CHIP,
                on_click=lambda _e: session.set_panel("cover"),
                content=Cover("video", state.work_key, state.cover, THUMBNAIL, aspect=1, radius=Radius.CHIP,
                              icon=AppIcon.AUDIO))]),
            ft.Container(expand=True, padding=ft.Padding.symmetric(horizontal=Space.SM), border_radius=Radius.CONTROL,
                         on_click=lambda _e: open_work(shell), content=ft.Column(
                spacing=0, alignment=ft.MainAxisAlignment.CENTER, controls=[
                    ft.Text(track.name if track else "", style=text_style(TYPE.subtitle), max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS),
                    ft.Text(state.error or state.work_title, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                            style=text_style(TYPE.meta, color=palette.danger.fg if state.error
                                             else palette.on_surface_variant)),
                ])),
            ft.IconButton(icon=AppIcon.MORE, tooltip=tr("More", "更多", "その他"), on_click=lambda _e: open_more(shell)),
        ])))
    if covered:
        other = "lyrics" if session.has_subtitle else "queue"
        body: ft.Control = ft.Column(
            spacing=Space.MD, alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[ft.GestureDetector(on_vertical_drag_end=pulled, content=big_cover(
                          shell, plan.cover, lambda _e: session.set_panel(other))),
                      *([lines_under_cover(shell, width, plan.lines)] if plan.lines else [])])
    else:
        body = panel_body(shell, "lyrics" if chosen == "cover" else chosen, width, plan.stage)
    return ft.Column(spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
        header,
        ft.Container(width=width, height=plan.stage, content=body),
        ft.Container(height=Space.SM),
        *_controls(shell, plan.column, chosen, tools=plan.tools),
    ])


def _landscape(shell, width: float, height: float) -> ft.Control:
    """The cover with the track and its controls at the left, the panel beside them."""
    session = shell.audio
    state = session.state
    track = session.track
    palette = palette_for(shell.page)
    plan = at.wide(width, height)
    chosen = panel_choice(shell, cover=False)
    header = ft.Row(spacing=Space.XS, height=at.BAR, controls=[
        _collapse_button(shell),
        ft.Text(state.work_title, style=text_style(TYPE.label), expand=True, max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS),
        *([ft.IconButton(icon=AppIcon.IMAGE, tooltip=background_name(), icon_color=palette.on_surface_variant,
                         on_click=lambda _e: open_backdrop(shell))] if session.backdrop.available else []),
        *floating_menu(shell),
        ft.IconButton(icon=AppIcon.OPEN_IN_NEW, tooltip=tr("Work page", "作品页", "作品ページ"),
                      icon_color=palette.on_surface_variant, on_click=lambda _e: open_work(shell)),
        ft.IconButton(icon=AppIcon.CLOSE, tooltip=tr("Stop playing", "停止播放", "再生を停止"),
                      icon_color=palette.on_surface_variant, on_click=lambda _e: session.stop()),
    ])
    name = ft.Text(state.error or (track.name if track else ""), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS,
                   text_align=ft.TextAlign.START if plan.beside else ft.TextAlign.CENTER,
                   style=text_style(TYPE.section_title_compact, color=palette.danger.fg if state.error else None))
    cover = big_cover(shell, plan.cover)
    top = [ft.Container(width=plan.side, content=ft.Row(spacing=Space.LG, controls=[
        cover, ft.Container(expand=True, content=name)]))] if plan.beside else [
        cover, ft.Container(width=plan.side, height=at.TITLE, alignment=ft.Alignment.CENTER, content=name)]
    now = ft.Column(spacing=0, tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
        *top, ft.Container(height=Space.SM) if plan.beside else ft.Container(), *_controls(shell, plan.side)])
    panel = max(at.LYRIC_ROW * 3, plan.room - at.TOOLS - Space.SM)
    return ft.Container(
        padding=ft.Padding.symmetric(horizontal=at.MARGIN, vertical=Space.MD),
        content=ft.Column(expand=True, spacing=Space.MD, controls=[header, ft.Row(expand=True, spacing=at.GAP, controls=[
            ft.Container(width=plan.side, alignment=ft.Alignment.CENTER, content=now),
            ft.Column(expand=True, spacing=Space.SM, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                ft.Container(height=at.TOOLS, alignment=ft.Alignment.CENTER, content=panel_tabs(shell, chosen)),
                panel_body(shell, chosen, plan.panel, panel)]),
        ])]))


def _is_wide(view) -> bool:
    return view.width >= 700 and view.width > view.height


def room_of_controls(view) -> tuple[float, float]:
    """What the controls take at the left (wide) or at the bottom (upright) of the full view."""
    if _is_wide(view):
        return at.MARGIN + at.wide(view.usable_width, view.usable_height).side, 0.0
    tools = at.upright(view.usable_width, view.usable_height, lines=False).tools
    return 0.0, at.CONTROLS - (0 if tools else at.TOOLS)


def full_view(shell) -> ft.Control:
    """The full view over its picture, which also lies behind the phone's own bars."""
    view = shell.state.layout
    state = shell.audio.state
    page = (_landscape if _is_wide(view) else _portrait)(shell, view.usable_width, view.usable_height)
    bars = view.safe_insets
    return ft.Container(
        left=0, right=0, top=0, bottom=0, bgcolor=palette_for(shell.page).surface,
        content=ft.Stack(expand=True, clip_behavior=ft.ClipBehavior.NONE, controls=[
            ft.Container(left=-bars.left, right=-bars.right, top=-bars.top, bottom=-bars.bottom,
                         content=PageBackdrop(state.work_key, state.cover)),
            ft.Container(left=0, right=0, top=0, bottom=0, content=page),
        ]))
