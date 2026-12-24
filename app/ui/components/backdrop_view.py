"""The packaged clients' picture behind the audio player: ``scripts/tools/backdrop_view.dart``.

It blurs the picture once, where Flet's own blur is worked out again with every frame the page draws.  A
source run and the server's web page use Flet's stock client, which does not know the control
(``lyrics_view.available``): ``audio_backdrop`` has something plainer for them.
"""
# No ``from __future__ import annotations``: Flet reads the field types at runtime.
from typing import Optional, Union

import flet as ft


@ft.control("BackdropView")
class BackdropView(ft.LayoutControl):
    src: Union[str, bytes] = ""
    """A path or an address, as ``ft.Image`` takes it."""
    blur: float = 0
    """0 (sharp) to 100."""
    on_tones: Optional[ft.ControlEventHandler["BackdropView"]] = None
    """Another picture is there (``data``: how dark and how bright it is, ``core/backdrops.dimming``)."""
    on_unreadable: Optional[ft.ControlEventHandler["BackdropView"]] = None
    """The picture could not be decoded (``data``: its path); the one before stays."""

    async def get_drawn(self) -> tuple[int, int]:
        """The size in pixels of what is drawn, ``(0, 0)`` for nothing (the packaged build's self-check)."""
        width, height = await self._invoke_method("get_drawn")
        return int(width), int(height)
