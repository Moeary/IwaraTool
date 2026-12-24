"""Shared search rows with independent run and edit actions, and keyboard selection."""
from __future__ import annotations

from itertools import count

import flet as ft

from ...i18n import tr
from .. import layout
from ..icons import AppIcon
from ..theme import text_style
from ..tokens import TYPE, Radius, Size, Space

# Flutter scroll keys are global while the previous dialog is fading out.
_dialog_ids = count()


def search_dialog(view, key, title, field, rows, on_close, *, action, back=None, height=510):
    """Keep the first match reachable above the soft keyboard on a landscape phone."""
    short = view.height_class == layout.HEIGHT_COMPACT
    padding = Space.XS if short else Space.MD
    close = ft.IconButton(icon=AppIcon.CLOSE, tooltip=tr("Close", "关闭", "閉じる"), on_click=on_close)
    leading = [back] if back is not None else []
    if short:
        field.expand = True
        header = ft.Row(spacing=Space.XS, controls=[*leading, field, action, close])
        controls = [header, rows]
    else:
        title.expand = True
        header = ft.Row(spacing=Space.XS, controls=[*leading, title, action, close])
        controls = [header, field, rows]
    return ft.AlertDialog(
        key=key, semantics_label=title.value, inset_padding=padding,
        content_padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=padding),
        content=ft.Container(
            width=Size.DIALOG_MAX_WIDTH, height=min(height, max(120, view.usable_height - 4 * padding)),
            content=ft.Column(spacing=Space.XS if short else Space.SM, controls=controls,
                              horizontal_alignment=ft.CrossAxisAlignment.STRETCH)),
    )


def entry_title(entry, label):
    return entry.get("keyword") or label.partition(" · ")[0]


def _button(palette, title, summary, action, icon=None):
    detail = summary.removeprefix(title + " · ")
    lines = [ft.Text(title, style=text_style(TYPE.label), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)]
    if detail and detail != title:
        lines.append(ft.Text(detail, style=text_style(TYPE.meta, color=palette.on_surface_variant),
                             max_lines=2, overflow=ft.TextOverflow.ELLIPSIS))
    return ft.Container(
        expand=True, ink=True, padding=Space.SM, border_radius=Radius.CONTROL, tooltip=summary, on_click=action,
        content=ft.Row(spacing=Space.SM, controls=[
            *([ft.Icon(icon, size=Size.ICON, color=palette.on_surface_variant)] if icon else []),
            ft.Column(expand=True, spacing=Space.XXS, controls=lines),
        ]))


def search_row(palette, title, summary, action, *, key=None, icon=None, trailing=None):
    return ft.Row(key=key, spacing=0, controls=[
        _button(palette, title, summary, action, icon), *(trailing or []),
    ])


class QuickResults:
    """Cursor movement is limited to runnable queries, skipping headings and management actions."""

    def __init__(self, palette, desktop: bool, active):
        self.palette, self.desktop, self.active = palette, desktop, active
        self.control = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=Space.XS)
        self.prefix = f"quick-{next(_dialog_ids)}"
        self.reset()

    def reset(self):
        self.index = 0
        self.buttons = []
        self.control.controls = []

    def section(self, text):
        self.control.controls.append(ft.Container(
            padding=ft.Padding.only(left=Space.SM, top=Space.SM),
            content=ft.Text(text, style=text_style(TYPE.label, color=self.palette.primary))))

    def add(self, title, label, icon, action, trailing=None):
        key = ft.ScrollKey(f"{self.prefix}-{len(self.buttons)}")
        button = _button(self.palette, title, label, action, icon)
        marker = ft.Icon(AppIcon.ENTER, size=Size.ICON_SM, color=self.palette.on_primary_container, visible=False)
        self.buttons.append((key, button, marker))
        if len(self.buttons) == 1 and self.desktop:
            self.highlight(True)
        self.control.controls.append(ft.Row(key=key, spacing=0, controls=[button, marker, *(trailing or [])]))

    def highlight(self, selected):
        _, button, marker = self.buttons[self.index]
        button.bgcolor = self.palette.primary_container if selected else None
        marker.visible = selected

    def submit(self, _e):
        if self.active() and self.buttons:
            _, button, _ = self.buttons[self.index]
            button.on_click(None)

    async def move(self, event):
        if not self.active() or not self.buttons or event.key not in ("Arrow Up", "Arrow Down"):
            return
        self.highlight(False)
        self.index = (self.index + (1 if event.key == "Arrow Down" else -1)) % len(self.buttons)
        self.highlight(True)
        self.control.update()
        await self.control.scroll_to(scroll_key=self.buttons[self.index][0])
