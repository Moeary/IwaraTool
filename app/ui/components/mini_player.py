"""The mini player: a video left playing on its page plays on in a corner of the window.

``InlinePlayer(handoff=True)`` on the video page calls ``shell.start_mini`` when
the page is left while the video plays (Settings → Video playback can turn it
off).  This window shows the same player, small, from the same second; the
enlarge button returns to the video page (playing on), the close button stops.
Any other player starting replaces it.
"""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from .. import layout
from ..icons import AppIcon
from ..stores.app_state import use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Space
from .player import InlinePlayer

MINI_WIDTH = 360
MARGIN = Space.MD
BAR_CLEARANCE = 88  # phones: above the bottom navigation bar


PHONE_SHARE = 0.62  # of a phone's width: the page beside it stays usable


def mini_width(window_width: float, *, phone: bool = False) -> float:
    widest = window_width * PHONE_SHARE if phone else window_width - 2 * MARGIN
    return max(200.0, min(MINI_WIDTH, widest))


@ft.component
def MiniPlayerHost():
    shell = use_shell()
    mini = shell.state.mini
    if not mini:
        return ft.Container(visible=False)
    view = shell.state.layout
    palette = palette_for(shell.page)
    video_id = mini["video_id"]
    width = mini_width(view.width, phone=view.width_class == layout.WIDTH_COMPACT)
    bottom = BAR_CLEARANCE if view.nav_mode == layout.NAV_BAR and not shell.secondary_page() else MARGIN

    def remember(position: int) -> None:
        shell.handoff_positions[video_id] = position  # the enlarge button continues from here

    bar = ft.Row(spacing=0, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
        ft.Text(mini.get("title") or video_id, style=text_style(TYPE.label), max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS, expand=True, tooltip=mini.get("title") or None),
        ft.IconButton(icon=AppIcon.ENLARGE, tooltip=tr("Back to the video", "回到视频页", "動画ページに戻る"),
                      on_click=lambda _e: shell.expand_mini()),
        ft.IconButton(icon=AppIcon.CLOSE, tooltip=tr("Stop playing", "停止播放", "再生を停止"),
                      on_click=lambda _e: shell.stop_mini()),
    ])
    return ft.Container(
        right=MARGIN, bottom=bottom, width=width,
        padding=ft.Padding.only(left=Space.MD, right=Space.XXS, bottom=Space.XS),
        border_radius=Radius.CARD, bgcolor=palette.card,
        shadow=ft.BoxShadow(blur_radius=16, spread_radius=1, color=ft.Colors.with_opacity(0.28, ft.Colors.BLACK)),
        content=ft.Column(tight=True, spacing=0, controls=[
            bar,
            ft.Container(padding=ft.Padding.only(right=Space.SM - Space.XXS), content=InlinePlayer(
                video_id, mini.get("title", ""), mini.get("site", ""), width - Space.MD - Space.SM,
                on_complete=lambda: shell.stop_mini(), mini=True, on_position=remember, key=f"mini:{video_id}")),
        ]),
    )
