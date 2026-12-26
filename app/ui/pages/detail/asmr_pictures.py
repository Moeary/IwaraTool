"""A work's pictures, one at a time."""
from __future__ import annotations

import asyncio

import flet as ft

from ....core import works
from ....core.asmr.models import Node
from ....core.image_size import image_kind
from ....i18n import tr
from ....logging_setup import get_logger
from ...icons import AppIcon
from ...services.notify import notice
from ...theme import palette_for
from ...tokens import Size
from .asmr_preview_frame import Preview, failed_text, fetch, message, too_large_text

logger = get_logger(__name__)

IMAGE_LIMIT = 24 * 1024 * 1024
SWIPE = 60  # pixels sideways that lead to the next picture
FLICK = 600  # px a second: a short quick swipe counts too


class PictureViewer(Preview):
    """A work's pictures one at a time: arrows at the sides, the arrow keys, or a swipe.

    The pictures beside the one shown load ahead; the last few stay in memory.  A picture enlarged
    is moved by the same swipe, so it only leads on while it fits the window.  The one shown can be
    put behind the audio player of its work.
    """

    KEPT = 5

    def __init__(self, shell, work_id: int, shown: tuple[Node, ...], index: int):
        super().__init__(shell, work_id, shown, index)
        self._data: dict[int, bytes] = {}
        self._loading: dict[int, asyncio.Task] = {}
        self._scale = 1.0
        self._from = self._moved = 0.0
        self._pinched = False
        self.picture = ft.Container(left=0, right=0, top=0, bottom=0, alignment=ft.Alignment.CENTER,
                                    content=ft.ProgressRing())
        before, after = self.arrow_tips()
        self.back = self._arrow(AppIcon.CHEVRON_LEFT, before, -1, left=0)
        self.ahead = self._arrow(AppIcon.CHEVRON_RIGHT, after, 1, right=0)
        self.body.content = ft.Stack(expand=True, controls=[self.picture, self.back, self.ahead])

    def arrow_tips(self) -> tuple[str, str]:
        return tr("Previous picture (←)", "上一张（←）", "前の画像（←）"), tr("Next picture (→)", "下一张（→）", "次の画像（→）")

    async def read(self, index: int) -> bytes:
        return await asyncio.to_thread(fetch, self.work_id, self.shown[index], self.shell.audio.manager, IMAGE_LIMIT)

    def empty_text(self, index: int) -> str:
        """Why there is nothing to show although nothing failed."""
        return too_large_text(self.shown[index].key(self.work_id))

    def failed_text(self, exc: Exception) -> str:
        return failed_text(exc)

    def _arrow(self, icon, tip: str, step: int, **place) -> ft.Control:
        palette = palette_for(self.page)
        return ft.Container(top=self.height / 2 - 24, **place, content=ft.IconButton(
            icon=icon, tooltip=tip, icon_size=Size.ICON_LG, icon_color=palette.on_surface,
            bgcolor=ft.Colors.with_opacity(0.72, palette.surface), on_click=lambda _e: self.step(step)))

    def foot(self) -> list[ft.Control]:
        count, close = super().foot()
        self.use = ft.TextButton(content=tr("Use behind the player", "设为播放背景", "再生画面の背景にする"),
                                 icon=AppIcon.IMAGE, disabled=True, visible=self.shell.audio.backdrop.available,
                                 on_click=lambda _e: self.page.run_task(self.use_it))
        return [count, self.use, close]

    async def use_it(self) -> None:
        node, data = self.shown[self.index], self._data.get(self.index, b"")
        if not image_kind(data):
            notice(self.page, "warning", tr("This picture cannot be used", "这张图片不能用作背景", "この画像は使えません"), node.title)
            return
        audio, key = self.shell.audio, works.site_of(node.key(self.work_id)).work_key(self.work_id)
        await audio.backdrop.use_work_picture(key, node, data)
        if audio.state.expanded:
            self.page.pop_dialog()  # back to the player, which shows it now
            return
        notice(self.page, "success", tr("Behind this work's player from now on", "已设为这部作品的播放背景",
                                        "この作品の再生画面の背景に設定しました"), node.title, duration_ms=2500)

    def close(self) -> None:
        super().close()
        for task in self._loading.values():
            task.cancel()
        self._loading.clear()
        self._data.clear()

    def key(self, chord: str, _key: str = "") -> None:
        super().key({"Up": "Left", "Down": "Right"}.get(chord, chord))

    def show(self, index: int) -> None:
        super().show(index)
        self._scale = 1.0
        self.back.visible, self.ahead.visible = index > 0, index < len(self.shown) - 1
        self.use.disabled = True
        self.picture.content = ft.ProgressRing()
        if index in self._data:
            self._draw(index, self._data[index])
        self.refresh()
        for near in (index, index + 1, index - 1):
            if 0 <= near < len(self.shown) and near not in self._data and near not in self._loading:
                self._loading[near] = asyncio.ensure_future(self._load(near))

    async def _load(self, index: int) -> None:
        try:
            data = await self.read(index)
            problem = "" if data else self.empty_text(index)
        except Exception as exc:
            logger.debug("Preview did not load", exc_info=True)
            data, problem = b"", self.failed_text(exc)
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
                self.picture.content = message(self.page, problem)
            self.refresh()

    def _draw(self, index: int, data: bytes) -> None:
        self.use.disabled = False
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
