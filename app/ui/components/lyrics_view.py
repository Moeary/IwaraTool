"""The packaged clients' subtitle panel: ``scripts/tools/lyrics_view.dart``, a control of our own.

Dragging, flicks, the glide from line to line and picking the line to play from happen on the client.  A
source run and the server's web page use Flet's stock client, which does not know the control: they
keep the list in ``audio_lyrics``.  Once Flet offers what that list lacks (drag devices and scroll
physics; flet-dev/flet#7245 was taken out again before 1.2.0, to be redone) the two can be compared again.
"""
# No ``from __future__ import annotations``: Flet reads the event's payload type at runtime.
import json
from functools import lru_cache
from typing import Optional

import flet as ft

from ..runner import is_packaged


def available(caps) -> bool:
    """This client was built with the control (``flet_build.py``)."""
    return caps.wasm or is_packaged() and not caps.server


@lru_cache(maxsize=4)
def encoded(lines: tuple) -> str:
    """The lines as one string: Flet then compares and sends them as one value, once per track."""
    return json.dumps([[line.start, line.text, *([line.under] if line.under else [])] for line in lines],
                      ensure_ascii=False, separators=(",", ":"))


@ft.control("LyricsView")
class LyricsView(ft.LayoutControl):
    lines: str = ""
    """``encoded`` lines."""
    active: int = -1
    """The line spoken (−1 between lines)."""
    near: int = -1
    """The last line begun, which the panel stays on."""
    text_size: float = 16
    blur: bool = False
    """Blur the lines away from the one spoken a little (costly on phones)."""
    accent: Optional[ft.ColorValue] = None
    color: Optional[ft.ColorValue] = None
    chip_color: Optional[ft.ColorValue] = None
    on_chip_color: Optional[ft.ColorValue] = None
    back_label: str = ""
    """Takes a jump back; "{}" is the time gone back to."""
    on_play_from: Optional[ft.ControlEventHandler["LyricsView"]] = None
    """Play from a line (``data``: its index)."""

    async def get_offset(self) -> float:
        """Where the list is (the packaged build's self-check)."""
        return float(await self._invoke_method("get_offset"))
