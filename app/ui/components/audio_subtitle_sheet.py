"""The audio player's subtitle sheet: another file of the work, one of the device, lines moved in time, and the way
to their translation."""
from __future__ import annotations

import flet as ft

from ...core.asmr import SUBTITLE_EXTENSIONS
from ...core.asmr.lyrics import MAX_BYTES
from ...i18n import tr
from ..icons import AppIcon
from ..services.dialogs import component_content
from ..services.notify import notice
from ..services.pickers import pick_file_data
from ..stores.app_state import subscribe, use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space
from .ai_service import translation_name
from .translation_sheet import offered, open_translation

STEPS = (-5000, -500, 500, 5000)


def subtitles_title() -> str:
    return tr("Subtitles", "字幕", "字幕")


def device_file_label() -> str:
    return tr("Open a file from this device…", "从本机打开字幕…", "この端末の字幕を開く…")


def shift_text(shift_ms: int) -> str:
    seconds = f"{abs(shift_ms) / 1000:g}"
    if not shift_ms:
        return tr("As in the file", "按原文件时间", "ファイルどおり")
    if shift_ms < 0:
        return tr(f"{seconds} s earlier", f"提前 {seconds} 秒", f"{seconds} 秒早く")
    return tr(f"{seconds} s later", f"延后 {seconds} 秒", f"{seconds} 秒遅く")


async def open_device_subtitle(shell) -> None:
    """Pick a subtitle file of the device and show it with this track, for now."""
    session = shell.audio
    track = session.track
    try:
        picked = await pick_file_data(subtitles_title(), list(SUBTITLE_EXTENSIONS) + ["txt"], MAX_BYTES,
                                      mobile=shell.caps.mobile, page=shell.page)
    except (OSError, ValueError) as exc:
        notice(shell.page, "error", tr("Could not read the file", "无法读取文件", "ファイルを読み込めませんでした"), str(exc))
        return
    if picked is None or session.track is not track:
        return  # cancelled, or the queue moved on meanwhile: it was chosen for the track before
    name, data = picked
    if session.use_subtitle_file(name, data):
        session.show_lines()
        notice(shell.page, "success", tr(f"Showing {name}", f"正在显示 {name}", f"{name} を表示しています"),
               tr("Used for this track until the app closes.", "仅用于这条音轨，关闭应用后失效。",
                  "このトラックだけに、アプリを閉じるまで使います。"))
    else:
        notice(shell.page, "warning", tr("No timed lines in this file", "这个文件里没有带时间的字幕",
                                         "このファイルには時刻付きの字幕がありません"),
               tr("LRC, VTT, SRT and ASS can be shown.", "支持 LRC、VTT、SRT 和 ASS。", "LRC、VTT、SRT、ASS に対応しています。"))


@ft.component
def SubtitleSheet():
    shell = use_shell()
    session = shell.audio
    state = session.state
    subscribe(state)
    palette = palette_for(shell.page)
    run = shell.page.run_task
    track = session.track
    quiet = text_style(TYPE.meta, color=palette.on_surface_variant)

    async def choose(node) -> None:
        session.show_lines()
        await session.choose_subtitle(node)

    def translate() -> None:
        shell.page.pop_dialog()
        open_translation(shell)

    async def step(by: int) -> None:
        await session.shift_subtitle(session.state.shift + by)

    def option(title: str, detail: str, chosen: bool, action) -> ft.Control:
        return ft.Container(
            border_radius=Radius.CONTROL, bgcolor=palette.primary_container if chosen else None, on_click=action,
            padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.SM),
            content=ft.Row(spacing=Space.SM, controls=[
                ft.Column(spacing=0, expand=True, tight=True, controls=[
                    ft.Text(title, style=text_style(TYPE.body), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
                    *([ft.Text(detail, style=quiet, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)] if detail else [])]),
                *([ft.Icon(AppIcon.CHECK, size=Size.ICON, color=palette.primary)] if chosen else [])]))

    def step_label(ms: int) -> str:
        return f"{'−' if ms < 0 else '+'}{abs(ms) / 1000:g}"

    rows: list[ft.Control] = []
    if state.subtitle_from == "device":
        rows.append(option(state.subtitle, tr("From this device, for now", "本机文件，仅本次使用", "この端末のファイル（一時的）"),
                           True, None))
    matched = track.subtitle if track else None
    if matched is not None:
        rows.append(option(matched.title, tr("Matched by name", "按文件名自动匹配", "ファイル名で自動選択"),
                           state.subtitle_from == "auto", lambda _e: run(choose, None)))
    rows += [option(node.title, node.folder, state.subtitle_from == "work" and node.file_id == state.subtitle_id,
                    lambda _e, node=node: run(choose, node))
             for node in session.subtitle_files() if matched is None or node.file_id != matched.file_id]
    timing = [
        ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
            ft.Text(tr("Timing (seconds)", "时间调整（秒）", "タイミング（秒）"), style=text_style(TYPE.label)),
            ft.Text(shift_text(state.shift), style=text_style(TYPE.label, color=palette.primary))]),
        ft.Text(tr("Lines come too late: −. Too early: +.", "歌词偏慢按 −，偏快按 +。",
                   "字幕が遅いときは −、早いときは +。"), style=quiet),
        # The sheet hides the lines behind it: the one spoken now, to compare with what is heard.
        ft.Container(height=48, alignment=ft.Alignment.CENTER, content=ft.Text(
            state.lyrics[state.lyric].text if 0 <= state.lyric < len(state.lyrics) else "…", max_lines=2,
            text_align=ft.TextAlign.CENTER, overflow=ft.TextOverflow.ELLIPSIS,
            style=text_style(TYPE.body, color=palette.primary))),
        ft.Row(spacing=Space.XS, alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
            *[ft.OutlinedButton(content=step_label(ms), expand=True, on_click=lambda _e, ms=ms: run(step, ms),
                                style=ft.ButtonStyle(padding=0)) for ms in STEPS],
            ft.IconButton(icon=AppIcon.UNDO, tooltip=tr("Reset the timing", "恢复原时间", "元に戻す"),
                          disabled=not state.shift, on_click=lambda _e: run(session.shift_subtitle, 0))]),
    ] if state.lyrics or state.shift else []
    return ft.Column(tight=True, spacing=Space.SM, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, controls=[
        ft.Text(subtitles_title(), style=text_style(TYPE.section_title_compact)),
        *timing,
        *rows,
        *([] if rows else [ft.Text(tr("This work has no subtitle files.", "这部作品没有字幕文件。",
                                      "この作品には字幕ファイルがありません。"), style=quiet)]),
        ft.OutlinedButton(content=device_file_label(), icon=AppIcon.FOLDER_OPEN,
                          on_click=lambda _e: run(open_device_subtitle, shell)),
        *([ft.OutlinedButton(content=f"{translation_name()}…", icon=AppIcon.TRANSLATE,
                             on_click=lambda _e: translate())] if offered(shell) else []),
    ])


def open_subtitles(shell) -> None:
    shell.page.show_dialog(ft.BottomSheet(
        show_drag_handle=True, scrollable=True,
        content=ft.Container(width=Size.DIALOG_MAX_WIDTH,
                             padding=ft.Padding.only(left=Space.LG, right=Space.LG, bottom=Space.LG),
                             content=component_content(SubtitleSheet))))
