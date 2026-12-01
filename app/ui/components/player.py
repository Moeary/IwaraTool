"""The built-in player: flet-video over the local copy or the loopback stream.

A downloaded copy (or its NAS URL) plays directly; otherwise the Iwara file
is signed and served through ``core.playback`` 's loopback proxy, which adds
the account token and renews expired links.  Leaving the player releases the
proxy entry.
"""
from __future__ import annotations

import asyncio

import flet as ft
import flet_video as ftv

from ...core import site as sites
from ...core.playback import preview_stream, video_player
from ...i18n import tr
from ...logging_setup import get_logger
from ..icons import AppIcon
from ..stores.app_state import use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space

logger = get_logger(__name__)
SEEK_STEP = 5000
PLAYBACK_RATES = (0.5, 0.75, 1, 1.25, 1.5, 2)


def resolve_source(manager, video_id: str, site: str) -> tuple[str, bool]:
    """``(url or path, is_proxy_entry)``; blocking (history lookup, signing the file URL)."""

    local = video_player.downloaded_copy(video_id, manager)
    if local:
        return local, False
    with sites.site_scope(site):
        stream = preview_stream.open_stream(manager.api, video_id)
    return stream.url, True


def release(url: str) -> None:
    if url:
        try:
            preview_stream.get_proxy().unregister(url)
        except Exception:
            logger.debug("Releasing a stream failed", exc_info=True)


def _player_controls(mobile: bool, width: float, accent: str, settings: ft.Control, seek) -> ftv.VideoControls:
    if mobile:
        return ftv.MaterialVideoControls(
            visible_on_mount=True,
            volume_gesture=True,
            brightness_gesture=True,
            seek_on_double_tap=True,
            seek_on_double_tap_layout_taps_ratios=[5, 1, 5],
            seek_on_double_tap_backward_duration=SEEK_STEP,
            seek_on_double_tap_forward_duration=SEEK_STEP,
            speed_up_on_long_press=True,
            speed_up_factor=2,
            initial_volume=1,
            seek_bar_position_color=accent,
            seek_bar_thumb_color=accent,
            primary_button_bar=[ftv.VideoPlayOrPauseButton(icon_size=44)],
            bottom_button_bar=[ftv.VideoPositionIndicator(), ftv.VideoSpacer(), settings, ftv.VideoFullscreenButton()],
        )

    def jump(icon, label, offset):
        async def click(_event):
            await seek(offset)

        return ft.IconButton(icon=icon, icon_color=ft.Colors.WHITE, tooltip=label, on_click=click)

    return ftv.MaterialDesktopVideoControls(
        visible_on_mount=True,
        play_and_pause_on_tap=True,
        seek_bar_position_color=accent,
        seek_bar_thumb_color=accent,
        top_button_bar=[
            jump(AppIcon.REPLAY_FIVE, tr("Back 5 seconds", "后退 5 秒", "5 秒戻る"), -SEEK_STEP),
            jump(AppIcon.FORWARD_FIVE, tr("Forward 5 seconds", "前进 5 秒", "5 秒進む"), SEEK_STEP),
        ],
        bottom_button_bar=[ftv.VideoPlayOrPauseButton(), ftv.VideoVolumeButton(slider_width=48 if width < 380 else None),
                           ftv.VideoPositionIndicator(),
                           ftv.VideoSpacer(), settings, ftv.VideoFullscreenButton()],
    )


@ft.component
def InlinePlayer(video_id: str, title: str, site: str, width: float, on_close=None, on_complete=None):
    shell = use_shell()
    palette = palette_for(shell.page)
    source, set_source = ft.use_state(lambda: {"url": "", "error": ""})
    rate, set_rate = ft.use_state(1)
    loop, set_loop = ft.use_state(False)
    crop, set_crop = ft.use_state(False)
    fullscreen, set_fullscreen = ft.use_state(False)
    player = ft.use_ref(None)

    def prepare():
        active = True
        held = ""

        async def resolve() -> None:
            nonlocal held
            try:
                url, proxied = await asyncio.to_thread(resolve_source, shell.home.manager, video_id, site)
            except Exception as exc:
                if active:
                    logger.warning("Could not prepare %s for playback", video_id, exc_info=True)
                    set_source({"url": "", "error": str(exc)})
                return
            if active:
                held = url if proxied else ""
                set_source({"url": url, "error": ""})
            elif proxied:
                release(url)

        # Let an in-flight source lookup finish, so a newly registered proxy entry can still be released.
        shell.page.run_task(resolve)

        def cleanup() -> None:
            nonlocal active
            active = False
            release(held)
            player.current = None
            shell.set_video_fullscreen(False)

        return cleanup

    ft.use_effect(prepare, [video_id, site])

    async def completed(e) -> None:
        # The client reports changes of "completed" (also back to false when a new file starts): ask first.
        try:
            done = await e.control.is_completed()
        except Exception:
            done = False
        if done and not loop and on_complete is not None:
            on_complete()

    def change_fullscreen(value: bool) -> None:
        shell.set_video_fullscreen(value)
        set_fullscreen(value)

    def failed(message: str) -> None:
        change_fullscreen(False)  # the error replaces the video, whose exit event never comes
        player.current = None
        set_source({"url": "", "error": message})

    async def seek(offset: int) -> None:
        video = player.current
        if video is None:
            return
        position = await video.get_current_position()
        duration = await video.get_duration()
        if player.current is video and position is not None and duration is not None:
            await video.seek(max(0, min(duration.in_milliseconds, position.in_milliseconds + offset)))

    height = width * 9 / 16
    if source["error"]:
        content: ft.Control = ft.Column(
            alignment=ft.MainAxisAlignment.CENTER,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=Space.SM,
            controls=[
                ft.Icon(AppIcon.ERROR, color=palette.danger.fg, size=Size.ICON_LG),
                ft.Text(tr("Could not play this video", "无法播放该视频", "この動画を再生できません"),
                        style=text_style(TYPE.label, color=palette.on_cover_scrim)),
                ft.Text(source["error"], style=text_style(TYPE.meta, color=palette.on_cover_scrim),
                        max_lines=3, overflow=ft.TextOverflow.ELLIPSIS, text_align=ft.TextAlign.CENTER),
            ],
        )
    elif not source["url"]:
        content = ft.Column(
            alignment=ft.MainAxisAlignment.CENTER,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=Space.SM,
            controls=[
                ft.ProgressRing(),
                ft.Text(tr("Loading the video…", "正在加载视频…", "動画を読み込み中…"),
                        style=text_style(TYPE.meta, color=palette.on_cover_scrim)),
            ],
        )
    else:
        settings = ft.PopupMenuButton(
            icon=AppIcon.TUNE, icon_color=palette.on_cover_scrim,
            tooltip=tr("Playback settings", "播放设置", "再生設定"),
            items=[
                *[ft.PopupMenuItem(
                    content=tr(f"{value:g}× speed", f"{value:g}× 倍速", f"{value:g}× 再生速度"),
                    checked=rate == value, on_click=lambda _e, value=value: set_rate(value),
                ) for value in PLAYBACK_RATES],
                ft.PopupMenuItem(),
                ft.PopupMenuItem(content=tr("Loop this video", "单集循环", "この動画をループ"), checked=loop,
                                 on_click=lambda _e: set_loop(not loop)),
                ft.PopupMenuItem(content=tr("Fill frame", "填满画面（裁切）", "画面いっぱいに表示（切り抜き）"), checked=crop,
                                 on_click=lambda _e: set_crop(not crop)),
            ],
        )
        content = ftv.Video(
            playlist=[ftv.VideoMedia(source["url"])],
            title=title,
            autoplay=True,
            fill_color=palette.scrim,
            fit=ft.BoxFit.COVER if crop else ft.BoxFit.CONTAIN,
            playback_rate=rate,
            playlist_mode=ftv.PlaylistMode.SINGLE if loop else ftv.PlaylistMode.NONE,
            fullscreen=fullscreen,
            controls=_player_controls(shell.caps.mobile, width, palette.primary, settings, seek),
            expand=True,
            on_error=lambda e: failed(str(e.data or "")),
            on_complete=completed if on_complete is not None else None,
            on_enter_fullscreen=lambda _e: change_fullscreen(True),
            on_exit_fullscreen=lambda _e: change_fullscreen(False),
        )
        player.current = content
    stack: list[ft.Control] = [ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=content)]
    if on_close is not None:
        stack.append(ft.Container(
            right=Space.XS, top=Space.XS,
            content=ft.IconButton(icon=AppIcon.CLOSE, icon_color=palette.on_cover_scrim, bgcolor=palette.cover_scrim,
                                  tooltip=tr("Stop playing", "停止播放", "再生を停止"), on_click=lambda _e: on_close()),
        ))
    return ft.Container(
        width=width,
        height=height,
        bgcolor=palette.scrim,
        border_radius=Radius.CARD,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Stack(expand=True, controls=stack),
    )
