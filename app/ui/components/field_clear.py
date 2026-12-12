"""The clear button inside a text field's suffix."""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from ..icons import AppIcon
from ..tokens import Radius, Size


def clear_suffix(on_click) -> ft.Control:
    """A small round button that clears the field.

    Not an IconButton: on Android and iOS Flutter pads every button to a 48 px tap
    target whatever its constraints, which made a dense field taller as soon as text
    (and so the button) appeared.
    """
    return ft.Container(
        content=ft.Icon(AppIcon.CLEAR, size=Size.ICON),
        width=Size.AVATAR_SM,
        height=Size.AVATAR_SM,
        alignment=ft.Alignment.CENTER,
        border_radius=Radius.FULL,
        ink=True,
        tooltip=tr("Clear", "清除", "クリア"),
        on_click=on_click,
    )
