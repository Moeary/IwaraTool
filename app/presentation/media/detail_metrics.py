"""Widths that shape the detail view's layout."""

from __future__ import annotations


CONTENT_MAX_WIDTH = 1840


MIN_VIDEO_WIDTH = 480
MIN_SIDE_WIDTH = 250
MAX_SIDE_WIDTH = 360


def sidebar_width(available: float, gap: float) -> float:
    """Offer a side column when the player and readable recommendations fit together."""
    if available < MIN_VIDEO_WIDTH + gap + MIN_SIDE_WIDTH:
        return 0
    return min(MAX_SIDE_WIDTH, max(MIN_SIDE_WIDTH, available * 0.30))


def video_stage_width(available: float, usable_height: float) -> float:
    """Keep the 16:9 stage inside short windows, leaving room for the page header."""
    return min(available, max(140.0, usable_height - 80) * 16 / 9)
