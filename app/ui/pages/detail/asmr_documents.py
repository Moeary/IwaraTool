"""A work's documents (scripts as PDF, Word and the like) in a program of the device's own."""
from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
from pathlib import Path

import flet as ft

from ....core.asmr import extension
from ....core.asmr.models import Node
from ....i18n import tr
from ....logging_setup import get_logger
from ...platform.android_files import AndroidFiles
from ...services.notify import notice
from .asmr_preview_frame import failed_text, fetch, too_large_text

logger = get_logger(__name__)

LIMIT = 200 * 1024 * 1024
BROWSER_LIMIT = 48 * 1024 * 1024  # goes through the page's own connection
_ZIP = b"PK\x03\x04"
# What other programs are handed: documents only, never a file that could run.  Each with its type and how it begins.
DOCUMENTS: dict[str, tuple[str, bytes]] = {
    "pdf": ("application/pdf", b"%PDF"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", _ZIP),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", _ZIP),
    "pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", _ZIP),
    "epub": ("application/epub+zip", _ZIP),
    "odt": ("application/vnd.oasis.opendocument.text", _ZIP),
    "rtf": ("application/rtf", b"{\\rtf"),
}


class Copy:
    """The file on this device: its download, else a temporary one, which ``drop`` removes."""

    def __init__(self, path: str = "", folder: str = ""):
        self.path, self.folder = path, folder

    def drop(self) -> None:
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)


def document(shell, work_id, node: Node, limit: int = LIMIT) -> bytes:
    """The file (blocking); empty when too large, or not what its name says: that is never handed on."""
    data = fetch(work_id, node, shell.audio.manager, limit)
    return data if DOCUMENTS[node.ext][1] in data[:1024] else b""


def copy_of(shell, work_id, node: Node) -> Copy:
    """(Blocking.)  Without a path when there is nothing to hand on."""
    from ....core.playback import video_player

    found = video_player.downloaded_target(node.key(work_id), shell.audio.manager)
    if found and not video_player.is_url(found):
        with open(found, "rb") as handle:
            head = handle.read(1024)
        right = extension(found) == node.ext and DOCUMENTS[node.ext][1] in head
        return Copy(os.path.abspath(found)) if right else Copy()
    data = document(shell, work_id, node)
    if not data:
        return Copy()
    # A folder of the file's own: names repeat between works.
    folder = tempfile.mkdtemp(prefix="iwaratool-file-")
    path = Path(folder) / f"{work_id}-{node.file_id}.{node.ext}"
    path.write_bytes(data)
    return Copy(str(path), folder)


def no_app_text() -> str:
    return tr("No app on this device opens this kind of file.", "这台设备上没有能打开这种文件的应用。",
              "この端末にはこの形式を開けるアプリがありません。")


async def hand_on(shell, node: Node, copy: Copy) -> str:
    """Open the copy in another program; what went wrong, "" when nothing did."""
    if shell.caps.mobile:
        opened = await AndroidFiles().open_with(copy.path, node.title, DOCUMENTS[node.ext][0])
        return "" if opened else no_app_text()
    from ....core.playback import video_player

    await asyncio.to_thread(video_player.open_with_system, copy.path)
    return ""


async def open_outside(shell, work_id, node: Node) -> None:
    """In the program the device opens such files with; a browser gets the file to keep."""
    notice(shell.page, "info", tr("Opening the file…", "正在打开文件…", "ファイルを開いています…"), node.title, duration_ms=2000)
    try:
        if shell.caps.web:
            data = await asyncio.to_thread(document, shell, work_id, node, BROWSER_LIMIT)
            problem = "" if data else too_large_text(node.key(work_id))
            if data:
                await ft.FilePicker().save_file(file_name=node.title, src_bytes=data)
        else:
            copy = await asyncio.to_thread(copy_of, shell, work_id, node)
            problem = await hand_on(shell, node, copy) if copy.path else too_large_text(node.key(work_id))
            if shell.caps.mobile:
                copy.drop()  # (the other app has a copy of its own; a computer's program reads this one)
    except Exception as exc:
        logger.debug("The document did not open", exc_info=True)
        problem = failed_text(exc)
    if problem:
        notice(shell.page, "error", node.title, problem)
