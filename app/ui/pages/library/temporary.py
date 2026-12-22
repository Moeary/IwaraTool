"""``/library/temp``: the temporary copies (search and detail downloads kept out of the history).

A row opens the video's page, which plays the copy; files can be deleted one by
one, selected, or all at once.  The library itself lists history records only.
"""
from __future__ import annotations

import time

import flet as ft

from ....presentation.media.video_actions import save_to_device_label
from ...services.media_urls import save_to_device
from ....i18n import tr
from ....presentation.tools.common import format_bytes
from ... import layout, routes
from ...components.back_step import use_back_step
from ...components.cover import Cover
from ...components.page_frame import PageFrame
from ...icons import AppIcon
from ...services.dialogs import confirm
from ...services.images import SUBSCRIPTION
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space

TEMP_PART = "temp"  # /library/temp (history ids are never this short)
THUMB_W = 112


def title_text() -> str:
    return tr("Temporary files", "临时文件", "一時ファイル")


def _summary(count: int, size: int) -> str:
    return tr(f"{count} file(s) · {format_bytes(size)} — not in the history; downloading the same video "
              "with another rule is not affected.",
              f"{count} 个文件 · {format_bytes(size)}　不计入历史记录，也不影响之后用其他规则（如按作者批量）下载同一视频。",
              f"{count} 件 · {format_bytes(size)}　履歴には入らず、別のルールでの再ダウンロードにも影響しません。")


async def _delete(shell, paths: list[str]) -> None:
    store = shell.library.temporary
    if not paths:
        return
    size = store.total_size(paths)
    if not await confirm(shell.page, tr("Delete temporary files", "删除临时文件", "一時ファイルを削除"),
                         tr(f"Delete {len(paths)} file(s) ({format_bytes(size)})?",
                            f"删除 {len(paths)} 个文件（{format_bytes(size)}）？",
                            f"{len(paths)} 件（{format_bytes(size)}）を削除しますか？"),
                         confirm_label=tr("Delete", "删除", "削除"), danger=True):
        return
    deleted, errors = await store.delete(paths)
    if errors:
        notice(shell.page, "warning", tr(f"Deleted {deleted}", f"已删除 {deleted} 个", f"{deleted} 件削除"),
               "\n".join(errors[:5]))
    else:
        notice(shell.page, "success", tr(f"Deleted {deleted} file(s)", f"已删除 {deleted} 个文件", f"{deleted} 件削除しました"))


def _open(shell, copy: dict) -> None:
    video_id = str(copy.get("video_id", "") or "")
    if video_id:
        shell.open(routes.route(routes.DETAIL, "video", video_id))  # plays the copy (video_player.downloaded_copy)
    elif shell.caps.open_downloads:
        shell.page.run_task(_reveal, shell, copy)


async def _reveal(shell, copy: dict) -> None:
    ok, message = await shell.library.temporary.open_folder(str(copy["path"]))
    if not ok:
        notice(shell.page, "warning", tr("Cannot open", "无法打开", "開けません"), message)


def _row(shell, copy: dict, selecting: bool, selected: bool, compact: bool) -> ft.Control:
    store = shell.library.temporary
    palette = palette_for(shell.page)
    path = str(copy["path"])
    video_id = str(copy.get("video_id", "") or "")
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(copy.get("mtime", 0) or 0)))
    meta = "  ·  ".join(part for part in (format_bytes(int(copy.get("size", 0) or 0)), when, video_id) if part)
    menu = ft.PopupMenuButton(icon=AppIcon.MORE, tooltip=tr("More", "更多", "その他"), items=[
        *([ft.PopupMenuItem(content=tr("Play", "播放", "再生"), icon=AppIcon.PLAY, on_click=lambda _e: _open(shell, copy))]
          if video_id else []),
        *([ft.PopupMenuItem(content=tr("Show in folder", "打开所在文件夹", "フォルダーを開く"), icon=AppIcon.FOLDER_OPEN,
                            on_click=lambda _e: shell.page.run_task(_reveal, shell, copy))] if shell.caps.open_downloads else []),
        *([ft.PopupMenuItem(content=save_to_device_label(), icon=AppIcon.SAVE_TO_DEVICE,
                            on_click=lambda _e: shell.page.run_task(save_to_device, shell.page, path))]
          if shell.caps.save_to_device else []),
        ft.PopupMenuItem(content=tr("Select", "选择", "選択"), icon=AppIcon.SELECT_ALL, on_click=lambda _e: store.toggle(path)),
        ft.PopupMenuItem(),
        ft.PopupMenuItem(content=tr("Delete file", "删除文件", "ファイルを削除"), icon=AppIcon.DELETE,
                         on_click=lambda _e: shell.page.run_task(_delete, shell, [path])),
    ])
    thumb = THUMB_W * (0.75 if compact else 1)
    return ft.Container(
        padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=Space.XS),
        border_radius=Radius.CONTROL,
        bgcolor=palette.primary_container if selected else None,
        on_click=lambda _e: store.toggle(path) if selecting else _open(shell, copy),
        on_long_press=lambda _e: store.toggle(path),
        content=ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            *([ft.Checkbox(value=selected, on_change=lambda _e: store.toggle(path))] if selecting else []),
            Cover(SUBSCRIPTION if video_id else "video", video_id or path, "", thumb, radius=Radius.CHIP,
                  icon=AppIcon.VIDEO, progress_id=video_id),
            ft.Column(spacing=2, expand=True, controls=[
                ft.Text(str(copy.get("title", "") or copy.get("name", "")), style=text_style(TYPE.card_title),
                        max_lines=2, overflow=ft.TextOverflow.ELLIPSIS, tooltip=path),
                ft.Text(meta, style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS),
            ]),
            menu,
        ]),
    )


@ft.component
def TemporaryPage():
    shell = use_shell()
    store = shell.library.temporary
    state = store.state
    subscribe(state)
    palette = palette_for(shell.page)
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT
    ft.use_effect(lambda: shell.page.run_task(store.load), [])
    selecting = bool(state.selected)
    use_back_step(shell, selecting, store.clear_selection)
    actions: list[ft.Control] = [
        ft.IconButton(icon=AppIcon.REFRESH, tooltip=tr("Reload", "重新读取", "再読み込み"), disabled=state.loading,
                      on_click=lambda _e: shell.page.run_task(store.load)),
        ft.IconButton(icon=AppIcon.DELETE, tooltip=tr("Delete all", "全部删除", "すべて削除"), disabled=not state.copies,
                      on_click=lambda _e: shell.page.run_task(_delete, shell, [c["path"] for c in state.copies])),
    ]
    top: list[ft.Control] = []
    if state.copies:
        top.append(ft.Text(_summary(len(state.copies), store.total_size()), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS,
                           style=text_style(TYPE.meta, color=palette.on_surface_variant)))
    if state.error:
        top.append(ft.Text(state.error, style=text_style(TYPE.meta, color=palette.danger.fg), selectable=True))
    if selecting:
        count = len(state.selected)
        top.append(ft.Row(spacing=Space.SM, scroll=ft.ScrollMode.AUTO, controls=[
            ft.Text(tr(f"{count} selected", f"已选 {count} 项", f"{count} 件選択"), style=text_style(TYPE.label)),
            ft.FilledTonalButton(content=tr(f"Delete ({count})", f"删除（{count}）", f"削除（{count}）"), icon=AppIcon.DELETE,
                                 on_click=lambda _e: shell.page.run_task(_delete, shell, sorted(state.selected))),
            ft.TextButton(content=tr("Select all", "全选", "すべて選択"), icon=AppIcon.SELECT_ALL, on_click=lambda _e: store.select_all()),
            ft.TextButton(content=tr("Clear selection", "取消选择", "選択を解除"), icon=AppIcon.CLOSE,
                          on_click=lambda _e: store.clear_selection()),
        ]))
    if not state.loaded:
        body: ft.Control = ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
    elif not state.copies:
        body = ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.Column(
            tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=Space.MD, controls=[
                ft.Icon(AppIcon.EMPTY, size=Size.ICON_LG * 2, color=palette.on_surface_variant),
                ft.Text(tr("No temporary files. Downloads from Search and video pages land here by default.",
                           "没有临时文件。搜索页和视频页默认用“临时下载”规则，下载的文件会出现在这里。",
                           "一時ファイルはありません。検索と動画ページのダウンロードは既定でここに入ります。"),
                        style=text_style(TYPE.body), text_align=ft.TextAlign.CENTER),
            ]))
    else:
        body = ft.ListView(expand=True, spacing=Space.XS, build_controls_on_demand=True,
                           padding=ft.Padding.only(bottom=Space.XL),
                           controls=[_row(shell, copy, selecting, copy["path"] in state.selected, compact)
                                     for copy in state.copies])
    return PageFrame(title=title_text(), body=ft.Column(expand=True, spacing=Space.SM, controls=[*top, body]),
                     actions=actions, max_width=layout.MAX_WIDTH_FORM)
