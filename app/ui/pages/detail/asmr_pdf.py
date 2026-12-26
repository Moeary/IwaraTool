"""A work's PDF on Android: its pages one at a time, as the pictures are shown.

The system draws the pages (``platform/android_files.py``), so nothing is added to the app for it.
"""
from __future__ import annotations

import asyncio

import flet as ft

from ....core.asmr.models import Node
from ....i18n import tr
from ....logging_setup import get_logger
from ...icons import AppIcon
from ...platform.android_files import LOCKED, AndroidFiles
from ...services.notify import notice
from .asmr_documents import Copy, copy_of, hand_on
from .asmr_pictures import PictureViewer
from .asmr_preview_frame import failed_text, too_large_text

logger = get_logger(__name__)

SLIDER_FROM = 4  # pages: fewer are quickly leafed through


class Unreadable(Exception):
    """Why the pages cannot be shown, in words for the reader."""


class PdfViewer(PictureViewer):
    def __init__(self, shell, work_id, node: Node):
        self.node = node
        self.files = AndroidFiles()
        self.copy = Copy()
        self._opening: asyncio.Task | None = None
        self._closed = False
        super().__init__(shell, work_id, (node,), 0)
        self.slider = ft.Slider(min=1, max=2, value=1, visible=False, label="{value}", height=36,
                                on_change_end=lambda e: self.show(round(e.control.value) - 1))
        self.body.content = ft.Column(spacing=0, horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                                      controls=[self.body.content, self.slider])

    def arrow_tips(self) -> tuple[str, str]:
        return tr("Previous page (←)", "上一页（←）", "前のページ（←）"), tr("Next page (→)", "下一页（→）", "次のページ（→）")

    def foot(self) -> list[ft.Control]:
        count, _use, close = super().foot()
        self.outside = ft.TextButton(content=tr("Other app", "用其他应用打开", "別のアプリで開く"), icon=AppIcon.OPEN_IN_NEW,
                                     disabled=True, on_click=lambda _e: self.page.run_task(self.hand_on))
        return [count, self.outside, close]

    # ── the document ─────────────────────────────────────────────────────────

    async def _open(self) -> None:
        self.copy = await asyncio.to_thread(copy_of, self.shell, self.work_id, self.node)
        if self._closed:
            self.copy.drop()
            return
        if not self.copy.path:
            raise Unreadable(too_large_text(self.node.key(self.work_id)))
        self.outside.disabled = False  # another app may know more than this one: a password, a broken file
        try:
            pages = await self.files.open_pdf(self.copy.path)
        except Exception:
            logger.info("The PDF did not open", exc_info=True)
            pages = 0
        if self._closed:
            await self._let_go()
            return
        if pages == LOCKED:
            raise Unreadable(tr("This PDF asks for a password. Open it in another app.",
                                "这个 PDF 需要密码，请用其他应用打开。",
                                "この PDF にはパスワードが必要です。別のアプリで開いてください。"))
        if pages <= 0:
            raise Unreadable(self.empty_text(0))
        self.shown = (self.node,) * pages
        if pages >= SLIDER_FROM:
            self.slider.max, self.slider.divisions, self.slider.visible = pages, pages - 1, True
        self.show(self.index)

    async def read(self, index: int) -> bytes:
        if self._opening is None:
            self._opening = asyncio.ensure_future(self._open())
        await asyncio.shield(self._opening)
        return b"" if self._closed else await self.files.pdf_page(index)

    def empty_text(self, index: int) -> str:
        return tr("This PDF cannot be shown here. Try another app.", "这里无法显示这个 PDF，请试试其他应用。",
                  "この PDF はここでは表示できません。別のアプリをお試しください。")

    def failed_text(self, exc: Exception) -> str:
        return str(exc) if isinstance(exc, Unreadable) else failed_text(exc)

    def show(self, index: int) -> None:
        self.slider.value = index + 1
        super().show(index)

    async def hand_on(self) -> None:
        try:
            problem = await hand_on(self.shell, self.node, self.copy)
        except Exception as exc:
            logger.info("The PDF was not handed on", exc_info=True)
            problem = failed_text(exc)
        if problem:
            notice(self.page, "error", self.node.title, problem)

    def close(self) -> None:
        self._closed = True
        super().close()
        if self._opening is None or self._opening.done():
            self.page.run_task(self._let_go)

    async def _let_go(self) -> None:
        try:
            await self.files.close_pdf()
        except Exception:
            logger.debug("The PDF was not closed", exc_info=True)
        self.copy.drop()
