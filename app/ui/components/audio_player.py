"""The audio player: a bar over every page while a work's queue plays, and its expanded view.

The bar shows the cover, the track (or the subtitle line now showing), the
previous / play / next buttons and the progress; the expand button opens the
full view: a large cover, the seek bar, the subtitle lines scrolling with the
track and the queue.  The one player (flet-video playing sound only) stays
mounted in the same place in either view, so neither re-opens the file.
"""
from __future__ import annotations

import flet as ft
import flet_video as ftv

from ...core.asmr.lyrics import begun_at
from ...i18n import tr
from ...presentation.formatting import _format_duration
from .. import layout, routes
from ..icons import AppIcon, StateIcon, volume_icon
from ..platform import privacy
from ..services.media_urls import browser_src
from ..stores.app_state import subscribe, use_shell
from ..stores.floating_lyrics import view_of
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space
from .ab_loop import loop_label, loop_text
from . import lyrics_view
from .audio_lyrics import MemoLyricList
from .cover import Cover
from .player import SLEEP_END_OF_VIDEO, SLEEP_MINUTES, set_sleep_timer, sleep_choice
from .player_controls import PlayerVideo
from .time_marks import MarkList, use_marks

BAR_WIDTH = 620
MARGIN = Space.MD
BAR_CLEARANCE = 88  # phones: above the bottom navigation bar


def _time(ms: int) -> str:
    return _format_duration(max(0, ms) / 1000)


def _player(shell) -> ft.Control:
    """The hidden player: sound only, one per queue (``serial``)."""
    session = shell.audio
    state = session.state
    page = shell.page
    pip = shell.caps.picture_in_picture

    async def track_changed(e) -> None:
        try:
            index = int(e.data)
        except (TypeError, ValueError):
            return
        await session.track_changed(index)

    async def completed(e) -> None:
        try:
            done = await e.control.is_completed()
        except Exception:
            done = False
        if done:
            await session.completed()

    async def loaded(_e) -> None:
        await session.loaded()

    async def duration(_e) -> None:
        await session.duration_known()

    async def media_command(e) -> None:
        # Previous / next from the notification, the lock screen or a headset: the queue's own rules.
        if e.data in ("previous", "next"):
            await session.step(-1 if e.data == "previous" else 1)
        elif e.data == "lyrics_lock":
            await shell.lyrics.lock()
        elif e.data == "lyrics_off":
            await shell.lyrics.turn_off()

    track = session.track
    loop = state.loop
    if (loop == "one" or loop == "all" and len(state.sources) == 1) and sleep_choice(page) == SLEEP_END_OF_VIDEO:
        loop = "off"  # "end of this track" waits for the track to end: looping it would never end it
    mode = {"one": ftv.PlaylistMode.SINGLE, "all": ftv.PlaylistMode.LOOP}.get(loop, ftv.PlaylistMode.NONE)
    video = PlayerVideo(
        key=f"audio:{state.serial}",
        playlist=[ftv.VideoMedia(browser_src(page, url)) for url in state.sources],
        title=privacy.media_title((track.title if track else "") or state.work_title or "IwaraTool"),
        media_subtitle=privacy.media_subtitle((_line(shell) if state.lyrics else "") or state.work_title),
        floating_lyrics=shell.lyrics.overlay(view_of(session)),
        has_previous=bool(state.tracks),  # back restarts the track first, like the bar's button
        has_next=state.index < len(state.tracks) - 1,
        on_media_command=media_command,
        autoplay=False,
        playlist_mode=mode,
        volume=state.volume,
        on_volume_change=lambda e: session.volume_reported(e.data),
        pause_upon_entering_background_mode=False,  # audio works are listened to with the screen off
        background_playback=pip,
        auto_picture_in_picture=False,
        wakelock=False,
        controls=None,
        width=1, height=1,
        on_load=loaded,
        on_track_change=track_changed,
        on_duration_change=duration,
        on_complete=completed,
        on_error=lambda e: session.player_error(str(e.data or "")),
    )
    session.ref.current = video
    return ft.Container(width=1, height=1, opacity=0, content=video)


def _buttons(shell, *, large: bool = False) -> list[ft.Control]:
    session = shell.audio
    state = session.state
    page = shell.page
    size = Size.ICON_LG * (1.6 if large else 1) if large else None
    play = ft.IconButton(
        icon=AppIcon.PAUSE if state.playing else AppIcon.PLAY, icon_size=size,
        tooltip=tr("Pause", "暂停", "一時停止") if state.playing else tr("Play", "播放", "再生"),
        disabled=state.loading, on_click=lambda _e: page.run_task(session.toggle))
    previous = ft.IconButton(icon=AppIcon.SKIP_PREVIOUS, tooltip=tr("Previous", "上一首", "前のトラック"),
                             disabled=state.loading, on_click=lambda _e: page.run_task(session.step, -1))
    following = ft.IconButton(icon=AppIcon.SKIP_NEXT, tooltip=tr("Next", "下一首", "次のトラック"),
                              disabled=state.loading or state.index >= len(state.tracks) - 1,
                              on_click=lambda _e: page.run_task(session.step, 1))
    if not large:
        return [previous, play, following]
    back = ft.IconButton(icon=AppIcon.REPLAY_TEN, tooltip=tr("Back 10 seconds", "后退 10 秒", "10 秒戻る"),
                         on_click=lambda _e: page.run_task(session.seek_by, -10_000))
    ahead = ft.IconButton(icon=AppIcon.FORWARD_TEN, tooltip=tr("Forward 10 seconds", "前进 10 秒", "10 秒進む"),
                          on_click=lambda _e: page.run_task(session.seek_by, 10_000))
    return [back, previous, play, following, ahead]


def _volume(shell, slider: float) -> list[ft.Control]:
    """Mute and the volume, shared with the video players."""
    session = shell.audio
    level = session.state.volume
    palette = palette_for(shell.page)
    muted = level <= 0
    return [
        ft.IconButton(icon=volume_icon(level), icon_color=palette.on_surface_variant,
                      tooltip=tr("Unmute", "取消静音", "ミュート解除") if muted else tr("Mute", "静音", "ミュート"),
                      on_click=lambda _e: session.toggle_mute()),
        ft.Slider(min=0, max=100, value=level, width=slider, padding=ft.Padding.symmetric(horizontal=Space.SM),
                  tooltip=tr(f"Volume {level:.0f}%", f"音量 {level:.0f}%", f"音量 {level:.0f}%"),
                  on_change=lambda e: session.set_volume(float(e.control.value or 0), keep=False),
                  on_change_end=lambda e: session.set_volume(float(e.control.value or 0))),
    ]


def _moments(shell) -> list[ft.Control]:
    """Repeat a part (A, B, off) and mark this moment."""
    session = shell.audio
    loop = session.loop.state
    palette = palette_for(shell.page)
    text = "A-B" if loop.on else "A-" if loop.start >= 0 else "A-B"
    return [
        ft.TextButton(content=text, tooltip=loop_label(loop), on_click=lambda _e: shell.page.run_task(session.loop.step),
                      style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=Space.SM),
                                           color=palette.primary if loop.start >= 0 else palette.on_surface_variant,
                                           bgcolor=palette.primary_container if loop.on else None)),
        ft.IconButton(icon=AppIcon.ADD_MARK, icon_color=palette.on_surface_variant,
                      tooltip=tr("Bookmark this moment", "在此处加书签", "この場面をブックマーク"),
                      on_click=lambda _e: shell.page.run_task(session.add_mark)),
    ]


def _lyrics_menu(shell) -> list[ft.Control]:
    """The floating lyrics: on or off, and what its own window cannot do while clicks go through it."""
    lyrics = shell.lyrics
    if not lyrics.available:
        return []
    state = lyrics.state
    desktop = shell.caps.desktop
    name = tr("Desktop lyrics", "桌面歌词", "デスクトップ歌詞") if desktop else \
        tr("Floating lyrics", "悬浮歌词", "フローティング歌詞")

    def item(label: str, run, *, checked=None) -> ft.PopupMenuItem:
        return ft.PopupMenuItem(content=label, checked=checked, on_click=lambda _e: lyrics.run(run))

    items = [item(name, lyrics.turn_off if state.on else lyrics.turn_on, checked=state.on)]
    if state.on:
        items += [
            item(tr("Lock (clicks go through)", "锁定（鼠标穿透）", "ロック（クリックを通す）") if desktop else
                 tr("Lock (touches go through)", "锁定（触摸穿透）", "ロック（タッチを通す）"),
                 lyrics.unlock if state.locked else lyrics.lock, checked=state.locked),
            item(tr("Show the next line", "显示下一句", "次の行も表示"), lyrics.toggle_next, checked=state.following),
            item(tr("Larger", "放大", "大きく"), lyrics.larger),
            item(tr("Smaller", "缩小", "小さく"), lyrics.smaller),
            item(tr("Change color", "换一种颜色", "色を変える"), lyrics.next_color),
            item(tr("Reset its place", "重置位置", "位置をリセット"), lyrics.reset_place),
        ]
    return [ft.PopupMenuButton(icon=AppIcon.LYRICS, tooltip=name, items=items,
                               icon_color=palette_for(shell.page).primary if state.on else None)]


def _line(shell) -> str:
    state = shell.audio.state
    if 0 <= state.lyric < len(state.lyrics):
        return state.lyrics[state.lyric].text
    track = shell.audio.track
    return track.title if track else ""


def _open_work(shell) -> None:
    key = shell.audio.state.work_key
    if key:
        shell.audio.set_expanded(False)
        shell.open(routes.route(routes.DETAIL, "video", key))


BAR_VOLUME_FROM = 520  # a narrower bar leaves the volume to the full view: the title needs the room


def _bar(shell, width: float) -> ft.Control:
    session = shell.audio
    state = session.state
    palette = palette_for(shell.page)
    track = session.track
    progress = min(1.0, max(0.0, state.position / state.duration)) if state.duration > 0 else 0
    if state.loading:
        subtitle = tr("Loading…", "正在加载…", "読み込み中…")
    elif state.error:
        subtitle = state.error
    else:
        subtitle = _line(shell) if state.lyrics else state.work_title
    return ft.Container(
        width=width, border_radius=Radius.CARD, bgcolor=palette.card,
        shadow=ft.BoxShadow(blur_radius=16, spread_radius=1, color=ft.Colors.with_opacity(0.28, ft.Colors.BLACK)),
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Column(tight=True, spacing=0, controls=[
            ft.ProgressBar(value=progress, height=2, color=palette.primary, bgcolor=ft.Colors.TRANSPARENT),
            ft.Container(
                padding=ft.Padding.only(left=Space.SM, right=Space.XXS, top=Space.XS, bottom=Space.XS),
                on_click=lambda _e: session.set_expanded(True),
                content=ft.Row(spacing=Space.SM, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                    Cover("video", state.work_key, state.cover, 44, aspect=1, radius=Radius.CHIP, icon=AppIcon.AUDIO),
                    ft.Column(spacing=0, expand=True, controls=[
                        ft.Text(track.title if track else "", style=text_style(TYPE.label), max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS),
                        ft.Text(subtitle, style=text_style(TYPE.meta, color=palette.danger.fg if state.error
                                                           else palette.on_surface_variant),
                                max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                    ]),
                    *_buttons(shell),
                    *([*_volume(shell, 96), *_lyrics_menu(shell)] if width >= BAR_VOLUME_FROM else []),
                    ft.IconButton(icon=AppIcon.CLOSE, tooltip=tr("Stop playing", "停止播放", "再生を停止"),
                                  on_click=lambda _e: session.stop()),
                ]),
            ),
        ]),
    )


LYRIC_ROW = 34  # the least a line of the subtitle panel takes


def _lyrics(shell, width: float, height: float, *, large: bool = False) -> ft.Control:
    """The track's subtitles (``audio_lyrics``), or why there are none."""
    state = shell.audio.state
    palette = palette_for(shell.page)
    if state.lyrics and lyrics_view.available(shell.caps):
        style = TYPE.section_title_compact if large else TYPE.subtitle

        async def play_from(event) -> None:
            line = int(event.data)
            if 0 <= line < len(state.lyrics):
                await shell.audio.seek_to(state.lyrics[line].start)

        return lyrics_view.LyricsView(
            key=f"lyrics:{state.serial}:{state.index}", height=height, lines=lyrics_view.encoded(state.lyrics),
            active=state.lyric, near=state.near, duration=state.duration, text_size=style.size + 2,
            blur=shell.caps.desktop, accent=palette.primary, color=palette.on_surface_variant,
            chip_color=palette.primary_container, on_chip_color=palette.on_primary_container,
            play_label=tr("Play from this line", "从这一句播放", "この行から再生"),
            back_label=tr("Back to now", "回到当前", "再生位置へ"), on_play_from=play_from)
    if state.lyrics:
        return MemoLyricList(state.lyrics, state.lyric, state.near, state.duration, width, height, large,
                             (palette.primary, palette.on_surface_variant, shell.state.language),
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
                ft.Text(_time(int(track.duration * 1000)) if track.duration else "",
                        style=text_style(TYPE.meta, color=palette.on_surface_variant)),
            ]),
        ))
    return rows


def _panel_choice(shell) -> str:
    """The side the expanded view shows: the one chosen, else subtitles when the track has them."""
    state = shell.audio.state
    if state.panel:
        return state.panel
    track = shell.audio.track
    return "lyrics" if track and track.subtitle else "queue"


def _panel_tabs(shell, chosen: str) -> ft.Control:
    session = shell.audio
    count = len(session.state.tracks)
    return ft.SegmentedButton(
        selected=[chosen], show_selected_icon=False,
        segments=[
            ft.Segment(value="lyrics", icon=ft.Icon(AppIcon.SUBTITLES), label=tr("Subtitles", "字幕", "字幕")),
            ft.Segment(value="queue", icon=ft.Icon(AppIcon.PLAYLIST),
                       label=tr(f"Queue ({count})", f"队列（{count}）", f"キュー（{count}）")),
            ft.Segment(value="marks", icon=ft.Icon(AppIcon.MARKS), label=tr("Bookmarks", "书签", "ブックマーク")),
        ],
        on_change=lambda e: session.set_panel((list(e.control.selected or []) or [chosen])[0]),
    )


def _panel(shell, width: float, height: float, *, large: bool = False) -> ft.Control:
    """Subtitles or the queue under their tabs, ``height`` tall (``large``: the side of a wide view)."""
    chosen = _panel_choice(shell)
    tabs = ft.Row(alignment=ft.MainAxisAlignment.CENTER, controls=[_panel_tabs(shell, chosen)])
    body_height = max(LYRIC_ROW * 3, height - 48 - Space.SM)
    if chosen == "lyrics":
        body: ft.Control = _lyrics(shell, width, body_height, large=large)
    elif chosen == "marks":
        track = shell.audio.track

        async def seek(mark) -> None:
            await shell.audio.seek_to(mark.position_ms)

        body = MarkList((track.key,) if track else (), seek, shell.audio.add_mark, height=body_height)
    else:
        body = ft.Container(height=body_height, content=ft.ListView(spacing=2, controls=_queue_rows(shell)))
    return ft.Column(spacing=Space.SM, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, controls=[tabs, body])


@ft.component
def SeekBar(width: float):
    """The slider follows the track unless it is being dragged."""
    shell = use_shell()
    session = shell.audio
    state = session.state
    subscribe(session.loop.state)
    track = session.track
    marks = use_marks(shell, (track.key,) if track else ())
    dragging, set_dragging = ft.use_state(None)
    duration = max(1, state.duration)
    # A drag belongs to its track: kept within this track's length when the queue moves on.
    value = max(0, min(dragging if dragging is not None else state.position, duration))

    async def done(e) -> None:
        target = int(float(e.control.value or 0))
        set_dragging(None)
        await session.seek_to(target)

    palette = palette_for(shell.page)
    middle = ""
    if dragging is not None and state.duration:  # where it would go: how far in, and what is said there
        middle = f"{_time(int(value))} · {round(value * 100 / duration)}%"
        line = begun_at(state.lyrics, int(value))
        if line >= 0:
            middle += "  " + state.lyrics[line].text
    quiet = text_style(TYPE.meta, color=palette.on_surface_variant)
    loop = session.loop.state
    if not middle:
        middle = loop_text(loop)
    room = width - 2 * SLIDER_INSET

    def at(ms: int) -> float:
        return SLIDER_INSET + room * min(1.0, max(0.0, ms / duration))

    signs: list[ft.Control] = []  # the repeated part and the marked moments, along the slider
    if loop.start >= 0 and state.duration:
        end = loop.end if loop.on else min(duration, loop.start + duration // 100)
        signs.append(ft.Container(left=at(loop.start), top=31, width=max(3.0, at(end) - at(loop.start)), height=4,
                                  border_radius=2, bgcolor=palette.warning.fg))
    if state.duration:
        signs += [ft.Container(left=at(mark.position_ms) - 3, top=30, width=6, height=6, border_radius=3,
                               bgcolor=palette.primary) for mark in marks]
    return ft.Column(spacing=0, controls=[
        ft.Stack(height=48, controls=[
            ft.Slider(min=0, max=duration, value=value, disabled=not state.duration, left=0, right=0, top=0,
                      on_change=lambda e: set_dragging(float(e.control.value or 0)), on_change_end=done),
            *signs,
        ]),
        ft.Row(spacing=Space.SM, controls=[
            ft.Text(_time(int(value)), style=quiet),
            ft.Text(middle, style=text_style(TYPE.meta, color=palette.primary), expand=True, max_lines=1,
                    text_align=ft.TextAlign.CENTER, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text(_time(state.duration), style=quiet),
        ]),
    ])


def _sleep_menu(shell) -> ft.Control:
    page = shell.page
    chosen = sleep_choice(page)

    def choose(minutes: int) -> None:
        set_sleep_timer(page, 0 if minutes == sleep_choice(page) else minutes)
        shell.audio.state.revision += 1  # the menu's checks

    items = [ft.PopupMenuItem(content=tr(f"{minutes} min", f"{minutes} 分钟", f"{minutes} 分"), checked=chosen == minutes,
                              on_click=lambda _e, minutes=minutes: choose(minutes)) for minutes in SLEEP_MINUTES]
    items.append(ft.PopupMenuItem(content=tr("End of this track", "播完本曲", "このトラックの終わり"),
                                  checked=chosen == SLEEP_END_OF_VIDEO, on_click=lambda _e: choose(SLEEP_END_OF_VIDEO)))
    return ft.PopupMenuButton(icon=AppIcon.SLEEP_TIMER, tooltip=tr("Sleep timer", "定时停止", "スリープタイマー"),
                              items=items)


SLIDER_INSET = 24  # Flutter's slider keeps this much on each side of its line
PANEL_ROOM = 300  # portrait: the cover shrinks to leave the subtitles this much
THUMBNAIL = 56


def _expanded(shell) -> ft.Control:
    """The full view: the track on one side, subtitles or the queue (tabs) on the other.

    Landscape (tablets, desktops) puts them side by side, the track centered on the left and
    the panel filling the right; portrait stacks them, the panel taking the height left over."""
    session = shell.audio
    state = session.state
    view = shell.state.layout
    track = session.track
    height = view.usable_height
    wide = view.width >= 840 and view.width > view.height
    padding_v = Space.MD
    header_height = 48
    room = height - header_height - 2 * padding_v - Space.MD  # below the header
    controls_height = 32 + 56 + 56 + 48 + 4 * Space.SM  # title, seek bar, buttons, volume
    if wide:
        cover_size = min(420.0, room - controls_height, view.width * 0.36)
    else:
        cover_size = min(340.0, view.width - 2 * Space.LG, height * 0.36, room - controls_height - Space.LG - PANEL_ROOM)
    small = cover_size < 120  # a phone: the cover sits beside the title, the rest goes to the subtitles
    if small:
        cover_size, controls_height = float(THUMBNAIL), controls_height - 32 - Space.SM
    loop_next = {"off": "all", "all": "one", "one": "off"}[state.loop]
    repeat_label = {"off": tr("Repeat: off", "循环：关", "リピート：オフ"),
                    "all": tr("Repeat: queue", "循环：列表", "リピート：キュー"),
                    "one": tr("Repeat: this track", "循环：单曲", "リピート：このトラック")}[state.loop]
    header = ft.Row(spacing=Space.XS, height=header_height, controls=[
        ft.IconButton(icon=StateIcon.EXPAND.rest, tooltip=tr("Collapse", "收起", "閉じる"),
                      on_click=lambda _e: session.set_expanded(False)),
        ft.Text(state.work_title, style=text_style(TYPE.label), expand=True, max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS),
        ft.IconButton(icon=AppIcon.OPEN_IN_NEW, tooltip=tr("Work page", "作品页", "作品ページ"),
                      on_click=lambda _e: _open_work(shell)),
        ft.IconButton(icon=AppIcon.RETRY, tooltip=repeat_label, selected=state.loop != "off",
                      on_click=lambda _e: session.set_loop(loop_next)),
        *_lyrics_menu(shell),
        _sleep_menu(shell),
        ft.IconButton(icon=AppIcon.CLOSE if wide else AppIcon.STOP, tooltip=tr("Stop playing", "停止播放", "再生を停止"),
                      on_click=lambda _e: session.stop()),
    ])
    cover = Cover("video", state.work_key, state.cover, cover_size, aspect=1,
                  radius=Radius.CHIP if small else Radius.CARD, icon=AppIcon.AUDIO)
    title = ft.Text(track.title if track else "", style=text_style(TYPE.section_title_compact), max_lines=2,
                    text_align=ft.TextAlign.START if small else ft.TextAlign.CENTER, overflow=ft.TextOverflow.ELLIPSIS)
    column = max(cover_size, 280) + Space.XL if wide else min(view.width - 2 * Space.LG, 480)
    now = ft.Column(spacing=Space.SM, tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
        *([ft.Container(width=column, content=ft.Row(spacing=Space.MD, controls=[
            cover, ft.Container(expand=True, content=title)]))] if small else [cover, title]),
        ft.Container(width=column, content=SeekBar(column, key=f"seek:{state.serial}")),
        ft.Row(alignment=ft.MainAxisAlignment.CENTER, spacing=Space.XS, controls=_buttons(shell, large=True)),
        ft.Row(alignment=ft.MainAxisAlignment.CENTER, spacing=0, controls=[
            *_volume(shell, 200 if column >= 400 else 120), ft.Container(width=Space.SM), *_moments(shell)]),
    ])
    if wide:
        side = max(cover_size, 280) + Space.XL * 2
        body: ft.Control = ft.Row(expand=True, spacing=Space.XL, controls=[
            ft.Container(width=side, alignment=ft.Alignment.CENTER, content=now),
            ft.VerticalDivider(width=1),
            ft.Container(expand=True, alignment=ft.Alignment.TOP_CENTER, content=_panel(
                shell, view.width - 2 * Space.LG - side - 2 * Space.XL - 1, room, large=True)),
        ])
    else:
        left = room - cover_size - controls_height - Space.LG
        if left >= LYRIC_ROW * 5 + 48:  # tall enough: the panel fills what is left, nothing scrolls
            body = ft.Column(expand=True, spacing=Space.LG, horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                             controls=[now, ft.Container(expand=True, content=_panel(shell, view.width - 2 * Space.LG, left))])
        else:
            body = ft.ListView(expand=True, spacing=Space.LG, controls=[
                now, _panel(shell, view.width - 2 * Space.LG, 320)])
    return ft.Container(
        left=0, right=0, top=0, bottom=0, bgcolor=palette_for(shell.page).surface,
        padding=ft.Padding.symmetric(horizontal=Space.LG, vertical=padding_v),
        content=ft.Column(expand=True, spacing=Space.MD, controls=[header, body]),
    )


@ft.component
def AudioHost():
    shell = use_shell()
    session = shell.audio
    state = session.state
    subscribe(state)
    subscribe(shell.lyrics.state)
    subscribe(session.loop.state)
    playing = bool(state.tracks) and not state.loading
    line = view_of(session)
    ft.use_effect(lambda: shell.lyrics.sync(playing, line), [playing, line])
    if not state.tracks:
        return ft.Container(visible=False)
    view = shell.state.layout
    player = [_player(shell)] if state.sources else []
    if state.expanded:
        visible = _expanded(shell)
    else:
        width = min(BAR_WIDTH, view.width - 2 * MARGIN)
        bottom = BAR_CLEARANCE if view.nav_mode == layout.NAV_BAR and not shell.secondary_page() else MARGIN
        visible = ft.Container(right=MARGIN, bottom=bottom, content=_bar(shell, width))
    # The player first and always at the same place: switching views keeps it (and the sound) going.
    return ft.Stack(expand=True, controls=[*[ft.Container(left=0, top=0, content=p) for p in player], visible])
