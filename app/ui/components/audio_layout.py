"""Where the audio player's full view puts its parts, in logical pixels (no Flet: tested on its own).

Upright (a phone, a tablet held upright) it is one column: the track's name, the cover in the middle with the
lines spoken under it, then the tools, the seek bar and the buttons.  Wide, the cover is in the middle of the
left side above the same three, and the panel takes the rest.  The tools (volume, A-B, bookmark) come above the
seek bar in both.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..tokens import Space

COVER_ASPECT = 4 / 3  # DLsite's covers
COVER_MOST = 520.0
COVER_LEAST = 120.0  # smaller, the cover beside the track's name does

NAME = 64  # upright: the track's name and the work's
TOOLS = 48
SEEK = 60  # the slider and the times under it
BUTTONS = 64
CONTROLS = TOOLS + SEEK + BUTTONS + 2 * Space.SM

LYRIC_ROW = 34  # the least a line of the subtitles takes
COLUMN = 560.0  # upright: the controls on a tablet

BAR = 48  # wide: the work's name and what is needed now and then
TITLE = 64  # wide: two rows of the track's name
SIDE_LEAST = 336.0  # wide: seven buttons in a row
MARGIN = Space.XL
GAP = Space.XXL


@dataclass(frozen=True, slots=True)
class Upright:
    column: float  # width of the controls
    stage: float  # height between the name and the tools
    cover: float  # width of the cover, 0 when the stage only fits the lines
    lines: float  # height of the subtitles under it, 0 without any
    tools: bool  # the row above the seek bar fits (not in a phone's split screen)


@dataclass(frozen=True, slots=True)
class Wide:
    side: float  # width of the left side
    cover: float  # width of the cover
    beside: bool  # a low window: the cover is beside the track's name, not above it
    panel: float  # width of the panel
    room: float  # height of both sides


def upright(width: float, height: float, *, lines: bool) -> Upright:
    """``lines``: the track has subtitles to show under the cover."""
    column = min(width - 2 * Space.LG, COLUMN)
    rest = height - NAME - SEEK - BUTTONS - 2 * Space.SM
    tools = rest - TOOLS >= 2 * LYRIC_ROW
    stage = max(1.5 * LYRIC_ROW, rest - (TOOLS if tools else 0))
    under = max(3 * LYRIC_ROW, stage * 0.38) if lines else 0.0
    cover = min(column, COVER_MOST, (stage - under - 2 * Space.MD) * COVER_ASPECT)
    if not lines:
        return Upright(column, stage, max(48.0, cover), 0.0, tools)
    if cover < COVER_LEAST:
        return Upright(column, stage, 0.0, stage, tools)
    return Upright(column, stage, cover, stage - cover / COVER_ASPECT - 2 * Space.MD, tools)


def wide(width: float, height: float) -> Wide:
    room = height - BAR - 3 * Space.MD
    side = max(SIDE_LEAST, min(COVER_MOST, width * 0.4))
    cover = min(side, (room - TITLE - CONTROLS - Space.SM) * COVER_ASPECT)
    beside = cover < COVER_LEAST * 1.5
    if beside:
        cover = max(48.0, min(112.0, room - CONTROLS - Space.SM)) * COVER_ASPECT
    return Wide(side, cover, beside, width - 2 * MARGIN - side - GAP, room)
