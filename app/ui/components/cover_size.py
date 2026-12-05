"""The shared cover-size slider for desktop grids and wide touch search."""
from __future__ import annotations

import flet as ft

from ...presentation.media import card_size
from ..icons import AppIcon
from ..stores.app_state import use_shell
from ..tokens import Size, Space

SLIDER_WIDTH = 120
MIN_SEARCH_COVER_WIDTH = 560  # leave room for the title, options, history, and touch targets
STEP = card_size.CARD_WIDTH_STEP // 2  # snapping keeps a drag to a few dozen re-layouts; the default sits on a notch


def cover_size_available(shell, *, wide_touch: bool = False) -> bool:
    return shell.caps.desktop or (wide_touch and shell.state.layout.body_width() >= MIN_SEARCH_COVER_WIDTH)


@ft.component
def CoverSizeSlider(*, wide_touch: bool = False):
    shell = use_shell()
    if not cover_size_available(shell, wide_touch=wide_touch):
        return ft.Container(width=0)
    low, high = card_size.CARD_WIDTH_MIN, card_size.CARD_WIDTH_MAX
    return ft.Row(
        tight=True,
        spacing=Space.XXS,
        tooltip=card_size.cover_size_label(),
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Icon(AppIcon.ZOOM_OUT, size=Size.ICON_SM),
            ft.Slider(
                width=SLIDER_WIDTH,
                padding=ft.Padding.symmetric(horizontal=Space.SM),
                min=low,
                max=high,
                divisions=(high - low) // STEP,
                value=shell.state.cover_size,
                on_change=lambda e: shell.set_cover_size(e.control.value, save=False),
                on_change_end=lambda e: shell.set_cover_size(e.control.value),
            ),
            ft.Icon(AppIcon.ZOOM_IN, size=Size.ICON_SM),
        ],
    )


# ── videos per row (the search bar) ──────────────────────────────────────────

PER_ROW_CHOICES = range(1, 11)


def per_row_widths(shell, available_width: float) -> list[tuple[int, int]]:
    """``(columns, cover width)`` for each column count the cover width can reach at ``available_width``."""
    from .. import layout
    from .video_card import text_height

    size_class = shell.state.layout.width_class
    found: list[tuple[int, int]] = []
    for columns in PER_ROW_CHOICES:
        gap = layout.grid_metrics(available_width, size_class, text_height=text_height(), cover_size=card_size.CARD_WIDTH_MIN).gap
        widest = int((available_width + gap) / columns - gap) - 1  # the biggest card that still fits this many
        width = card_size.clamp_card_width(widest)
        metrics = layout.grid_metrics(available_width, size_class, text_height=text_height(), cover_size=width)
        if metrics.columns == columns:
            found.append((columns, width))
    return found


def per_row_text(columns: int) -> str:
    from ...i18n import tr

    return tr(f"{columns} per row", f"每行 {columns} 个", f"1 行 {columns} 件")


@ft.component
def PerRowMenu(available_width: float, *, wide_touch: bool = True):
    """"N per row" for the grid at ``available_width``; picking one sets the shared cover width."""
    from ...i18n import tr
    from .. import layout
    from ..theme import palette_for, text_style
    from ..tokens import TYPE, Radius
    from .video_card import text_height

    shell = use_shell()
    if not cover_size_available(shell, wide_touch=wide_touch):
        return ft.Container(width=0)
    current = layout.grid_metrics(available_width, shell.state.layout.width_class, text_height=text_height(),
                                  cover_size=shell.state.cover_size).columns
    choices = per_row_widths(shell, available_width)
    return ft.PopupMenuButton(
        tooltip=tr("Videos per row", "一行显示多少个视频", "1 行の表示数"),
        content=ft.Container(
            padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=Space.SM),
            border_radius=Radius.CONTROL,
            bgcolor=palette_for(shell.page).field,
            content=ft.Row(tight=True, spacing=Space.XS, controls=[
                ft.Icon(AppIcon.GRID_VIEW, size=Size.ICON),
                ft.Text(str(current), style=text_style(TYPE.label)),
            ]),
        ),
        items=[
            ft.PopupMenuItem(content=per_row_text(columns), checked=columns == current,
                             on_click=lambda _e, width=width: shell.set_cover_size(width))
            for columns, width in choices
        ],
    )
