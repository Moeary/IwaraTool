"""The built-in player: flet-video over the local copy or the loopback stream.

A downloaded copy (or its NAS URL) plays directly; otherwise the Iwara file
is signed and served through ``core.playback`` 's loopback proxy, which adds
the account token and renews expired links.  Leaving the player releases the
proxy entry and remembers where playback stopped.

The settings menu switches the streamed quality (the original file needs an
account), speed (kept for the next video), loop and framing, and saves the
current frame.  "Background playback" keeps a minimized window playing; on
Android the packaged client also shrinks the video to a picture-in-picture
window and keeps playing in the background (``scripts/tools/player_android.dart``).

Leaving a video's page while it plays hands it to the mini player in the
corner (``handoff``; ``components/mini_player.py``), which plays on from the
same second; its enlarge button hands it back.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

import flet as ft
import flet_video as ftv

from ...config import app_config
from ...core import hanime1, site as sites
from ...core.playback import positions, preview_stream, snapshots, video_player
from ...i18n import tr
from ...logging_setup import get_logger
from ...presentation.formatting import _format_duration
from .. import routes
from ..icons import AppIcon
from ..platform.capabilities import HOST_BROWSER, current_host
from ..services.media_urls import browser_src
from ..services.notify import notice
from ..stores.app_state import use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space

logger = get_logger(__name__)
SEEK_STEP = 5000  # desktop buttons and double taps
LONG_SEEK_STEP = 10_000  # the phone's buttons beside play
PLAYBACK_RATES = (0.5, 0.75, 1, 1.25, 1.5, 2)
POSITION_POLL_SECONDS = 1  # also how stale "playing" and a handed-over position can be
SEEK_ATTEMPTS = 3
RELEASE_DELAY_SECONDS = 10  # the old stream stays served while the player switches quality


@ft.control("Video")
class PlayerVideo(ftv.Video):
    """flet-video's ``Video`` with the switches the packaged Android client reads.

    Other clients ignore the extra properties.
    """

    background_playback: bool = False
    auto_picture_in_picture: bool = False

    async def enter_picture_in_picture(self) -> bool:
        """Shrink the app to a floating window showing this video; False where unsupported."""
        return bool(await self._invoke_method("enter_picture_in_picture"))


@dataclass(frozen=True)
class PlaySource:
    url: str = ""
    proxied: bool = False  # a loopback proxy entry to release
    quality: str = ""  # the streamed quality; "" for a downloaded copy
    qualities: tuple[str, ...] = ()  # qualities that can be streamed instead
    local: bool = False


def resolve_source(manager, video_id: str, site: str, quality: str | None = None) -> PlaySource:
    """The downloaded copy, else a stream; ``quality`` streams that quality even when a copy exists.

    Blocking (history lookup, signing the file URL).  The WebAssembly page plays
    Iwara's signed link directly: it needs no headers, and there is no proxy.
    """
    if current_host() == HOST_BROWSER:
        nas = video_player.nas_copy(video_id) if quality is None else ""
        if nas:
            return PlaySource(nas, local=True)
        with sites.site_scope(site):
            url, name, _title, offered = preview_stream.resolve_file_url(
                manager.api, video_id, quality or preview_stream.default_quality(video_id))
        return PlaySource(url, quality=str(name), qualities=offered)
    if quality is None:
        local = video_player.downloaded_target(video_id, manager)
        if local:
            if hanime1.native_id(video_id):
                return PlaySource(local, local=True)
            signed_in = preview_stream.logged_in(manager.api)
            return PlaySource(local, local=True, qualities=preview_stream.allowed_qualities(signed_in))
    with sites.site_scope(site):
        stream = preview_stream.open_stream(manager.api, video_id, quality)
    return PlaySource(stream.url, proxied=True, quality=stream.quality, qualities=stream.qualities)


def release(url: str) -> None:
    if url:
        try:
            preview_stream.get_proxy().unregister(url)
        except Exception:
            logger.debug("Releasing a stream failed", exc_info=True)


def quality_label(quality: str) -> str:
    return tr("Source", "原画", "ソース") if quality == "Source" else f"{quality}p"


def _milliseconds(value) -> int:
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    try:
        return int(value.in_milliseconds)
    except AttributeError:
        return 0


def _player_controls(mobile: bool, width: float, accent: str, extras: list[ft.Control], seek) -> ftv.VideoControls:
    def jump(icon, label, offset, size=None):
        async def click(_event):
            await seek(offset)

        return ft.IconButton(icon=icon, icon_color=ft.Colors.WHITE, icon_size=size, tooltip=label, on_click=click)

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
            primary_button_bar=[
                jump(AppIcon.REPLAY_TEN, tr("Back 10 seconds", "后退 10 秒", "10 秒戻る"), -LONG_SEEK_STEP, 32),
                ftv.VideoSpacer(),
                ftv.VideoPlayOrPauseButton(icon_size=44),
                ftv.VideoSpacer(),
                jump(AppIcon.FORWARD_TEN, tr("Forward 10 seconds", "前进 10 秒", "10 秒進む"), LONG_SEEK_STEP, 32),
            ],
            bottom_button_bar=[ftv.VideoPositionIndicator(), ftv.VideoSpacer(), *extras, ftv.VideoFullscreenButton()],
        )

    return ftv.MaterialDesktopVideoControls(
        visible_on_mount=True,
        play_and_pause_on_tap=True,
        seek_bar_position_color=accent,
        seek_bar_thumb_color=accent,
        top_button_bar=[
            jump(AppIcon.REPLAY_FIVE, tr("Back 5 seconds (←)", "后退 5 秒（←）", "5 秒戻る（←）"), -SEEK_STEP),
            jump(AppIcon.FORWARD_FIVE, tr("Forward 5 seconds (→)", "前进 5 秒（→）", "5 秒進む（→）"), SEEK_STEP),
        ],
        bottom_button_bar=[ftv.VideoPlayOrPauseButton(), ftv.VideoVolumeButton(slider_width=48 if width < 380 else None),
                           ftv.VideoPositionIndicator(),
                           ftv.VideoSpacer(), *extras, ftv.VideoFullscreenButton()],
    )


def _saved_rate() -> float:
    try:
        value = float(app_config.playback_rate or 1)
    except (TypeError, ValueError):
        return 1
    return value if value in PLAYBACK_RATES else 1


_PLAYERS: set = set()  # refs to the mounted Video controls, for pause_players()
_WINDOW = {"hidden": False}  # desktop: minimized or in the tray (a player loading then does not start)


def window_shown() -> None:
    _WINDOW["hidden"] = False


def window_hidden() -> None:
    _WINDOW["hidden"] = True


async def pause_players() -> None:
    """Desktop: the window was minimized or hidden while background playback is off."""
    _WINDOW["hidden"] = True
    for ref in list(_PLAYERS):
        video = ref.current
        if video is not None:
            try:
                await video.pause()
            except Exception:
                logger.debug("Pausing a player failed", exc_info=True)


@ft.component
def InlinePlayer(video_id: str, title: str, site: str, width: float, on_close=None, on_complete=None, *,
                 handoff: bool = False, mini: bool = False, on_position=None):
    """``handoff``: leaving while it plays continues in the mini player; ``mini``: that player
    (no other player stops it); ``on_position(ms)``: the position about once a second."""
    shell = use_shell()
    page = shell.page
    palette = palette_for(page)
    source, set_source = ft.use_state(lambda: {"play": None, "error": ""})
    switching, set_switching = ft.use_state("")  # the quality being fetched
    rate, set_rate_state = ft.use_state(_saved_rate)
    loop, set_loop = ft.use_state(False)
    crop, set_crop = ft.use_state(False)
    fullscreen, set_fullscreen = ft.use_state(False)
    background, set_background = ft.use_state(lambda: bool(app_config.playback_background_enabled))
    player = ft.use_ref(None)
    alive = ft.use_ref(None)  # this mount's session token; None once left
    held = ft.use_ref(None)  # proxy entries this player owns
    start_at = ft.use_ref(0)  # where to seek once the next file is loaded
    resumed = ft.use_ref(False)  # the next seek continues an earlier session: offer to start over
    last = ft.use_ref(None)  # (position ms, duration ms) last read from the player
    playing_now = ft.use_ref(False)  # last read "is playing": a paused video is not handed on
    closing = ft.use_ref(False)  # stopped by its close button: nothing to hand on
    chosen = ft.use_ref(None)  # the stream quality picked in the menu (None: the usual source)
    pip = shell.caps.picture_in_picture

    def set_rate(value: float) -> None:
        set_rate_state(value)
        app_config.playback_rate = value

    def close() -> None:
        closing.current = True
        if on_close is not None:
            on_close()

    def note_quality() -> None:
        """The mini player keeps its quality where the enlarge button's video page finds it."""
        if mini:
            if chosen.current:
                shell.handoff_quality[video_id] = chosen.current
            else:
                shell.handoff_quality.pop(video_id, None)

    def prepare():
        session = alive.current = object()
        held.current = []
        last.current = None
        playing_now.current = closing.current = False
        # Kept from the other player; the mini player leaves it for its enlarge button until it knows better.
        chosen.current = (shell.handoff_quality.get if mini else shell.handoff_quality.pop)(video_id, None)
        manager = shell.home.manager
        if not mini:
            shell.stop_mini()  # one video at a time: a page's player replaces the corner one

        async def resolve() -> None:
            try:
                play = await asyncio.to_thread(resolve_source, manager, video_id, site, chosen.current)
            except Exception as exc:
                if alive.current is session:
                    logger.warning("Could not prepare %s for playback", video_id, exc_info=True)
                    set_source({"play": None, "error": str(exc)})
                return
            if alive.current is not session:
                if play.proxied:
                    release(play.url)
                return
            if play.proxied:
                held.current.append(play.url)
            note_quality()
            handed = shell.handoff_positions.pop(video_id, None)
            if handed is not None:  # from the other player: on from the same second, no "continuing" notice
                start_at.current, resumed.current = int(handed), False
            else:
                start_at.current = await asyncio.to_thread(positions.resume_position, video_id)
                resumed.current = start_at.current > 0
            # Loaded while the window is minimized or in the tray: wait for the user unless it may play there.
            hidden = _WINDOW["hidden"] and not app_config.playback_background_enabled
            set_source({"play": play, "error": "", "autoplay": not hidden})

        async def track() -> None:
            while alive.current is session:
                await asyncio.sleep(POSITION_POLL_SECONDS)
                video = player.current
                if alive.current is not session or video is None:
                    continue
                try:
                    position, duration = await video.get_current_position(), await video.get_duration()
                    is_playing = bool(await video.is_playing())
                except Exception:
                    continue
                if alive.current is session and player.current is video and _milliseconds(duration) > 0:
                    last.current = (_milliseconds(position), _milliseconds(duration))
                    playing_now.current = is_playing
                    if on_position is not None:
                        on_position(last.current[0])

        # Let an in-flight source lookup finish, so a newly registered proxy entry can still be released.
        page.run_task(resolve)
        page.run_task(track)

        def cleanup() -> None:
            alive.current = None
            for url in held.current or []:
                release(url)
            held.current = []
            if last.current:
                positions.remember(video_id, *last.current)
            rebuilding = shell.state.path == routes.route(routes.DETAIL, "video", video_id)
            if (handoff and playing_now.current and not closing.current and last.current
                    and (rebuilding or app_config.playback_mini_player_enabled)):
                # A resize can remount the player on the same page. Only a real
                # route change should transfer playback to the corner.
                shell.handoff_positions[video_id] = last.current[0]
                if chosen.current:
                    shell.handoff_quality[video_id] = chosen.current
                if not rebuilding:
                    shell.loop.call_soon(shell.start_mini, video_id, title, site)
            player.current = None
            shell.set_video_fullscreen(False)

        return cleanup

    ft.use_effect(prepare, [video_id, site])

    def register():
        _PLAYERS.add(player)
        return lambda: _PLAYERS.discard(player)

    ft.use_effect(register, [])

    async def completed(e) -> None:
        # The client reports changes of "completed" (also back to false when a new file starts): ask first.
        try:
            done = await e.control.is_completed()
        except Exception:
            done = False
        if not done:
            return
        last.current = None
        playing_now.current = False
        await asyncio.to_thread(positions.remember, video_id, 0, 0)
        if not loop and on_complete is not None:
            on_complete()

    async def loaded(e) -> None:
        """A file reported its length: continue where the last session (or the previous quality) stopped.

        media_kit first reports a zero length while a file opens; the position waits for the real one.
        """
        start = start_at.current
        if not start:
            return
        video = e.control
        try:
            duration = _milliseconds(await video.get_duration())
        except Exception:
            duration = 0
        if duration <= 0 or start_at.current != start:
            return
        start_at.current = 0
        offer, resumed.current = resumed.current, False
        start = min(start, max(0, duration - 1000))
        try:
            for _attempt in range(SEEK_ATTEMPTS):  # a stream that is still buffering may ignore the first seek
                before = _milliseconds(await video.get_current_position())
                await video.seek(start)
                await asyncio.sleep(0.5)
                after = _milliseconds(await video.get_current_position())
                # Done when it arrived, or the position jumped elsewhere (the viewer moved it); retry
                # only when it merely played on from where it was.
                if after >= start - 2000 or not 0 <= after - before <= 3000 or start_at.current:
                    break
        except Exception:
            logger.debug("Seeking to %s ms failed", start, exc_info=True)
            return
        if offer:
            notice(page, "info", tr(f"Continuing from {_format_duration(start / 1000)}",
                                    f"已从 {_format_duration(start / 1000)} 继续播放",
                                    f"{_format_duration(start / 1000)} から再生を続けます"),
                   action=tr("Start over", "从头播放", "最初から"),
                   on_action=lambda: page.run_task(seek_to, 0), duration_ms=5000)

    def change_fullscreen(value: bool) -> None:
        shell.set_video_fullscreen(value)
        set_fullscreen(value)

    def failed(message: str) -> None:
        if switching:
            return  # the previous file stops as the next opens; the switch reports its own failure
        change_fullscreen(False)  # the error replaces the video, whose exit event never comes
        player.current = None
        set_source({"play": None, "error": message})

    async def seek_to(position: int) -> None:
        video = player.current
        if video is not None:
            await video.seek(max(0, position))

    async def seek(offset: int) -> None:
        video = player.current
        if video is None:
            return
        position = await video.get_current_position()
        duration = await video.get_duration()
        if player.current is video and position is not None and duration is not None:
            await video.seek(max(0, min(_milliseconds(duration), _milliseconds(position) + offset)))

    async def release_later(url: str) -> None:
        await asyncio.sleep(RELEASE_DELAY_SECONDS)
        if url in (held.current or []):
            held.current.remove(url)
            release(url)

    async def switch_quality(quality: str) -> None:
        """Stream ``quality`` from where the current file is, keeping the player (and fullscreen) as it is."""
        current = source["play"]
        if current is None or switching or (not current.local and current.quality == quality):
            return
        video = player.current
        position = 0
        if video is not None:
            try:
                position = _milliseconds(await video.get_current_position())
            except Exception:
                position = 0
        session = alive.current
        set_switching(quality)
        try:
            play = await asyncio.to_thread(resolve_source, shell.home.manager, video_id, site, quality)
        except Exception as exc:
            logger.warning("Could not switch %s to %s", video_id, quality, exc_info=True)
            if alive.current is session:
                set_switching("")
                notice(page, "error", tr("Could not switch the quality", "无法切换画质", "画質を切り替えられません"), str(exc))
            return
        if alive.current is not session:
            release(play.url)
            return
        held.current.append(play.url)
        start_at.current, resumed.current = position, False
        chosen.current = quality
        note_quality()
        set_source({"play": play, "error": ""})
        set_switching("")
        if current.proxied:
            page.run_task(release_later, current.url)
        if play.quality != quality:
            notice(page, "info", tr(f"{quality_label(quality)} is not available; playing {quality_label(play.quality)}",
                                    f"没有{quality_label(quality)}，改为播放{quality_label(play.quality)}",
                                    f"{quality_label(quality)} はないため {quality_label(play.quality)} で再生します"))

    async def screenshot() -> None:
        video = player.current
        if video is None:
            return
        try:
            position = _milliseconds(await video.get_current_position())
            data = await video.take_screenshot()
            if not data:
                raise RuntimeError(tr("The player returned no picture", "播放器没有返回画面", "プレイヤーが画像を返しませんでした"))
            path = await asyncio.to_thread(snapshots.save_snapshot, bytes(data), video_id, position)
        except Exception as exc:
            logger.warning("Saving a frame of %s failed", video_id, exc_info=True)
            notice(page, "error", tr("Could not save the frame", "截图保存失败", "スクリーンショットを保存できません"), str(exc))
            return
        notice(page, "success", tr("Frame saved", "截图已保存", "スクリーンショットを保存しました"), path)

    async def picture_in_picture() -> None:
        video = player.current
        if video is None:
            return
        try:
            entered = await video.enter_picture_in_picture()
        except Exception:
            logger.debug("Picture-in-picture failed", exc_info=True)
            entered = False
        if not entered:
            notice(page, "error", tr("Picture-in-picture is unavailable", "无法进入画中画", "ピクチャー・イン・ピクチャーを利用できません"),
                   tr("It may be turned off for IwaraTool in the system settings.",
                      "可能在系统设置中关闭了 IwaraTool 的画中画权限。",
                      "システム設定で IwaraTool のピクチャー・イン・ピクチャーがオフになっている可能性があります。"))

    def toggle_background() -> None:
        value = not background
        set_background(value)
        app_config.playback_background_enabled = value
        if value and pip:
            from ..platform.storage import notification_access

            page.run_task(notification_access)

    def settings_menu(play: PlaySource) -> ft.Control:
        signed_in = shell.state.logged_in
        quality_items: list[ft.PopupMenuItem] = []
        if play.local:
            quality_items.append(ft.PopupMenuItem(content=tr("Downloaded copy", "已下载的文件", "ダウンロード済みファイル"),
                                                  checked=True))
        choices = play.qualities if hanime1.native_id(video_id) else preview_stream.PREVIEW_QUALITIES
        for quality in choices:
            offered = quality in play.qualities
            label = quality_label(quality)
            if quality == "Source" and not signed_in:
                label = tr("Source (sign in first)", "原画（需先登录）", "ソース（要ログイン）")
            elif play.local and offered:
                label = tr(f"Stream {label}", f"在线播放 {label}", f"{label} をストリーミング")
            if switching == quality:
                label = tr(f"{label} (loading…)", f"{label}（加载中…）", f"{label}（読み込み中…）")
            quality_items.append(ft.PopupMenuItem(
                content=label, checked=not play.local and play.quality == quality,
                disabled=not offered or bool(switching),
                on_click=lambda _e, quality=quality: page.run_task(switch_quality, quality),
            ))
        items = [
            *quality_items,
            ft.PopupMenuItem(),
            *[ft.PopupMenuItem(
                content=tr(f"{value:g}× speed", f"{value:g}× 倍速", f"{value:g}× 再生速度"),
                checked=rate == value, on_click=lambda _e, value=value: set_rate(value),
            ) for value in PLAYBACK_RATES],
            ft.PopupMenuItem(),
            ft.PopupMenuItem(content=tr("Loop this video", "单集循环", "この動画をループ"), checked=loop,
                             on_click=lambda _e: set_loop(not loop)),
            ft.PopupMenuItem(content=tr("Fill frame", "填满画面（裁切）", "画面いっぱいに表示（切り抜き）"), checked=crop,
                             on_click=lambda _e: set_crop(not crop)),
        ]
        items.append(ft.PopupMenuItem(content=tr("Keep playing in the background", "后台播放", "バックグラウンド再生"),
                                      checked=background, on_click=lambda _e: toggle_background()))
        items += [
            ft.PopupMenuItem(),
            ft.PopupMenuItem(content=tr("Save this frame", "截图", "スクリーンショット"), icon=AppIcon.SCREENSHOT,
                             on_click=lambda _e: page.run_task(screenshot)),
        ]
        return ft.PopupMenuButton(
            icon=AppIcon.TUNE, icon_color=palette.on_cover_scrim,
            tooltip=tr("Playback settings", "播放设置", "再生設定"), items=items,
        )

    height = width * 9 / 16
    play: PlaySource | None = source["play"]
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
    elif play is None:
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
        extras: list[ft.Control] = []
        if not play.local and play.quality:
            extras.append(ft.Text(quality_label(play.quality), style=text_style(TYPE.badge, color=palette.on_cover_scrim)))
        extras.append(settings_menu(play))
        if pip:
            extras.append(ft.IconButton(
                icon=AppIcon.PICTURE_IN_PICTURE, icon_color=palette.on_cover_scrim,
                tooltip=tr("Picture-in-picture", "画中画", "ピクチャー・イン・ピクチャー"),
                on_click=lambda _e: page.run_task(picture_in_picture)))
        content = PlayerVideo(
            playlist=[ftv.VideoMedia(browser_src(page, play.url))],
            title=title,
            autoplay=source.get("autoplay", True),
            fill_color=palette.scrim,
            fit=ft.BoxFit.COVER if crop else ft.BoxFit.CONTAIN,
            playback_rate=rate,
            playlist_mode=ftv.PlaylistMode.SINGLE if loop else ftv.PlaylistMode.NONE,
            fullscreen=fullscreen,
            pause_upon_entering_background_mode=not background,  # minimized / tray (desktop), home or lock (Android)
            background_playback=pip and background,
            auto_picture_in_picture=pip and bool(app_config.playback_auto_pip_enabled),
            controls=_player_controls(shell.caps.mobile, width, palette.primary, extras, seek),
            expand=True,
            on_error=lambda e: failed(str(e.data or "")),
            on_complete=completed,
            on_duration_change=loaded,
            on_enter_fullscreen=lambda _e: change_fullscreen(True),
            on_exit_fullscreen=lambda _e: change_fullscreen(False),
        )
        player.current = content
    stack: list[ft.Control] = [ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=content)]
    if on_close is not None:
        stack.append(ft.Container(
            right=Space.XS, top=Space.XS,
            content=ft.IconButton(icon=AppIcon.CLOSE, icon_color=palette.on_cover_scrim, bgcolor=palette.cover_scrim,
                                  tooltip=tr("Stop playing", "停止播放", "再生を停止"), on_click=lambda _e: close()),
        ))
    return ft.Container(
        width=width,
        height=height,
        bgcolor=palette.scrim,
        border_radius=Radius.CARD,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Stack(expand=True, controls=stack),
    )
