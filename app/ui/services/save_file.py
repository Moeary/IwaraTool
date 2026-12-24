"""Ask where to save a file the app makes (a backup, a CSV export) and write it there.

On the desktop the save dialog returns a path and the app writes the file.
On phones the platform dialog writes the file itself and needs its contents
up front (Flet's ``save_file`` raises without ``src_bytes`` there), so the file
is made in a temporary folder first and its bytes handed to the dialog.  A
browser (server mode) downloads those bytes to the viewer's device.
"""
from __future__ import annotations

import asyncio
import os
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, TypeVar

import flet as ft

from ...config import app_config
from ...presentation.history import library_text
from .notify import notice

T = TypeVar("T")


async def save_made_file(shell, write: Callable[[str], Awaitable[T]], *, dialog_title: str, file_name: str,
                         extensions: list[str], **picker_options: Any) -> tuple[str, T] | None:
    """``write(path)`` makes the file; returns ``(where it was saved, what write returned)``, None if cancelled."""
    picker = ft.FilePicker()
    options = dict(dialog_title=dialog_title, file_name=file_name, allowed_extensions=extensions,
                   file_type=ft.FilePickerFileType.CUSTOM, **picker_options)
    if shell.caps.desktop and shell.caps.native:
        path = await picker.save_file(**options)
        if not path:
            return None
        return path, await write(path)
    with tempfile.TemporaryDirectory(prefix="iwaratool-save-") as folder:
        made = os.path.join(folder, file_name)
        result = await write(made)
        data = await asyncio.to_thread(Path(made).read_bytes)
        options.pop("initial_directory", None)  # a desktop folder means nothing to the phone's dialog
        path = await picker.save_file(src_bytes=data, **options)
    if shell.caps.web:
        return file_name, result  # the browser saved it among its downloads (no path comes back)
    if not path:
        return None
    return path, result


async def export_csv(shell, write: Callable[[str], Awaitable[int]], file_name: str) -> None:
    """``save_made_file`` for a list as CSV, and a notice of how it went; ``write`` returns the number of rows."""
    try:
        saved = await save_made_file(shell, write, dialog_title=library_text.export_title(), file_name=file_name,
                                     extensions=["csv"], initial_directory=app_config.app_data_dir)
    except (OSError, ValueError) as exc:
        notice(shell.page, "error", library_text.export_failed_title(), str(exc))
        return
    if saved:
        path, count = saved
        notice(shell.page, "success", *library_text.exported_notice(count, path))
