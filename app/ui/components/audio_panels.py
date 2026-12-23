"""What the audio player's full view shows beside the controls: subtitles, cover, queue or bookmarks."""
from __future__ import annotations

import flet as ft

from ...i18n import tr
from ..icons import AppIcon
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space
from . import lyrics_view
from .audio_controls import clock
from .audio_lyrics import LINE_SIZE, MemoLyricList, way_back_label
from .cover import Cover
from .time_marks import MarkList


LYRIC_ROW = 34  # the least a line of the subtitle panel takes


def lyrics_panel(shell, width: float, height: float) -> ft.Control:
    """The track's subtitles (``audio_lyrics``), or why there are none."""
    state = shell.audio.state
    palette = palette_for(shell.page)
    if state.lyrics and lyrics_view.available(shell.caps):
        async def play_from(event) -> None:
            line = int(event.data)
            if 0 <= line < len(state.lyrics):
                await shell.audio.play_at(state.lyrics[line].start)

        return lyrics_view.LyricsView(
            key=f"lyrics:{state.serial}:{state.index}", height=height, lines=lyrics_view.encoded(state.lyrics),
            active=state.lyric, near=state.near, text_size=LINE_SIZE + 2,
            blur=shell.caps.desktop, accent=palette.primary, color=palette.on_surface,
            chip_color=palette.primary_container, on_chip_color=palette.on_primary_container,
            back_label=way_back_label(), on_play_from=play_from)
    if state.lyrics:
        return MemoLyricList(state.lyrics, state.lyric, state.near, width, height,
                             (palette.primary, palette.on_surface, shell.state.language),
                             key=f"lyrics:{state.serial}:{state.index}")
    track = shell.audio.track
    if state.lyrics_state == "failed":
        text = tr("Subtitles did not load. Play the track again to retry.", "字幕加载失败，重新播放该音轨可重试。",
                  "字幕を読み込めませんでした。トラックを再生し直すと再試行します。")
    elif track and track.subtitle and not state.lyrics_state:
        text = tr("Loading subtitles…", "正在加载字幕…", "字幕を読み込み中…")
    else:
        text = tr("No subtitles for this track", "此音轨没有字幕", "このトラックには字幕がありません")
    return ft.Container(height=height, alignment=ft.Alignment.CENTER,
                        content=ft.Text(text, style=text_style(TYPE.meta, color=palette.on_surface_variant)))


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
    track = shell.audio.track
    return "lyrics" if track and track.subtitle else "cover" if cover else "queue"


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
        other = "lyrics" if session.track and session.track.subtitle else "queue"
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
