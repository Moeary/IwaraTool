"""What the previews of a work's files share: fetching the file and the window it is shown in."""
from __future__ import annotations

import flet as ft

from ....core.asmr import file_key
from ....core.asmr.models import Node
from ....i18n import tr
from ...theme import palette_for, text_style
from ...tokens import TYPE, Space

COMPACT = 600  # a narrower or lower window: the preview takes nearly all of it


def fetch(work_id: int, node: Node, manager, limit: int) -> bytes:
    """The file (blocking), from its downloaded copy when there is one; empty when over ``limit``."""
    from ....core.asmr import playback
    from ....core.playback import video_player
    from ....core.remote import connection

    copy = video_player.downloaded_target(file_key(work_id, node.file_id), manager)
    remote = connection.active()
    if copy and video_player.is_url(copy) and remote is not None:
        return playback.file_bytes_at(remote.client.session, copy, limit)
    return playback.file_bytes(node, copy if copy and not video_player.is_url(copy) else "", limit)


def failed_text(exc: Exception) -> str:
    return tr(f"Could not load the file: {exc}", f"未能载入文件：{exc}", f"ファイルを読み込めませんでした：{exc}")


def too_large_text() -> str:
    return tr("This file cannot be previewed (it may be too large). Download it to open it.",
              "无法预览这个文件（可能太大）。下载后即可打开。",
              "このファイルはプレビューできません（大きすぎる可能性があります）。ダウンロードして開いてください。")


def message(page, text: str) -> ft.Control:
    return ft.Text(text, text_align=ft.TextAlign.CENTER,
                   style=text_style(TYPE.body, color=palette_for(page).on_surface_variant))


class Preview:
    """A window over the work's page that goes through some of its files: arrows, the arrow keys, Close.

    A viewer sets ``body.content`` in ``show`` and calls ``refresh``."""

    WIDEST = 960

    def __init__(self, shell, work_id: int, shown: tuple[Node, ...], index: int):
        self.shell, self.page, self.work_id = shell, shell.page, work_id
        self.shown, self.index = shown, index
        self._keys = None
        page = self.page
        full_width, full_height = float(page.width or 960), float(page.height or 720)
        compact = full_width < COMPACT
        low = full_height < COMPACT
        margin = Space.SM if compact else Space.XL
        above = Space.SM if compact or low else Space.XL
        side = Space.MD if compact else Space.XL
        self.width = min(self.WIDEST, full_width - 2 * margin - 2 * side)
        self.height = max(160.0, full_height - 2 * above - (136 if low else 176))
        self.body = ft.Container(alignment=ft.Alignment.CENTER, width=self.width, height=self.height)
        self.title = ft.Text(shown[index].title, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS,
                             style=text_style(TYPE.section_title_compact))
        self.count = ft.Text(style=text_style(TYPE.meta, color=palette_for(page).on_surface_variant))
        self.dialog = ft.AlertDialog(
            title=self.title, content=self.body,
            inset_padding=ft.Padding.symmetric(horizontal=margin, vertical=above),
            title_padding=ft.Padding.only(left=side, right=side, top=Space.MD if low else Space.LG, bottom=0 if low else Space.SM),
            content_padding=ft.Padding.symmetric(horizontal=side),
            actions_padding=ft.Padding.symmetric(horizontal=side, vertical=Space.XS if low else Space.SM),
            actions=[ft.Row(width=self.width, spacing=Space.XS, controls=self.foot())])

    def foot(self) -> list[ft.Control]:
        """The row under the file: which one this is, then Close."""
        return [ft.Container(expand=True, content=self.count),
                ft.TextButton(content=tr("Close", "关闭", "閉じる"), on_click=lambda _e: self.page.pop_dialog())]

    def open(self) -> None:
        self._keys = self.shell.key_capture
        self.shell.key_capture = self.key
        self.dialog.on_dismiss = lambda _e: self.close()
        self.page.show_dialog(self.dialog)
        self.show(self.index)

    def close(self) -> None:
        if self.shell.key_capture == self.key:
            self.shell.key_capture = self._keys

    def key(self, chord: str, _key: str = "") -> None:
        step = {"Left": -1, "Right": 1}.get(chord)
        if step:
            self.step(step)

    def step(self, step: int) -> None:
        if 0 <= self.index + step < len(self.shown):
            self.show(self.index + step)

    def show(self, index: int) -> None:
        self.index = index
        self.title.value = self.shown[index].title
        self.count.value = f"{index + 1} / {len(self.shown)}" if len(self.shown) > 1 else ""

    def refresh(self) -> None:
        try:
            self.dialog.update()
        except Exception:  # closed meanwhile
            pass
