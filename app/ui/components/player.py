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
same second and at the same volume; its enlarge button hands it back.

The player reports its volume (``on_volume_change``, added to flet-video by
``scripts/tools/flet_build.py``): the next player starts there, so the mini
player keeps what was set on the video page, and it is remembered like the
speed.  "Listen mode" keeps the sound going with the screen off or the app left,
without a picture-in-picture window; a sleep timer pauses every player after
some minutes or at the end of the video.
"""
from __future__ import annotations

import asyncio
import weakref
from dataclasses import dataclass
from typing import Callable

import flet as ft
import flet_video as ftv

from ...config import app_config
from ...core import mediaserver, site as sites
from ...core.media_sources import SourceError, is_foreign, source_for
from ...core.playback import preview_stream, snapshots, video_player
from ...i18n import tr
from ...logging_setup import get_logger
from .. import routes
from ..icons import AppIcon
from ..lifecycle import keeps_playing_hidden
from ..platform import privacy
from . import player_extras
from ...core.mediaserver.segments import skip_label
from ..platform.capabilities import HOST_BROWSER, current_host
from ..services.media_urls import browser_src
from ..services.notify import notice
from ..stores.app_state import subscribe, use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Radius, Size, Space
from .ab_loop import ABLoop, loop_label, loop_text
from .initial_seek import InitialSeek, milliseconds as _milliseconds
from .player_controls import PlayerVideo, player_controls
from .time_marks import add_mark, marks_title, open_marks

logger = get_logger(__name__)
PLAYBACK_RATES = (0.5, 0.75, 1, 1.25, 1.5, 2)
POSITION_POLL_SECONDS = 1  # also how stale "playing" and a handed-over position can be
RELEASE_DELAY_SECONDS = 10  # the old stream stays served while the player switches quality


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
            if is_foreign(video_id):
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


def listen_text(on: bool, phone: bool) -> tuple[str, str]:
    if not on:
        return tr("Listen mode off", "已关闭听音模式", "リスニングモードをオフにしました"), ""
    return (tr("Listen mode on", "已开启听音模式", "リスニングモードをオンにしました"),
            tr("The sound goes on when you lock the screen or leave the app; the media controls in the notification "
               "pause, seek or stop it.",
               "锁屏或离开应用后继续播放声音，可在通知栏的媒体控件里暂停、拖动进度或停止。",
               "画面をロックしたりアプリを離れても音声の再生を続けます。通知のメディアコントロールで一時停止・シーク・停止できます。")
            if phone else
            tr("Minimizing the window or closing it to the tray keeps the sound going.",
               "最小化窗口或关闭到托盘后继续播放声音。",
               "ウィンドウを最小化したりトレイに閉じても音声の再生を続けます。"))


def quality_label(quality: str) -> str:
    return tr("Source", "原画", "ソース") if quality == "Source" else f"{quality}p"


def _saved_rate() -> float:
    try:
        value = float(app_config.playback_rate or 1)
    except (TypeError, ValueError):
        return 1
    return value if value in PLAYBACK_RATES else 1


# Per page: in server mode every browser tab is a page of its own, and one tab's timer must not
# pause another's videos.  Keyed by id, dropped when the page goes away.
_PLAYERS: dict[int, set] = {}  # refs to each page's mounted Video controls
_WINDOW = {"hidden": False}  # desktop: minimized or in the tray (a player loading then does not start)
SLEEP_MINUTES = (15, 30, 60)  # few: the menu is also the fullscreen one, and a dialog would open behind it
SLEEP_END_OF_VIDEO = -1
# One timer per page, not per player: it outlives the video page's player when the mini player takes over.
_SLEEP: dict[int, dict] = {}
_VOLUME: dict[int, dict] = {}  # per page too: what its last player reported (0–100), at first the volume kept


def _page_volume(page) -> dict:
    return _for_page(_VOLUME, page, lambda: {"level": float(app_config.playback_volume), "changed": False})


def _start_volume(page) -> float:
    return _page_volume(page)["level"]


def _volume_changed(page, data) -> None:
    try:
        level = float(data)
    except (TypeError, ValueError):
        return
    volume, level = _page_volume(page), max(0.0, min(100.0, level))
    if level != volume["level"]:
        volume.update(level=level, changed=True)


def _keep_volume(page) -> None:
    """A player closed: remember its volume for the next session (not a mute, nor one never changed here:
    another browser tab may have set the one kept meanwhile)."""
    volume = _page_volume(page)
    if volume["level"] and volume["changed"]:
        app_config.playback_volume = volume["level"]
        volume["changed"] = False


def _for_page(table: dict, page, empty):
    """``table``'s entry for ``page``, created (and dropped with the page) on first use."""
    key = id(page)
    if key not in table:
        table[key] = empty()
        try:
            weakref.finalize(page, table.pop, key, None)
        except TypeError:  # an object without weak references (tests)
            pass
    return table[key]


def _timer(page) -> dict:
    return _for_page(_SLEEP, page, lambda: {"minutes": 0, "deadline": 0.0, "serial": 0})


def sleep_choice(page) -> int:
    """The page's running timer: minutes, ``SLEEP_END_OF_VIDEO``, or 0 when off."""
    return int(_timer(page)["minutes"])


def sleep_minutes_left(page, now: float) -> int:
    timer = _timer(page)
    return max(1, round((timer["deadline"] - now) / 60)) if timer["minutes"] > 0 else 0


def set_sleep_timer(page, minutes: int) -> None:
    """Start (or with 0 cancel) the page's timer; ``SLEEP_END_OF_VIDEO`` waits for the playing video to end."""
    timer = _timer(page)
    timer["serial"] += 1
    timer["minutes"] = minutes
    timer["deadline"] = 0.0
    if minutes > 0:
        loop = asyncio.get_running_loop()
        timer["deadline"] = loop.time() + minutes * 60
        page.run_task(_sleep_after, page, timer["serial"], minutes * 60)


_SLEEP_HOOKS: dict[int, Callable] = {}  # page -> what else pauses when the timer ends (the audio queue)


def on_sleep(page, pause) -> None:
    """``pause`` (a coroutine function) runs too when ``page``'s timer ends: a player that is not
    registered yet (an audio queue still being prepared) must not start afterwards."""
    _SLEEP_HOOKS[id(page)] = pause


async def _sleep_after(page, serial: int, seconds: float) -> None:
    await asyncio.sleep(seconds)
    timer = _SLEEP.get(id(page))  # gone with a closed tab
    if timer is None or timer["serial"] != serial:
        return
    set_sleep_timer(page, 0)
    await _pause_all(page)
    hook = _SLEEP_HOOKS.get(id(page))
    if hook is not None:
        try:
            await hook()
        except Exception:
            logger.debug("Pausing on the sleep timer failed", exc_info=True)
    notice(page, "info", tr("Sleep timer: playback paused", "定时停止：已暂停播放", "スリープタイマー：再生を一時停止しました"))


def _sleep_at_end(page) -> bool:
    """A video ended: True (and the page's timer is spent) when the timer was waiting for it."""
    timer = _timer(page)
    if timer["minutes"] != SLEEP_END_OF_VIDEO:
        return False
    timer["serial"] += 1
    timer["minutes"] = 0
    return True


def forget_page(page) -> None:
    """The page's session ended: drop its players and timer (an expired browser tab never unmounts
    its player, which keeps the page alive, so the weak reference would not do it)."""
    _PLAYERS.pop(id(page), None)
    _SLEEP.pop(id(page), None)


def _register_player(page, ref) -> None:
    _for_page(_PLAYERS, page, set).add(ref)


def _unregister_player(page, ref) -> None:
    _PLAYERS.get(id(page), set()).discard(ref)


async def _pause_all(page=None, keep=None) -> None:
    """Pause ``page``'s players (every page's without one: the desktop window has just the one),
    except ``keep``'s."""
    refs = _PLAYERS.get(id(page), set()) if page is not None else set().union(*_PLAYERS.values())
    for ref in list(refs):
        if ref is keep:
            continue
        video = ref.current
        if video is not None:
            try:
                await video.pause()
            except Exception:
                logger.debug("Pausing a player failed", exc_info=True)


def window_shown() -> None:
    _WINDOW["hidden"] = False


def window_hidden() -> None:
    _WINDOW["hidden"] = True


async def pause_players() -> None:
    """Desktop: the window was minimized or hidden while background playback is off."""
    _WINDOW["hidden"] = True
    await _pause_all()


@ft.component
def InlinePlayer(video_id: str, title: str, site: str, width: float, on_close=None, on_complete=None, *,
                 handoff: bool = False, mini: bool = False, on_position=None, media_line: str = "",
                 on_previous=None, on_next=None, author: str = "", cover: str = "", segments=(), chapters=(),
                 next_title: str = "", subtitle_memory: str = ""):
    """``handoff``: leaving while it plays continues in the mini player; ``mini``: that player
    (no other player stops it); ``on_position(ms)``: the position about once a second.
    ``media_line``: the line under the title in the system's media controls (a series' name);
    ``on_previous`` / ``on_next``: an episode's neighbours, offered there and on headsets.
    ``author`` / ``cover``: for the local play history (its title is ``title``).
    ``segments`` / ``chapters`` / ``next_title`` / ``subtitle_memory``: a media server's episode
    (player_extras.py): skip buttons, the chapter menu, the next episode at the end, and the key its
    subtitle choice is kept under."""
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
    listen, set_listen = ft.use_state(lambda: bool(app_config.playback_listen_mode))
    start_volume, _ = ft.use_state(lambda: _start_volume(page))  # later changes stay in the player (see _volume_changed)
    orientation, set_orientation = ft.use_state(lambda: app_config.playback_fullscreen_orientation)
    _sleep_tick, set_sleep_tick = ft.use_state(0)  # re-render the menu after the timer changes
    player = ft.use_ref(None)
    skip_shown, set_skip_shown = ft.use_state(None)  # the segment whose skip button shows
    up_next, set_up_next = ft.use_state("")
    skip_shown_ref = ft.use_ref(None)  # the end card: "", "countdown", "manual" or "ask"
    marks = ft.use_ref(None)  # (segments, the ones skipped already): read by the position loop
    if marks.current is None or marks.current[0] != tuple(segments):
        marks.current = (tuple(segments), set())
    alive = ft.use_ref(None)  # this mount's session token; None once left
    held = ft.use_ref(None)  # proxy entries this player owns
    initial, _ = ft.use_state(lambda: InitialSeek())
    last = ft.use_ref(None)  # (position ms, duration ms) last read from the player
    playing_now = ft.use_ref(False)  # last read "is playing": a paused video is not handed on
    closing = ft.use_ref(False)  # stopped by its close button: nothing to hand on
    chosen = ft.use_ref(None)  # the stream quality picked in the menu (None: the usual source)
    subtitles, set_subtitles = ft.use_state(())  # (id, label) the source offers (a media server's text subtitles)
    subtitle, set_subtitle = ft.use_state(None)  # (id, VideoSubtitleTrack) on screen; None, or ("", none) once turned off
    audio_tracks, set_audio_tracks = ft.use_state(((), ""))  # ((id, label), …), the one playing: packaged clients
    reports = getattr(shell, "media_reports", None) if mediaserver.kind_of(video_id) else None
    pip = shell.caps.picture_in_picture
    speed = ft.use_ref(1.0)
    speed.current = rate
    ab, _ = ft.use_state(lambda: ABLoop(page, player, lambda: speed.current))
    subscribe(ab.state)

    def media_command(e) -> None:
        # Previous / next from the notification, the lock screen or a headset.
        target = on_previous if e.data == "previous" else on_next if e.data == "next" else None
        if target is not None:
            player_extras.count_run(shell, False)
            target()

    def go_next(auto: bool = False) -> None:
        set_up_next("")
        player_extras.count_run(shell, auto)
        if on_next is not None:
            on_next()

    async def seek_to(position_ms: int) -> None:
        video = player.current
        if video is not None:
            try:
                await video.seek(max(0, int(position_ms)))
            except Exception:
                logger.debug("Seeking failed", exc_info=True)

    async def mark_here() -> None:
        try:
            position = await ab.position()
        except Exception:
            logger.debug("No position to mark", exc_info=True)
            return
        await add_mark(shell, video_id, position)

    def show_marks() -> None:
        if fullscreen:
            change_fullscreen(False)  # the list would open behind the fullscreen video
        open_marks(shell, video_id, lambda mark: seek_to(mark.position_ms), mark_here)

    def skip(segment) -> None:
        marks.current[1].add(segment)
        set_skip_shown(None)
        page.run_task(seek_to, segment.end_ms)

    def follow_segments(position_ms: int) -> None:
        """About once a second: the segment playing now gets its button, or is skipped."""
        mode = player_extras.skip_mode()
        found = None
        if mode != player_extras.SKIP_OFF:
            found = next((seg for seg in marks.current[0] if seg.holds(position_ms)), None)
        if found is not None and mode == player_extras.SKIP_AUTO and found not in marks.current[1]:
            notice(page, "info", skip_label(found.kind), duration_ms=1500)
            skip(found)
            return
        if found != skip_shown_ref.current:
            skip_shown_ref.current = found
            set_skip_shown(found)

    def set_rate(value: float) -> None:
        set_rate_state(value)
        app_config.playback_rate = value

    def choose_sleep(minutes: int) -> None:
        set_sleep_timer(page, 0 if minutes == sleep_choice(page) else minutes)
        set_sleep_tick(_sleep_tick + 1)

    def rotate() -> None:
        """Phones: turn a fullscreen video the other way (entering fullscreen first if needed)."""
        current = orientation
        if current == "auto":
            current = "portrait" if shell.screen_portrait() else "landscape"
        choose_orientation("landscape" if current == "portrait" else "portrait")
        if not fullscreen:
            change_fullscreen(True)

    def choose_orientation(mode: str) -> None:
        set_orientation(mode)
        shell.set_fullscreen_orientation(mode)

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
        audio = getattr(shell, "audio", None)
        if audio is not None and audio.active:
            page.run_task(audio.pause)  # and a video pauses the audio queue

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
            owner = source_for(video_id)
            if owner is not None and not play.local:
                page.run_task(load_subtitles, owner, session)
            note_quality()
            # Expanding while the mini player buffers must keep the previous checkpoint.
            handed = (shell.handoff_positions.get if mini else shell.handoff_positions.pop)(video_id, None)
            history = getattr(shell, "play_history", None)
            if handed is not None:  # from the other player: on from the same second, no "continuing" notice
                initial.schedule(handed)
                if history is not None:
                    history.continued(video_id)
            else:
                if history is not None:
                    history.started(video_id, title=title, author=author, cover=cover)
                start = await shell.progress.resume_position(video_id)
                if alive.current is not session:
                    return
                initial.schedule(start, offer=True)
            # Loaded while the window is minimized or in the tray: wait for the user unless it may play there.
            hidden = _WINDOW["hidden"] and not keeps_playing_hidden()
            set_source({"play": play, "error": "", "autoplay": not hidden})

        async def load_subtitles(owner, mine) -> None:
            try:
                found = await asyncio.to_thread(owner.subtitles, video_id)
            except Exception:
                logger.debug("No subtitles for %s", video_id, exc_info=True)
                return
            if alive.current is mine:
                set_subtitles(tuple(found))
                wanted = player_extras.remembered_subtitle(subtitle_memory)
                ident = player_extras.matching_subtitle(found, wanted) if wanted else ""
                if ident:  # the series' language, chosen on an earlier episode
                    await show_subtitle(ident, dict(found).get(ident, ""))

        async def track() -> None:
            while alive.current is session:
                await asyncio.sleep(POSITION_POLL_SECONDS)
                video = player.current
                if alive.current is not session or video is None or initial.pending:
                    continue
                try:
                    position, duration = await video.get_current_position(), await video.get_duration()
                    is_playing = bool(await video.is_playing())
                except Exception:
                    continue
                if alive.current is session and player.current is video and not initial.pending and _milliseconds(duration) > 0:
                    last.current = (_milliseconds(position), _milliseconds(duration))
                    if is_playing and not playing_now.current:
                        # The video started or resumed (its own button too): the audio queue stops.
                        audio = getattr(shell, "audio", None)
                        if audio is not None and audio.active and audio.state.playing:
                            page.run_task(audio.pause)
                    playing_now.current = is_playing
                    history = getattr(shell, "play_history", None)
                    if history is not None:
                        history.progress(video_id, *last.current, playing=is_playing)
                    if on_position is not None:
                        on_position(last.current[0])
                    if marks.current[0]:
                        follow_segments(last.current[0])
                    if reports is not None:
                        reports.position(video_id, last.current[0], is_playing)

        # Let an in-flight source lookup finish, so a newly registered proxy entry can still be released.
        page.run_task(resolve)
        page.run_task(track)

        def cleanup() -> None:
            alive.current = None
            ab.clear()
            initial.cancel()
            for url in held.current or []:
                release(url)
            held.current = []
            if last.current:
                shell.progress.remember(video_id, *last.current)
            history = getattr(shell, "play_history", None)
            if history is not None:
                history.stopped(video_id)
            _keep_volume(page)
            own_page = routes.route(routes.DETAIL, "video", video_id)
            rebuilding = shell.state.path == own_page
            if (handoff and playing_now.current and not closing.current and last.current
                    and (rebuilding or app_config.playback_mini_player_enabled)):
                # A resize can remount the player on the same page. Only a real
                # route change should transfer playback to the corner.
                shell.handoff_positions[video_id] = last.current[0]
                if chosen.current:
                    shell.handoff_quality[video_id] = chosen.current
                if not rebuilding:
                    shell.loop.call_soon(shell.start_mini, video_id, title, site)
            elif reports is not None:
                reports.stop(video_id)  # no other player goes on with it: the server hears it stopped
            player.current = None
            shell.set_video_fullscreen(False)

        return cleanup

    ft.use_effect(prepare, [video_id, site])

    def register():
        _register_player(page, player)
        return lambda: _unregister_player(page, player)

    ft.use_effect(register, [])

    async def completed(e) -> None:
        # The client reports changes of "completed" (also back to false when a new file starts): ask first.
        try:
            done = await e.control.is_completed()
        except Exception:
            done = False
        if not done:
            return
        initial.cancel()
        last.current = None
        playing_now.current = False
        shell.progress.remember(video_id, 0, 0)
        history = getattr(shell, "play_history", None)
        if history is not None:
            history.finished(video_id)
        if reports is not None:
            reports.stop(video_id, ended=True)
        stopped_at_end = _sleep_at_end(page)
        if stopped_at_end:
            set_sleep_tick(_sleep_tick + 1)
            if not mini or loop:
                return  # no next video in the library's autoplay: the timer was for this one
        if not loop and on_complete is not None:
            on_complete()
        if not loop and not mini and next_title and on_next is not None:
            set_skip_shown(None)
            set_up_next(player_extras.next_mode(shell))

    async def loaded(e) -> None:
        await initial.loaded(page, e.control)
        await read_audio_tracks(e.control)

    async def read_audio_tracks(video) -> None:
        """The file's audio tracks, where the client can tell (the packaged app's patched flet-video)."""
        try:
            found = await video.get_tracks()
        except Exception:
            return  # the stock client (a source run): no track menu
        tracks = []
        for track in found.get("audio") or ():
            if not isinstance(track, dict) or not str(track.get("id") or ""):
                continue
            parts = [str(track.get(key) or "") for key in ("title", "language")]
            label = " · ".join(part for part in parts if part) or tr(f"Track {track['id']}", f"音轨 {track['id']}",
                                                                      f"トラック {track['id']}")
            if track.get("channels"):
                label += f" ({track['channels']}ch)"
            tracks.append((str(track["id"]), label))
        if player.current is video:
            set_audio_tracks((tuple(tracks), str(found.get("current_audio") or "")))

    async def choose_audio_track(ident: str) -> None:
        video = player.current
        try:
            switched = video is not None and await video.set_audio_track(ident)
        except Exception:
            switched = False
        if switched:
            set_audio_tracks((audio_tracks[0], ident))
        else:
            notice(page, "error", tr("Could not switch the audio track", "音轨切换失败", "音声トラックを切り替えられません"))

    def audio_items() -> list[ft.PopupMenuItem]:
        tracks, current = audio_tracks
        if len(tracks) < 2:
            return []
        return [*[ft.PopupMenuItem(content=tr(f"Audio: {name}", f"音轨：{name}", f"音声：{name}"),
                                   checked=current == ident,
                                   on_click=lambda _e, ident=ident: page.run_task(choose_audio_track, ident))
                  for ident, name in tracks], ft.PopupMenuItem()]

    def change_fullscreen(value: bool) -> None:
        shell.set_video_fullscreen(value)
        set_fullscreen(value)

    def failed(message: str) -> None:
        if switching:
            return  # the previous file stops as the next opens; the switch reports its own failure
        change_fullscreen(False)  # the error replaces the video, whose exit event never comes
        player.current = None
        set_source({"play": None, "error": message})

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
        initial.schedule(position)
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

    def toggle_listen() -> None:
        """Listen mode (ASMR): background playback without picture-in-picture, the screen may turn off."""
        value = not listen
        set_listen(value)
        app_config.playback_listen_mode = value
        if value and pip:
            from ..platform.storage import notification_access

            page.run_task(notification_access)
        notice(page, "info", *listen_text(value, pip))

    def toggle_background() -> None:
        value = not background
        set_background(value)
        app_config.playback_background_enabled = value
        if value and pip:
            from ..platform.storage import notification_access

            page.run_task(notification_access)

    def sleep_items() -> list[ft.PopupMenuItem]:
        chosen_sleep = sleep_choice(page)
        left = sleep_minutes_left(page, asyncio.get_running_loop().time()) if chosen_sleep > 0 else 0
        items = []
        for minutes in SLEEP_MINUTES:
            label = tr(f"Sleep timer: {minutes} min", f"定时停止：{minutes} 分钟", f"スリープタイマー：{minutes} 分")
            if chosen_sleep == minutes:
                label += tr(f" ({left} left)", f"（剩 {left} 分钟）", f"（残り {left} 分）")
            items.append(ft.PopupMenuItem(content=label, checked=chosen_sleep == minutes,
                                          on_click=lambda _e, minutes=minutes: choose_sleep(minutes)))
        items.append(ft.PopupMenuItem(
            content=tr("Sleep timer: end of this video", "定时停止：播完本集", "スリープタイマー：この動画の終わり"),
            checked=chosen_sleep == SLEEP_END_OF_VIDEO, on_click=lambda _e: choose_sleep(SLEEP_END_OF_VIDEO)))
        return items  # choosing the checked one again turns the timer off

    async def choose_subtitle(ident: str) -> None:
        if not ident or (subtitle is not None and subtitle[0] == ident):
            # An explicit "no track": None alone leaves a loaded subtitle on screen.
            set_subtitle(("", ftv.VideoSubtitleTrack(src="none")))
            player_extras.remember_subtitle(subtitle_memory, "")
            return
        player_extras.remember_subtitle(subtitle_memory, dict(subtitles).get(ident, ""))
        await show_subtitle(ident, dict(subtitles).get(ident, ""))

    async def show_subtitle(ident: str, label: str) -> None:
        owner = source_for(video_id)
        try:
            text = await asyncio.to_thread(owner.subtitle_text, video_id, ident) if owner else ""
        except Exception as exc:
            notice(page, "error", tr("Could not load the subtitle", "字幕加载失败", "字幕を読み込めません"),
                   str(exc) if isinstance(exc, SourceError) else "")
            return
        set_subtitle((ident, ftv.VideoSubtitleTrack(src=text, title=label)) if text else None)

    def subtitle_items() -> list[ft.PopupMenuItem]:
        if not subtitles:
            return []
        current = subtitle[0] if subtitle is not None else ""
        items = [ft.PopupMenuItem(content=tr("Subtitles: off", "字幕：关闭", "字幕：オフ"), checked=not current,
                                  on_click=lambda _e: page.run_task(choose_subtitle, ""))]
        items += [ft.PopupMenuItem(content=tr(f"Subtitles: {name}", f"字幕：{name}", f"字幕：{name}"),
                                   checked=current == ident,
                                   on_click=lambda _e, ident=ident: page.run_task(choose_subtitle, ident))
                  for ident, name in subtitles]
        return [*items, ft.PopupMenuItem()]

    def settings_menu(play: PlaySource) -> ft.Control:
        signed_in = shell.state.logged_in
        quality_items: list[ft.PopupMenuItem] = []
        if play.local:
            quality_items.append(ft.PopupMenuItem(content=tr("Downloaded copy", "已下载的文件", "ダウンロード済みファイル"),
                                                  checked=True))
        choices = play.qualities if is_foreign(video_id) else preview_stream.PREVIEW_QUALITIES
        for quality in choices:
            offered = quality in play.qualities
            label = quality_label(quality)
            if quality == "Source" and not signed_in and not is_foreign(video_id):  # (Iwara's original needs an account)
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
            *audio_items(),
            *subtitle_items(),
            *[ft.PopupMenuItem(
                content=tr(f"{value:g}× speed", f"{value:g}× 倍速", f"{value:g}× 再生速度"),
                checked=rate == value, on_click=lambda _e, value=value: set_rate(value),
            ) for value in PLAYBACK_RATES],
            ft.PopupMenuItem(),
            ft.PopupMenuItem(content=loop_label(ab.state), checked=ab.state.start >= 0,
                             on_click=lambda _e: page.run_task(ab.step)),
            ft.PopupMenuItem(content=tr("Bookmark this moment", "在此处加书签", "この場面をブックマーク"),
                             on_click=lambda _e: page.run_task(mark_here)),
            ft.PopupMenuItem(content=marks_title() + "…", on_click=lambda _e: show_marks()),
            ft.PopupMenuItem(),
            ft.PopupMenuItem(content=tr("Loop this video", "单集循环", "この動画をループ"), checked=loop,
                             on_click=lambda _e: set_loop(not loop)),
            ft.PopupMenuItem(content=tr("Fill frame", "填满画面（裁切）", "画面いっぱいに表示（切り抜き）"), checked=crop,
                             on_click=lambda _e: set_crop(not crop)),
        ]
        items.append(ft.PopupMenuItem(content=tr("Keep playing in the background", "后台播放", "バックグラウンド再生"),
                                      checked=background or listen, disabled=listen,
                                      on_click=lambda _e: toggle_background()))
        items.append(ft.PopupMenuItem(content=tr("Listen mode (screen off, no small window)", "听音模式（可锁屏，不弹小窗）",
                                                 "リスニングモード（画面オフ可、小窓なし）"),
                                      checked=listen, on_click=lambda _e: toggle_listen()))
        items += [ft.PopupMenuItem(), *sleep_items()]
        if shell.caps.rotate and not mini:
            items += [ft.PopupMenuItem()] + [
                ft.PopupMenuItem(content=label, checked=orientation == key,
                                 on_click=lambda _e, key=key: choose_orientation(key))
                for key, label in (
                    ("auto", tr("Fullscreen: by the video's shape", "全屏方向：跟随视频", "全画面の向き：動画に合わせる")),
                    ("landscape", tr("Fullscreen: always landscape", "全屏方向：始终横屏", "全画面の向き：常に横")),
                    ("portrait", tr("Fullscreen: always portrait", "全屏方向：始终竖屏", "全画面の向き：常に縦")),
                )
            ]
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
        if chapters:
            extras.append(player_extras.chapter_menu(page, chapters, lambda start: page.run_task(seek_to, start)))
        extras.append(settings_menu(play))
        if pip:
            extras.append(ft.IconButton(
                icon=AppIcon.PICTURE_IN_PICTURE, icon_color=palette.on_cover_scrim,
                tooltip=tr("Picture-in-picture", "画中画", "ピクチャー・イン・ピクチャー"),
                on_click=lambda _e: page.run_task(picture_in_picture)))
        if shell.caps.rotate and not mini:
            extras.append(ft.IconButton(
                icon=AppIcon.ROTATE, icon_color=palette.on_cover_scrim,
                tooltip=tr("Rotate the fullscreen video", "旋转全屏方向", "全画面の向きを切り替え"),
                on_click=lambda _e: rotate()))
        content = PlayerVideo(
            playlist=[ftv.VideoMedia(browser_src(page, play.url))],
            title=privacy.media_title(title),
            autoplay=source.get("autoplay", True),
            fill_color=palette.scrim,
            fit=ft.BoxFit.COVER if crop else ft.BoxFit.CONTAIN,
            playback_rate=rate,
            volume=start_volume,
            subtitle_track=subtitle[1] if subtitle is not None else None,
            on_volume_change=lambda e: _volume_changed(page, e.data),
            playlist_mode=ftv.PlaylistMode.SINGLE if loop and sleep_choice(page) != SLEEP_END_OF_VIDEO else ftv.PlaylistMode.NONE,
            fullscreen=fullscreen,
            pause_upon_entering_background_mode=not (background or listen),  # minimized / tray (desktop), home or lock (Android)
            background_playback=pip and (background or listen),
            auto_picture_in_picture=pip and not listen and bool(app_config.playback_auto_pip_enabled),
            wakelock=not listen,  # listening: the screen may go dark on its own
            fullscreen_orientation=orientation,
            controls=player_controls(shell.caps.mobile, width, palette.primary, extras, seek, mini=mini),
            expand=True,
            on_error=lambda e: failed(str(e.data or "")),
            on_complete=completed,
            on_duration_change=loaded,
            on_enter_fullscreen=lambda _e: change_fullscreen(True),
            on_exit_fullscreen=lambda _e: change_fullscreen(False),
            media_subtitle=privacy.media_subtitle(media_line),
            # (None leaves the notification's 10-second jumps in place of previous / next)
            has_previous=True if on_previous is not None else None,
            has_next=True if on_next is not None else None,
            on_media_command=media_command,
        )
        player.current = content
    stack: list[ft.Control] = [ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=content)]
    if up_next and next_title:
        stack.append(player_extras.UpNext(next_title, up_next, go_next, lambda: set_up_next(""),
                                          key=f"up-next:{video_id}:{up_next}"))
    elif skip_shown is not None and play is not None:
        stack.append(player_extras.skip_button(page, skip_shown, skip,
                                               (lambda: go_next(False)) if next_title and on_next is not None else None))
    if ab.state.start >= 0 and play is not None:
        stack.append(ft.Container(
            left=Space.SM, top=Space.SM, border_radius=Radius.FULL, bgcolor=palette.cover_scrim,
            padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.XS), tooltip=loop_label(ab.state),
            on_click=lambda _e: page.run_task(ab.step),
            content=ft.Text(loop_text(ab.state), style=text_style(TYPE.label, color=palette.on_cover_scrim))))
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
