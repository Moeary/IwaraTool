"""A look at one of a work's files without downloading it: a picture, or a script / subtitle as text.

The file comes from the downloaded copy when there is one (on the paired NAS while one is
paired), else from the site through the same checks as the tracks.  A PDF is shown page by page on
Android (``asmr_pdf.py``); a computer opens it, and either opens other documents, in a program of its own.
"""
from __future__ import annotations

import flet as ft

from ....core import works
from ....core.asmr.models import IMAGE, TEXT, Node, files
from ....i18n import tr
from ...services.notify import notice
from .asmr_documents import DOCUMENTS, open_outside
from .asmr_pdf import PdfViewer
from .asmr_pictures import PictureViewer
from .asmr_text import TextViewer


def readable(node: Node) -> bool:
    return node.is_subtitle or node.ext in ("txt", "md", "json") or node.kind == TEXT and node.ext not in DOCUMENTS


def previewable(node: Node) -> bool:
    return node.kind == IMAGE or readable(node)


def opens(node: Node) -> bool:
    """A tap shows the file, or hands it to a program that does."""
    return previewable(node) or node.ext in DOCUMENTS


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
    elif node.ext == "pdf" and shell.caps.native and shell.caps.mobile:
        PdfViewer(shell, work_id, node).open()
    elif node.ext in DOCUMENTS and not shell.caps.wasm:
        shell.page.run_task(open_outside, shell, work_id, node)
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
