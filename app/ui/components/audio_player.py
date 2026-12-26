"""The audio player: a bar over every page while a work's queue plays, and its expanded view.

The bar shows the cover, the track (or the subtitle line now showing), the
previous / play / next buttons and the progress; tapping it opens the full
view (``audio_view.py``): the cover in the middle with the subtitles under it, or
beside them in a wide window, and the controls within reach at the bottom.  The one
player (flet-video playing sound only) stays mounted in the same place in either
view, so neither re-opens the file.
"""
from __future__ import annotations

import flet as ft
import flet_video as ftv

from ...i18n import tr
from .. import layout
from ..icons import AppIcon
from ..platform import privacy
from ..services.media_urls import browser_src
from ..services.notify import set_player
from ..stores.app_state import subscribe, use_shell
from ..stores.floating_lyrics import view_of
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Space
from .audio_controls import floating_menu, spoken_line, transport_buttons, volume_controls
from .audio_view import full_view, room_of_controls
from .cover import Cover
from .media_artwork import use_artwork
from .player_controls import PlayerVideo
from .sleep_timer import SLEEP_END_OF_VIDEO, sleep_choice

BAR_WIDTH = 620
BAR_HEIGHT = 58  # at most: its buttons on a touch screen, and the line of progress
MARGIN = Space.MD
BAR_CLEARANCE = 88  # phones: above the bottom navigation bar


def _player(shell, artwork: str) -> ft.Control:
    """The hidden player: sound only, one per queue (``serial``)."""
    session = shell.audio
    state = session.state
    page = shell.page
    pip = shell.caps.picture_in_picture

    async def track_changed(e) -> None:
        await session.track_changed(e.index)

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
        title=privacy.media_title((track.name if track else "") or state.work_title or "IwaraTool"),
        media_subtitle=privacy.media_subtitle((spoken_line(shell) if state.lyrics else "") or state.work_title),
        media_artwork=artwork,
        floating_lyrics=shell.lyrics.overlay(view_of(session)),
        has_previous=bool(state.tracks),  # back restarts the track first, like the bar's button
        has_next=session.neighbour(1) >= 0,
        on_media_command=media_command,
        autoplay=False,
        playlist_mode=mode,
        playback_rate=state.rate,
        volume=state.volume * state.fade,
        on_volume_change=lambda e: session.volume_reported(e.data),
        pause_upon_entering_background_mode=False,  # audio works are listened to with the screen off
        background_playback=pip,
        auto_picture_in_picture=False,
        wakelock=False,
        controls=None,
        width=1, height=1,
        on_load=loaded,
        on_playlist_index_change=track_changed,
        on_duration_change=duration,
        on_complete=completed,
        on_error=lambda e: session.player_error(str(e.data or "")),
    )
    session.ref.current = video
    return ft.Container(width=1, height=1, opacity=0, content=video)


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
        subtitle = spoken_line(shell) if state.lyrics else state.work_title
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
                        ft.Text(track.name if track else "", style=text_style(TYPE.label), max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS),
                        ft.Text(subtitle, style=text_style(TYPE.meta, color=palette.danger.fg if state.error
                                                           else palette.on_surface_variant),
                                max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                    ]),
                    *transport_buttons(shell),
                    *([*volume_controls(shell, 96), *floating_menu(shell)] if width >= BAR_VOLUME_FROM else []),
                    ft.IconButton(icon=AppIcon.CLOSE, tooltip=tr("Stop playing", "停止播放", "再生を停止"),
                                  on_click=lambda _e: session.stop()),
                ]),
            ),
        ]),
    )


def _bar_bottom(shell) -> float:
    view = shell.state.layout
    return BAR_CLEARANCE if view.nav_mode == layout.NAV_BAR and not shell.secondary_page() else MARGIN


def _room(shell) -> tuple[float, float]:
    """What the player takes at the left and at the bottom of the window (``notify.set_player``)."""
    state = shell.audio.state
    if not state.tracks:
        return 0.0, 0.0
    return room_of_controls(shell.state.layout) if state.expanded else (0.0, _bar_bottom(shell) + BAR_HEIGHT)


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
    artwork = use_artwork(shell, state.work_key, state.cover)
    left, bottom = _room(shell)
    ft.use_effect(lambda: set_player(shell.page, left=left, bottom=bottom), [left, bottom])
    if not state.tracks:
        return ft.Container(visible=False)
    view = shell.state.layout
    player = [_player(shell, artwork)] if state.sources else []
    if state.expanded:
        visible = full_view(shell)
    else:
        visible = ft.Container(right=MARGIN, bottom=_bar_bottom(shell),
                               content=_bar(shell, min(BAR_WIDTH, view.width - 2 * MARGIN)))
    # The player first and always at the same place: switching views keeps it (and the sound) going.
    return ft.Stack(expand=True, clip_behavior=ft.ClipBehavior.NONE,
                    controls=[*[ft.Container(left=0, top=0, content=p) for p in player], visible])
