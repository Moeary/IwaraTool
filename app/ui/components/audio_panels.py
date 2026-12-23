"""What the audio player's full view shows beside the controls: subtitles, cover, queue or bookmarks."""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from ..icons import AppIcon
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space
from . import lyrics_view
from .audio_controls import clock
from .audio_lyrics import LINE_SIZE, MemoLyricList, play_from, way_back_label
from .audio_subtitle_sheet import device_file_label, open_device_subtitle, open_subtitles
from .cover import Cover
from .time_marks import MarkList

LYRIC_ROW = 34  # the least a line of the subtitle panel takes


def lyrics_panel(shell, width: float, height: float) -> ft.Control:
    """The track's subtitles, with the way to other files and their timing in the corner."""
    if not shell.audio.state.lyrics:
        return _no_lyrics(shell, height)
    return ft.Stack(width=width, height=height, controls=[
        ft.Container(left=0, right=0, top=0, content=_lines(shell, width, height)),
        ft.Container(right=Space.XS, top=0, content=ft.IconButton(
            icon=AppIcon.TUNE, icon_color=palette_for(shell.page).on_surface_variant,
            tooltip=tr("Subtitle file and timing", "更换字幕与调整时间", "字幕ファイルとタイミング"),
            on_click=lambda _e: open_subtitles(shell))),
    ])


def _lines(shell, width: float, height: float) -> ft.Control:
    state = shell.audio.state
    palette = palette_for(shell.page)
    if lyrics_view.available(shell.caps):
        lines = state.lyrics

        async def picked(event) -> None:
            line = int(event.data)
            if 0 <= line < len(lines):
                await play_from(shell.audio, lines, line)

        return lyrics_view.LyricsView(
            key=f"lyrics:{state.serial}:{state.index}", height=height, lines=lyrics_view.encoded(state.lyrics),
            active=state.lyric, near=state.near, text_size=LINE_SIZE + 2,
            blur=shell.caps.desktop, accent=palette.primary, color=palette.on_surface,
            chip_color=palette.primary_container, on_chip_color=palette.on_primary_container,
            back_label=way_back_label(), on_play_from=picked)
    return MemoLyricList(state.lyrics, state.lyric, state.near, width, height,
                         (palette.primary, palette.on_surface, shell.state.language),
                         key=f"lyrics:{state.serial}:{state.index}")


def _no_lyrics(shell, height: float) -> ft.Control:
    """Why there are no lines, and where to take some from."""
    state = shell.audio.state
    palette = palette_for(shell.page)
    track = shell.audio.track
    loading = False
    if state.lyrics_state == "failed":
        text = tr("Subtitles did not load. Play the track again to retry.", "字幕加载失败，重新播放该音轨可重试。",
                  "字幕を読み込めませんでした。トラックを再生し直すと再試行します。")
    elif track and track.subtitle and not state.lyrics_state:
        text, loading = tr("Loading subtitles…", "正在加载字幕…", "字幕を読み込み中…"), True
    else:
        text = tr("No subtitles for this track", "此音轨没有字幕", "このトラックには字幕がありません")
    others = shell.audio.subtitle_files()
    ways = [] if loading else [
        *([ft.FilledTonalButton(content=tr("Choose from this work", "从作品里选字幕", "作品の字幕から選ぶ"),
                                icon=AppIcon.SUBTITLES, on_click=lambda _e: open_subtitles(shell))] if others else []),
        ft.OutlinedButton(content=device_file_label(), icon=AppIcon.FOLDER_OPEN,
                          on_click=lambda _e: shell.page.run_task(open_device_subtitle, shell))]
    return ft.Container(height=height, alignment=ft.Alignment.CENTER, content=ft.Column(
        tight=True, spacing=Space.MD, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Text(text, text_align=ft.TextAlign.CENTER,
                    style=text_style(TYPE.body, color=palette.on_surface_variant)), *ways]))


def _queue_rows(shell) -> list[ft.Control]:
    session = shell.audio
    state = session.state
    palette = palette_for(shell.page)
    rows = []
    for index, track in enumerate(state.tracks):
        active = index == state.index
        rows.append(ft.Container(
            border_radius=Radius.CONTROL, bgcolor=palette.primary_container if active else None,
            padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=Space.SM),
            on_click=lambda _e, index=index: shell.page.run_task(session.jump, index),
            content=ft.Row(spacing=Space.SM, controls=[
                ft.Icon(AppIcon.NOW_PLAYING if active else AppIcon.AUDIO, size=Size.ICON_SM,
                        color=palette.primary if active else palette.on_surface_variant),
                ft.Text(track.title, style=text_style(TYPE.body), expand=True, max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS),
                *([ft.Icon(AppIcon.SUBTITLES, size=Size.ICON_SM, color=palette.on_surface_variant)]
                  if track.subtitle else []),
                ft.Text(clock(int(track.duration * 1000)) if track.duration else "",
                        style=text_style(TYPE.meta, color=palette.on_surface_variant)),
            ]),
        ))
    return rows


def panel_choice(shell, *, cover: bool) -> str:
    """What the full view shows: the panel chosen, else subtitles when the track has them, else the
    cover (``cover``: this view has a panel for it; the wide one shows it beside the panel) or the queue."""
    chosen = shell.audio.state.panel
    if chosen and (chosen != "cover" or cover):
        return chosen
    return "lyrics" if shell.audio.has_subtitle else "cover" if cover else "queue"


def panel_choices(shell) -> list[tuple[str, object, str]]:
    count = len(shell.audio.state.tracks)
    return [("lyrics", AppIcon.SUBTITLES, tr("Subtitles", "字幕", "字幕")),
            ("queue", AppIcon.PLAYLIST, tr(f"Queue ({count})", f"队列（{count}）", f"キュー（{count}）")),
            ("marks", AppIcon.MARKS, tr("Bookmarks", "书签", "ブックマーク"))]


def panel_tabs(shell, chosen: str) -> ft.Control:
    return ft.SegmentedButton(
        selected=[chosen], show_selected_icon=False,
        segments=[ft.Segment(value=value, icon=ft.Icon(icon), label=label) for value, icon, label in panel_choices(shell)],
        on_change=lambda e: shell.audio.set_panel((list(e.control.selected or []) or [chosen])[0]),
    )


def panel_body(shell, chosen: str, width: float, height: float) -> ft.Control:
    """Subtitles, the queue, the bookmarks or the cover, ``height`` tall."""
    session = shell.audio
    if chosen == "lyrics":
        return lyrics_panel(shell, width, height)
    if chosen == "cover":
        other = "lyrics" if session.has_subtitle else "queue"
        side = max(80.0, min(420.0, width - 2 * Space.XXL, height - 2 * Space.LG))
        return ft.Container(height=height, alignment=ft.Alignment.CENTER, content=ft.Container(
            border_radius=Radius.CARD, on_click=lambda _e: session.set_panel(other),
            shadow=ft.BoxShadow(blur_radius=32, color=ft.Colors.with_opacity(0.3, ft.Colors.BLACK),
                                offset=ft.Offset(0, 8)),
            content=Cover("video", session.state.work_key, session.state.cover, side, aspect=1, radius=Radius.CARD,
                          icon=AppIcon.AUDIO)))
    inner = min(width - 2 * Space.LG, Size.FORM_MAX_WIDTH)
    if chosen == "marks":
        track = session.track

        async def seek(mark) -> None:
            await session.seek_to(mark.position_ms)

        body: ft.Control = MarkList((track.key,) if track else (), seek, session.add_mark, height=height)
    else:
        body = ft.ListView(spacing=2, controls=_queue_rows(shell))
    return ft.Container(height=height, alignment=ft.Alignment.TOP_CENTER,
                        content=ft.Container(width=inner, height=height, content=body))
