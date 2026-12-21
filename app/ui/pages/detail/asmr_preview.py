"""A look at one of a work's files without downloading it: a picture, or a script / subtitle as text.

The file comes from the downloaded copy when there is one (on the paired NAS while one is
paired), else from the site through the same checks as the tracks.
"""
from __future__ import annotations

import asyncio

import flet as ft

from ....core.asmr import file_key
from ....core.asmr.lyrics import decode
from ....core.asmr.models import IMAGE, TEXT, Node, files
from ....i18n import tr
from ....logging_setup import get_logger
from ...icons import AppIcon
from ...theme import palette_for, text_style
from ...tokens import TYPE, Size, Space

logger = get_logger(__name__)

IMAGE_LIMIT = 24 * 1024 * 1024
TEXT_LIMIT = 2 * 1024 * 1024
SWIPE = 60  # pixels sideways that lead to the next picture
FLICK = 600  # px a second: a short quick swipe counts too
TEXT_SHOWN = 200_000  # characters: a longer script is cut (the download has it whole)


def previewable(node: Node) -> bool:
    return node.kind == IMAGE or node.is_subtitle or node.kind == TEXT or node.ext in ("txt", "md", "json")


def _fetch(work_id: int, node: Node, manager, limit: int) -> bytes:
    from ....core.asmr import playback
    from ....core.remote import connection
    from ....core.playback import video_player

    copy = video_player.downloaded_target(file_key(work_id, node.file_id), manager)
    remote = connection.active()
    if copy and video_player.is_url(copy) and remote is not None:
        return playback.file_bytes_at(remote.client.session, copy, limit)
    return playback.file_bytes(node, copy if copy and not video_player.is_url(copy) else "", limit)


def pictures(nodes: tuple[Node, ...]) -> tuple[Node, ...]:
    """The work's pictures in its own order: what previous / next go through."""
    return tuple(node for node in files(nodes) if node.kind == IMAGE)


def preview_file(shell, work_id: int, node: Node, nodes: tuple[Node, ...] = ()) -> None:
    """``nodes``: the work's files; a picture then leads on to its other pictures."""
    if node.kind == IMAGE:
        shown = pictures(nodes)
        index = next((i for i, item in enumerate(shown) if item.file_id == node.file_id), -1)
        PictureViewer(shell, work_id, shown if index >= 0 else (node,), max(0, index)).open()
        return
    page = shell.page
    body, dialog, height = _dialog(page, node.title)

    async def load() -> None:
        try:
            data = await asyncio.to_thread(_fetch, work_id, node, shell.audio.manager, TEXT_LIMIT)
        except Exception as exc:
            logger.debug("Preview did not load", exc_info=True)
            body.height, body.content = 160, _message(page, _failed(exc))
        else:
            if data:
                text = decode(data)
                if len(text) > TEXT_SHOWN:
                    text = text[:TEXT_SHOWN] + "\n…"
                body.height = height
                body.alignment = ft.Alignment.TOP_LEFT
                body.content = ft.Column(scroll=ft.ScrollMode.AUTO, controls=[
                    ft.Text(text, selectable=True, style=text_style(TYPE.body))])
            else:
                body.content = _message(page, _too_large())
        _update(dialog)

    page.show_dialog(dialog)
    page.run_task(load)


def _failed(exc: Exception) -> str:
    return tr(f"Could not load the file: {exc}", f"未能载入文件：{exc}", f"ファイルを読み込めませんでした：{exc}")


def _too_large() -> str:
    return tr("This file cannot be previewed (it may be too large). Download it to open it.",
              "无法预览这个文件（可能太大）。下载后即可打开。",
              "このファイルはプレビューできません（大きすぎる可能性があります）。ダウンロードして開いてください。")


def _message(page, text: str) -> ft.Control:
    return ft.Text(text, text_align=ft.TextAlign.CENTER,
                   style=text_style(TYPE.body, color=palette_for(page).on_surface_variant))


def _update(dialog) -> None:
    try:
        dialog.update()
    except Exception:  # closed meanwhile
        pass


def _dialog(page, title: str) -> tuple[ft.Container, ft.AlertDialog, float]:
    width = min(960, max(320, (page.width or 960) - 2 * Space.XL))
    body = ft.Container(alignment=ft.Alignment.CENTER, height=160, content=ft.ProgressRing())
    dialog = ft.AlertDialog(
        title=ft.Text(title, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
        content=ft.Container(width=width, content=body),
        actions=[ft.TextButton(content=tr("Close", "关闭", "閉じる"), on_click=lambda _e: page.pop_dialog())])
    return body, dialog, max(240, (page.height or 720) - 220)


class PictureViewer:
    """A work's pictures one at a time: arrows at the sides, the arrow keys, or a swipe.

    The pictures beside the one shown load ahead; the last few stay in memory.  A picture enlarged
    is moved by the same swipe, so it only leads on while it fits the window.
    """

    KEPT = 5

    def __init__(self, shell, work_id: int, shown: tuple[Node, ...], index: int):
        self.shell, self.page, self.work_id = shell, shell.page, work_id
        self.shown, self.index = shown, index
        self._data: dict[int, bytes] = {}
        self._loading: dict[int, asyncio.Task] = {}
        self._scale = 1.0
        self._from = self._moved = 0.0
        self._pinched = False
        self._keys = None
        self.body, self.dialog, self.height = _dialog(shell.page, shown[index].title)
        self.body.height = self.height
        self.picture = ft.Container(left=0, right=0, top=0, bottom=0, alignment=ft.Alignment.CENTER,
                                    content=ft.ProgressRing())
        self.count = ft.Text(style=text_style(TYPE.meta, color=palette_for(self.page).on_surface_variant), expand=True)
        several = len(shown) > 1
        self.back = self._arrow(AppIcon.CHEVRON_LEFT, tr("Previous picture (←)", "上一张（←）", "前の画像（←）"), -1, left=0)
        self.ahead = self._arrow(AppIcon.CHEVRON_RIGHT, tr("Next picture (→)", "下一张（→）", "次の画像（→）"), 1, right=0)
        self.body.content = ft.Stack(expand=True, controls=[self.picture, *([self.back, self.ahead] if several else [])])
        if several:
            self.dialog.actions = [ft.Row(controls=[self.count, *self.dialog.actions])]

    def _arrow(self, icon, tip: str, step: int, **place) -> ft.Control:
        palette = palette_for(self.page)
        return ft.Container(top=self.height / 2 - 24, **place, content=ft.IconButton(
            icon=icon, tooltip=tip, icon_size=Size.ICON_LG, icon_color=palette.on_surface,
            bgcolor=ft.Colors.with_opacity(0.72, palette.surface), on_click=lambda _e: self.step(step)))

    def open(self) -> None:
        self._keys = self.shell.key_capture
        self.shell.key_capture = self.key
        self.dialog.on_dismiss = lambda _e: self.close()
        self.page.show_dialog(self.dialog)
        self.show(self.index)

    def close(self) -> None:
        if self.shell.key_capture == self.key:
            self.shell.key_capture = self._keys
        for task in self._loading.values():
            task.cancel()
        self._loading.clear()
        self._data.clear()

    def key(self, chord: str, _key: str = "") -> None:
        step = {"Left": -1, "Up": -1, "Right": 1, "Down": 1}.get(chord)
        if step:
            self.step(step)

    def step(self, step: int) -> None:
        if 0 <= self.index + step < len(self.shown):
            self.show(self.index + step)

    def show(self, index: int) -> None:
        self.index = index
        self._scale = 1.0
        self.dialog.title.value = self.shown[index].title
        self.count.value = f"{index + 1} / {len(self.shown)}"
        self.back.visible, self.ahead.visible = index > 0, index < len(self.shown) - 1
        self.picture.content = ft.ProgressRing()
        if index in self._data:
            self._draw(index, self._data[index])
        _update(self.dialog)
        for near in (index, index + 1, index - 1):
            if 0 <= near < len(self.shown) and near not in self._data and near not in self._loading:
                self._loading[near] = asyncio.ensure_future(self._load(near))

    async def _load(self, index: int) -> None:
        try:
            data = await asyncio.to_thread(_fetch, self.work_id, self.shown[index], self.shell.audio.manager, IMAGE_LIMIT)
            problem = "" if data else _too_large()
        except Exception as exc:
            logger.debug("Preview did not load", exc_info=True)
            data, problem = b"", _failed(exc)
        finally:
            self._loading.pop(index, None)
        if not self.dialog.open:
            return
        if data:
            self._data[index] = data
            for far in sorted(self._data, key=lambda i: -abs(i - self.index))[:max(0, len(self._data) - self.KEPT)]:
                del self._data[far]
        if index == self.index:
            if data:
                self._draw(index, data)
            else:
                self.picture.content = _message(self.page, problem)
            _update(self.dialog)

    def _draw(self, index: int, data: bytes) -> None:
        self.picture.content = ft.InteractiveViewer(
            key=f"picture:{index}", min_scale=1, max_scale=6, interaction_update_interval=30,
            on_interaction_start=self._touch, on_transform_changed=self._zoomed,
            on_interaction_update=self._drag, on_interaction_end=self._release,
            content=ft.Container(alignment=ft.Alignment.CENTER, content=ft.Image(
                src=data, fit=ft.BoxFit.CONTAIN, expand=True, error_content=ft.Text(
                    tr("This picture cannot be shown.", "无法显示这张图片。", "この画像は表示できません。")))))

    # ── swipes ───────────────────────────────────────────────────────────────

    def _touch(self, event) -> None:
        self._from, self._moved, self._pinched = event.global_focal_point.x, 0.0, False

    def _drag(self, event) -> None:
        # Some updates are left out on the way here: the distance is from where the touch began.
        self._moved = event.global_focal_point.x - self._from
        self._pinched = self._pinched or abs(float(event.scale or 1.0) - 1) > 0.01

    def _zoomed(self, event) -> None:
        self._scale = float(event.scale or 1.0)

    def _release(self, event) -> None:
        moved, speed = self._moved, float(event.velocity.x) if event.velocity else 0.0
        flick = abs(moved) > SWIPE / 4 and abs(speed) > FLICK and (moved > 0) == (speed > 0)
        if not self._pinched and self._scale < 1.05 and (abs(moved) > SWIPE or flick):
            self.step(-1 if moved > 0 else 1)
