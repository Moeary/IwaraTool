"""Pick a folder, a file or where to save one — on the device Python runs on.

Desktop and phone apps use the system's dialogs (``ft.FilePicker``).  In
server mode those would name files on the viewer's device, which the server
cannot open, so a dialog of the app's own browses the server's folders
instead (``presentation/server_files.py``).
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import flet as ft

from ...config import app_config
from ...i18n import tr
from ...logging_setup import get_logger
from ...paths import app_data_dir
from ...presentation import server_files
from ..icons import AppIcon
from ..platform.capabilities import HOST_SERVER, current_host
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space

logger = get_logger(__name__)

LIST_HEIGHT = 340


def _server(page: ft.Page) -> bool:
    return bool(getattr(page, "web", False)) and current_host() == HOST_SERVER


def _page(page: ft.Page | None) -> ft.Page:
    return page if page is not None else ft.context.page


async def pick_directory(title: str, initial: str = "", *, page: ft.Page | None = None) -> str:
    """A folder path, '' when cancelled."""
    page = _page(page)
    if _server(page):
        return await browse(page, title, initial=initial, mode="folder")
    return str(await ft.FilePicker().get_directory_path(dialog_title=title, initial_directory=initial or None) or "")


async def pick_file(title: str, extensions: list[str] | None = None, initial: str = "", *,
                    page: ft.Page | None = None) -> str:
    """A file path, '' when cancelled."""
    page = _page(page)
    if _server(page):
        return await browse(page, title, initial=initial, mode="file", extensions=tuple(extensions or ()))
    kind = ft.FilePickerFileType.CUSTOM if extensions else ft.FilePickerFileType.ANY
    files = await ft.FilePicker().pick_files(dialog_title=title, file_type=kind, allowed_extensions=extensions,
                                             initial_directory=initial or None)
    return str(files[0].path or "") if files else ""


async def pick_file_data(title: str, extensions: list[str], limit: int, *, mobile: bool, pictures: bool = False,
                         page: ft.Page | None = None) -> tuple[str, bytes] | None:
    """A small file of the device the viewer holds (a browser's too, in server mode): its name and contents,
    None when cancelled; ``ValueError`` over ``limit`` bytes, or from a browser that did not open its dialog.
    ``pictures``: a phone shows its photos."""
    page = _page(page)
    web = bool(getattr(page, "web", False))
    local = not web and not mobile
    # Phones know no type for .lrc and would grey those files out: any file can be picked there.
    kind = ft.FilePickerFileType.CUSTOM
    if mobile:
        kind = ft.FilePickerFileType.IMAGE if pictures else ft.FilePickerFileType.ANY
    try:
        files = await ft.FilePicker().pick_files(dialog_title=title, file_type=kind, with_data=not local,
                                                 allowed_extensions=None if mobile else extensions)
    except RuntimeError as exc:
        if not web:
            raise
        # Safari opens it only in the moment after a tap, which a slow connection can miss.
        logger.info("The browser's file dialog did not open: %s", exc)
        raise ValueError(tr("The browser did not open its file dialog. Try again, or use another browser.",
                            "浏览器没有打开文件选择窗口。请再试一次，或换一个浏览器。",
                            "ブラウザーがファイル選択画面を開きませんでした。もう一度試すか、別のブラウザーを使ってください。")) from exc
    if not files:
        return None
    file = files[0]
    too_large = ValueError(tr("The file is too large.", "文件太大。", "ファイルが大きすぎます。"))
    if file.size and file.size > limit:
        raise too_large
    data = file.bytes
    if data is None:
        if not file.path or web:
            raise ValueError(tr("The file could not be read.", "无法读取该文件。", "ファイルを読み取れませんでした。"))
        data = await asyncio.to_thread(_read, file.path, limit + 1)
    if len(data) > limit:
        raise too_large
    return file.name, data


def _read(path: str, limit: int) -> bytes:
    with open(path, "rb") as handle:
        return handle.read(limit)


async def pick_save_path(title: str, file_name: str, initial_directory: str = "",
                         extensions: list[str] | None = None, *, page: ft.Page | None = None) -> str:
    """Where to write a new file, '' when cancelled."""
    page = _page(page)
    if _server(page):
        return await browse(page, title, initial=initial_directory, mode="save", file_name=file_name,
                            extensions=tuple(extensions or ()))
    kind = ft.FilePickerFileType.CUSTOM if extensions else ft.FilePickerFileType.ANY
    return str(await ft.FilePicker().save_file(dialog_title=title, file_name=file_name or None,
                                               initial_directory=initial_directory or None, file_type=kind,
                                               allowed_extensions=extensions) or "")


async def browse(page: ft.Page, title: str, *, initial: str = "", mode: str = "folder",
                 extensions: tuple[str, ...] = (), file_name: str = "") -> str:
    """The server folder browser; ``mode`` is folder, file or save."""
    loop = asyncio.get_running_loop()
    answer: asyncio.Future[str] = loop.create_future()
    palette = palette_for(page)
    download_dir = str(app_config.download_dir or "")
    start = await asyncio.to_thread(server_files.start_folder, initial, [download_dir, str(app_data_dir())])
    places = await asyncio.to_thread(server_files.shortcuts, download_dir, str(app_data_dir()), _extra_roots())
    path_field = ft.TextField(value=str(start), dense=True, expand=True, text_style=text_style(TYPE.meta),
                              label=tr("Folder on the server", "服务器上的文件夹", "サーバー上のフォルダー"))
    name_field = ft.TextField(value=file_name, dense=True, label=tr("File name", "文件名", "ファイル名"),
                              visible=mode == "save")
    entries = ft.ListView(height=LIST_HEIGHT, spacing=0)
    status = ft.Text("", style=text_style(TYPE.meta, color=palette.on_surface_variant))
    current: dict[str, Path] = {"folder": start}

    def done(value: str) -> None:
        if not answer.done():
            answer.set_result(value)
        page.pop_dialog()

    def row(icon, label: str, on_click) -> ft.Control:
        return ft.ListTile(leading=ft.Icon(icon, size=20), title=ft.Text(label, style=text_style(TYPE.body)),
                           dense=True, on_click=on_click)

    async def show(folder: Path) -> None:
        listing = await asyncio.to_thread(server_files.list_folder, folder, files=mode != "folder",
                                          extensions=extensions)
        current["folder"] = listing.folder
        path_field.value = str(listing.folder)
        controls: list[ft.Control] = []
        parent = listing.folder.parent
        if parent != listing.folder:
            controls.append(row(AppIcon.FOLDER_UP, "..", lambda _e, p=parent: page.run_task(show, p)))
        for sub in listing.folders:
            controls.append(row(AppIcon.FOLDER, sub.name, lambda _e, p=sub: page.run_task(show, p)))
        for file in listing.files:
            if mode == "file":
                controls.append(row(AppIcon.FILE, file.name, lambda _e, p=file: done(str(p))))
            else:
                controls.append(row(AppIcon.FILE, file.name, lambda _e, p=file: _take_name(p)))
        entries.controls = controls
        status.value = listing.error or (tr("Showing the first entries only.", "仅显示前面的条目。",
                                            "先頭の項目のみ表示しています。") if listing.truncated else "")
        page.update()

    def _take_name(file: Path) -> None:
        name_field.value = file.name
        name_field.update()

    def confirm(_event=None) -> None:
        folder = Path(path_field.value or str(current["folder"])).expanduser()
        if mode == "folder":
            done(str(folder))
        elif mode == "save":
            name = (name_field.value or "").strip()
            if name:
                done(str(folder / name))

    path_field.on_submit = lambda _e: page.run_task(show, Path(path_field.value or "/").expanduser())
    chips = ft.Row(wrap=True, spacing=Space.XS, run_spacing=Space.XS, controls=[
        ft.TextButton(content=label, icon=AppIcon.FOLDER_OPEN, on_click=lambda _e, p=path: page.run_task(show, p))
        for label, path in places])
    actions: list[ft.Control] = [ft.TextButton(content=tr("Cancel", "取消", "キャンセル"), on_click=lambda _e: done(""))]
    if mode != "file":
        actions.append(ft.FilledButton(
            content=tr("Use this folder", "选择此文件夹", "このフォルダーを使う") if mode == "folder" else tr("Save", "保存", "保存"),
            on_click=confirm))
    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text(title, style=text_style(TYPE.section_title_compact)),
        content=ft.Container(width=Size.DIALOG_MAX_WIDTH, content=ft.Column(tight=True, spacing=Space.SM, controls=[
            chips, ft.Row(controls=[path_field]), ft.Container(content=entries, border_radius=8,
                                                               bgcolor=palette.field), status, name_field])),
        actions=actions,
        on_dismiss=lambda _e: answer.done() or answer.set_result(""),
    )
    page.show_dialog(dialog)
    await show(start)
    return await answer


def _extra_roots() -> list[str]:
    import os

    text = os.environ.get("IWARATOOL_WEB_ROOTS", "")
    return [p.strip() for chunk in text.split(os.pathsep) for p in chunk.split(";") if p.strip()]
