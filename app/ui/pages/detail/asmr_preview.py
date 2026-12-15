"""A look at one of a work's files without downloading it: a picture, or a script / subtitle as text.

The file comes from the downloaded copy when there is one (on the paired NAS while one is
paired), else from the site through the same checks as the tracks.
"""
from __future__ import annotations

import asyncio

import flet as ft

from ....core.asmr import file_key
from ....core.asmr.lyrics import decode
from ....core.asmr.models import IMAGE, TEXT, Node
from ....i18n import tr
from ....logging_setup import get_logger
from ...theme import palette_for, text_style
from ...tokens import TYPE, Space

logger = get_logger(__name__)

IMAGE_LIMIT = 24 * 1024 * 1024
TEXT_LIMIT = 2 * 1024 * 1024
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


def preview_file(shell, work_id: int, node: Node) -> None:
    page = shell.page
    palette = palette_for(page)
    image = node.kind == IMAGE
    body = ft.Container(alignment=ft.Alignment.CENTER, height=160, content=ft.ProgressRing())
    width = min(960, max(320, (page.width or 960) - 2 * Space.XL))
    height = max(240, (page.height or 720) - 220)
    dialog = ft.AlertDialog(
        title=ft.Text(node.title, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
        content=ft.Container(width=width, content=body),
        actions=[ft.TextButton(content=tr("Close", "关闭", "閉じる"), on_click=lambda _e: page.pop_dialog())],
    )
    page.show_dialog(dialog)

    def failed(message: str) -> None:
        body.height = 160
        body.content = ft.Text(message, text_align=ft.TextAlign.CENTER,
                               style=text_style(TYPE.body, color=palette.on_surface_variant))

    async def load() -> None:
        try:
            data = await asyncio.to_thread(_fetch, work_id, node, shell.audio.manager, IMAGE_LIMIT if image else TEXT_LIMIT)
        except Exception as exc:
            logger.debug("Preview did not load", exc_info=True)
            failed(tr(f"Could not load the file: {exc}", f"未能载入文件：{exc}", f"ファイルを読み込めませんでした：{exc}"))
        else:
            if not data:
                failed(tr("This file cannot be previewed (it may be too large). Download it to open it.",
                          "无法预览这个文件（可能太大）。下载后即可打开。",
                          "このファイルはプレビューできません（大きすぎる可能性があります）。ダウンロードして開いてください。"))
            elif image:
                body.height = height
                body.content = ft.InteractiveViewer(
                    min_scale=1, max_scale=6, content=ft.Image(src=data, fit=ft.BoxFit.CONTAIN, error_content=ft.Text(
                        tr("This picture cannot be shown.", "无法显示这张图片。", "この画像は表示できません。"))))
            else:
                text = decode(data)
                if len(text) > TEXT_SHOWN:
                    text = text[:TEXT_SHOWN] + "\n…"
                body.height = height
                body.alignment = ft.Alignment.TOP_LEFT
                body.content = ft.Column(scroll=ft.ScrollMode.AUTO, controls=[
                    ft.Text(text, selectable=True, style=text_style(TYPE.body))])
        try:
            dialog.update()
        except Exception:  # closed meanwhile
            pass

    page.run_task(load)
