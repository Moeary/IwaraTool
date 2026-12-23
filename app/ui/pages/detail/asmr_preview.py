"""A look at one of a work's files without downloading it: a picture, or a script / subtitle as text.

The file comes from the downloaded copy when there is one (on the paired NAS while one is
paired), else from the site through the same checks as the tracks.  A PDF opens in the
computer's own program.
"""
from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

import flet as ft

from ....core import works
from ....core.asmr.models import IMAGE, TEXT, Node, files
from ....i18n import tr
from ....logging_setup import get_logger
from ...services.notify import notice
from .asmr_pictures import PictureViewer
from .asmr_preview_frame import failed_text, fetch, too_large_text
from .asmr_text import TextViewer

logger = get_logger(__name__)

PDF_LIMIT = 200 * 1024 * 1024


def readable(node: Node) -> bool:
    return node.is_subtitle or node.ext in ("txt", "md", "json") or node.kind == TEXT and node.ext != "pdf"


def previewable(node: Node) -> bool:
    return node.kind == IMAGE or readable(node)


def look_at(shell, work, work_id: int, node: Node, nodes: tuple[Node, ...]) -> None:
    """A tap on a file that is not a track."""
    site = works.site_of(node.key(work_id))
    if site is not None and not site.downloads and not node.stream_url:
        # DLsite Play keeps pictures, PDFs and videos for its own viewer.
        url = site.page_url(node.key(work_id))
        notice(shell.page, "info", tr(f"This file opens on {site.label}", f"这个文件需在 {site.label} 中查看",
                                      f"このファイルは {site.label} で開きます"), node.title,
               action=tr("Open in browser", "在浏览器中打开", "ブラウザーで開く"),
               on_action=lambda: shell.page.run_task(ft.UrlLauncher().launch_url, url), duration_ms=6000)
        return
    if previewable(node):
        preview_file(shell, work_id, node, nodes, work)
    elif node.ext == "pdf" and shell.caps.desktop and shell.caps.native:
        shell.page.run_task(open_pdf, shell, work_id, node)
    else:
        notice(shell.page, "info", tr("This kind of file has no preview", "这种文件不能预览", "この形式はプレビューできません"),
               tr("Download it to open it.", "下载后即可打开。", "ダウンロードすると開けます。"))


def preview_file(shell, work_id: int, node: Node, nodes: tuple[Node, ...] = (), work=None) -> None:
    """``nodes``: the work's files; the preview then leads on to the others of its kind."""
    wanted = (lambda item: item.kind == IMAGE) if node.kind == IMAGE else readable
    shown = tuple(item for item in files(nodes) if wanted(item))
    index = next((i for i, item in enumerate(shown) if item.file_id == node.file_id), -1)
    if index < 0:
        shown, index = (node,), 0
    if node.kind == IMAGE:
        PictureViewer(shell, work_id, shown, index).open()
    else:
        TextViewer(shell, work, work_id, nodes, shown, index).open()


async def open_pdf(shell, work_id: int, node: Node) -> None:
    """In the program the computer opens PDFs with: the downloaded copy, else one in the temporary folder."""
    from ....core.playback import video_player

    def ready() -> str:
        copy = video_player.downloaded_target(node.key(work_id), shell.audio.manager)
        if copy and not video_player.is_url(copy):
            return copy
        data = fetch(work_id, node, shell.audio.manager, PDF_LIMIT)
        if not data.startswith(b"%PDF"):
            return ""  # too large, or not what its name says: never handed to another program
        # A folder of the file's own: names repeat between works.  The system empties its temporary folder.
        path = Path(tempfile.mkdtemp(prefix="iwaratool-pdf-")) / f"{work_id}-{node.file_id}.pdf"
        path.write_bytes(data)
        return str(path)

    notice(shell.page, "info", tr("Opening the PDF…", "正在打开 PDF…", "PDF を開いています…"), node.title, duration_ms=2000)
    try:
        path = await asyncio.to_thread(ready)
        if path:
            await asyncio.to_thread(video_player.open_with_system, os.path.abspath(path))
        problem = "" if path else too_large_text(node.key(work_id))
    except Exception as exc:
        logger.debug("The PDF did not open", exc_info=True)
        problem = failed_text(exc)
    if problem:
        notice(shell.page, "error", node.title, problem)
