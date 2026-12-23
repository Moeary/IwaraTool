"""The audio player's session: one work's queue playing on across pages (``components/audio_player.py``).

``play(work, nodes, start)`` builds the queue (the start track's folder),
resolves every track to its downloaded copy or a loopback stream, and hands
the list to the one hidden player the host mounts.  The host reports the
player; this store moves through the queue, follows the position (subtitle
line, resume point) and releases the streams when the queue stops.

One thing plays at a time: a video page's player pauses the queue, and the
queue stops the video mini player.  The sleep timer pauses it like a video.
"""
from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field

import flet as ft

from ...core.asmr import lyrics as asmr_lyrics
from ...core.asmr.models import Node, Work
from ...core.asmr import tree as asmr_tree
from ...core.asmr.playback import Track, queue, subtitle_lines, subtitle_lines_at
from ...i18n import tr
from ...logging_setup import get_logger
from ..components.ab_loop import ABLoop

logger = get_logger(__name__)

POLL_SECONDS = 0.5
SAVE_EVERY = 10  # polls between progress checkpoints
RESUME_MIN_MS = 5000
VOLUME_SETTLE = 1.0  # seconds after a change here in which the player still reports the steps before it
RESTORE_DAYS = 14  # an older queue is not put back at start-up


@ft.observable
@dataclass
class AudioState:
    work_key: str = ""
    work_title: str = ""
    cover: str = ""
    tracks: tuple[Track, ...] = ()
    sources: tuple[str, ...] = ()  # one playable address per track
    index: int = 0
    serial: int = 0  # a new queue: the host mounts a new player
    loading: bool = False
    error: str = ""
    playing: bool = False
    position: int = 0  # ms
    duration: int = 0
    lyrics: tuple[asmr_lyrics.Line, ...] = ()
    lyric: int = -1  # the line spoken, -1 between lines
    near: int = -1  # the last line begun: the subtitle panel stays on it between lines
    volume: float = 100.0  # 0–100, shared with the video players
    lyrics_state: str = ""  # "" while loading, "none" (no lines in the file) or "failed"
    expanded: bool = False
    start_index: int = 0
    loop: str = "off"  # off / one / all
    panel: str = ""  # the expanded view's side: "cover" / "lyrics" / "queue" / "marks", "" = by the track (subtitles first)
    revision: int = field(default=0)


@ft.observable
@dataclass
class NowPlaying:
    """Changes only with the track: pages that mark the playing file subscribe to this, not to the
    position updates twice a second."""
    work_key: str = ""
    track_key: str = ""


class PlayerRef:
    """Holds the mounted player; hashable by identity, as the sleep timer keeps refs in a set."""

    __slots__ = ("current", "__weakref__")

    def __init__(self):
        self.current = None


class AudioSession:
    def __init__(self, shell, manager):
        self.shell = shell
        self.manager = manager
        self.state = AudioState()
        self.now = NowPlaying()
        self.ref = PlayerRef()  # the mounted player (the sleep timer pauses it)
        self.loop = ABLoop(shell.page, self.ref)
        self._held: list[str] = []
        self._lyrics: dict[str, list] = {}
        self._pending_seek: tuple[int, int] | None = None
        self._moment: tuple[str, int] | None = None  # (track, ms) to start at, over its resume point
        self._duration_for = -1  # the track whose duration the player reported
        self._autoplay = True  # False once something paused the queue before it started
        self._jump_target = -1  # the track the listener jumped to: its change is not the queue moving on
        self._wanted = ""  # the track a queue being prepared starts at
        self._adult = False  # the queue's work is not all-ages
        self._offline = False  # the queue plays the downloaded files only
        self._starting = False  # the player reports its first track before it jumps to the chosen one
        self._to_mark: tuple[int, int] | None = None  # (work, sign-in) marked "Listening" once a track plays
        self._history_meta: dict | None = None  # the work's history entry, written once a track plays
        self.requests = 0  # play requests so far (a work card's "Play" checks it is still the latest)
        self._session = 0
        self._registered = False
        self._sampled: tuple[int, float] | None = None  # (position, when) while playing: the time between polls
        self._volume_set = float("-inf")
        self._loud = 0.0  # the volume before a mute
        from ..components.player import on_sleep

        on_sleep(shell.page, self.pause)  # the timer also holds a queue that is still being prepared

    @property
    def active(self) -> bool:
        return bool(self.state.tracks)

    @property
    def track(self) -> Track | None:
        tracks = self.state.tracks
        return tracks[self.state.index] if 0 <= self.state.index < len(tracks) else None

    # ── starting and stopping ────────────────────────────────────────────────

    def claim(self) -> int:
        """A number for a play request that starts later: it is stale once another request comes."""
        self.requests += 1
        return self.requests

    async def play(self, work: Work, nodes: tuple[Node, ...], start: Node | None = None, *,
                   offline: bool = False, at: str = "", quiet: bool = False, moment: int | None = None) -> None:
        """``offline``: the downloaded files (the library); a queue streaming the same tracks is rebuilt.
        ``at``: the work's queue, from this track on (continuing where the history says it stopped).
        ``moment``: start that track there (ms), whatever its resume point.
        ``quiet``: put back at start-up: it waits paused, stops nothing else and reports no failure."""
        from ..components.player import _pause_all, release, resolve_source  # one player module owns streams

        tracks, index = queue(work.work_id, nodes, start)
        if at and start is None:
            index = next((i for i, track in enumerate(tracks) if track.key == at), index)
        if not tracks:
            if quiet:
                return
            from ..services.notify import notice

            notice(self.shell.page, "warning", tr("Nothing to play", "没有可播放的音轨", "再生できるトラックがありません"))
            return
        current = self.track
        self.requests += 1  # a newer play request: an older one still loading must not start
        same = current and self.state.work_key == work.key and [t.key for t in tracks] == [t.key for t in self.state.tracks]
        if same and offline == self._offline:  # (an online queue is rebuilt from the downloads, and back)
            if self.ref.current is None:
                # Not playing yet (being prepared, or the player not mounted): it starts at the newer choice.
                self._wanted = tracks[index].key
                self._moment = (self._wanted, moment) if moment is not None else None
                self._autoplay = self._autoplay or not quiet
                if moment is not None and index == self.state.index:
                    self._pending_seek = (index, max(1, moment))  # prepared already, for its resume point
                if not self.state.loading:
                    self.state.start_index = next((i for i, t in enumerate(self.state.tracks) if t.key == self._wanted),
                                                  self.state.start_index)
                return
            await self.jump(index, moment)  # the same queue: move within it
            return
        self.stop()
        self._session += 1
        self._autoplay = not quiet
        self._moment = (tracks[index].key, moment) if moment is not None else None
        session = self._session
        account = getattr(self.shell, "asmr_account", None)
        self._to_mark = (work.work_id, account.state.epoch) if account is not None and account.signed_in else None
        from .provenance import current_trail

        self._history_meta = {"title": work.title, "author": work.circle.name if work.circle else "",
                              "cover": work.thumbnail or work.cover,
                              "trail": () if quiet else current_trail(self.shell)}  # () keeps the known way
        # Set with the session, before anything is awaited: a stale request never writes them.
        self._adult, self._offline = work.adult, offline
        state = self.state
        state.work_key, state.work_title, state.cover = work.key, work.title, work.cover or work.thumbnail
        state.tracks, state.index, state.start_index = tuple(tracks), index, index
        state.loading, state.error, state.sources = True, "", ()
        state.position = state.duration = 0
        state.lyrics, state.lyric, state.near = (), -1, -1
        self._sync_volume()
        if not quiet:
            self.shell.stop_mini()
            await _pause_all(self.shell.page)
        manager = self.manager

        held: list[str] = []  # streams registered so far, released when anything fails
        abandoned = threading.Event()  # the caller was cancelled: the worker releases what it makes

        chosen = tracks[index]
        explicit = start is not None or moment is not None  # a track picked by hand; the work's "Play" starts at the first that works
        self._wanted = chosen.key

        def offline_source(key: str):
            """Only the downloaded copy: the library never goes online for a missing file."""
            from ...core.playback import video_player
            from ..components.player import PlaySource

            local = video_player.downloaded_target(key, manager)
            if not local:
                raise FileNotFoundError(key)
            return PlaySource(local, local=True)

        def nas_copies() -> set[str] | None:
            """Tracks the paired NAS has (one request), or None when no NAS is paired. An NAS
            that cannot be reached has none: the queue streams instead of waiting on each track."""
            from ...core.remote import connection

            remote = connection.active()
            if remote is None or offline:
                return None
            try:
                states = remote.download_states([track.key for track in tracks])
            except Exception:
                logger.info("The NAS did not answer: the queue streams from the site", exc_info=True)
                return set()
            return {key for key, value in states.items() if str((value or {}).get("status", "")) == "downloaded"}

        def resolve_all() -> list[tuple[Track, str]]:
            found = []
            on_nas = nas_copies()
            for track in tracks:
                if abandoned.is_set():
                    break
                # quality "" skips the copy lookup and streams (the NAS has no copy, or is away).
                quality = "" if on_nas is not None and track.key not in on_nas else None
                try:
                    play = offline_source(track.key) if offline else resolve_source(manager, track.key, "", quality)
                except Exception:
                    if offline:
                        logger.info("Leaving a missing download out of the queue", exc_info=True)
                        continue
                    if track is chosen and explicit:
                        raise  # the track asked for must play; another one is just left out
                    logger.info("Leaving a track out of the queue", exc_info=True)
                    continue
                if play.proxied:
                    if abandoned.is_set():
                        release(play.url)
                        break
                    held.append(play.url)
                found.append((track, play.url))
            return found

        try:
            found = await asyncio.to_thread(resolve_all)
        except asyncio.CancelledError:
            abandoned.set()
            for url in list(held):
                release(url)
            if session == self._session:
                self.stop()  # no bar left loading forever
            raise
        except Exception as exc:
            for url in held:
                release(url)
            if session == self._session:
                logger.warning("Could not prepare the queue", exc_info=True)
                self.stop()  # nothing half-made: playing the work again starts over
                if quiet:
                    return
                from ..services.notify import notice

                notice(self.shell.page, "error", tr("Could not play the work", "无法播放该作品", "作品を再生できません"),
                       str(exc))
            return
        from ...core import asmr

        sfw = work.adult and getattr(self.shell.state, "rating", "") == "general"
        if session != self._session or held and not asmr.enabled() or sfw or not found:
            # Gone, ASMR.one was turned off (or the rating went SFW) while the streams were being
            # prepared, or nothing downloaded is left to play.
            for url in held:
                release(url)
            if session == self._session:
                self.stop()
                if not found and not sfw and not quiet:
                    from ..services.notify import notice

                    notice(self.shell.page, "warning", tr("Nothing to play", "没有可播放的音轨", "再生できるトラックがありません"))
            return
        self._held = held
        tracks = [track for track, _url in found]
        index = next((i for i, track in enumerate(tracks) if track.key == self._wanted),
                     next((i for i, track in enumerate(tracks) if track.key == chosen.key), 0) if tracks else 0)
        self._starting = index != 0  # the player opens at the first track, then jumps to this one
        state.tracks, state.index, state.start_index = tuple(tracks), index, index
        state.sources = tuple(url for _track, url in found)
        state.loading = False
        state.serial += 1
        self._register()
        await self._prepare_track(index)
        self.shell.page.run_task(self._follow, session)

    async def play_from(self, work, nodes, track_key: str, position_ms: int) -> None:
        """A work from a moment in one of its tracks (a time bookmark), in the very file marked."""
        from ...core.asmr import file_key

        track = self.track
        here = self.state.work_key == work.key
        if here and self.ref.current is not None and not self.state.loading:
            if track is not None and track.key == track_key and self._duration_for == self.state.index:
                self.claim()  # a work still loading to play must not take over
                await self.seek_to(position_ms)
                if not self.state.playing:
                    await self.toggle()
                return
            index = next((i for i, item in enumerate(self.state.tracks) if item.key == track_key), -1)
            if index >= 0:
                self.claim()
                await self.jump(index, position_ms)
                return
        start = None
        if all(item.key != track_key for item in queue(work.work_id, nodes)[0]):
            # Another version of the track than the work's own queue takes: with its folder, as if picked by hand.
            start = next((node for node in asmr_tree.files(nodes)
                          if node.is_audio and file_key(work.work_id, node.file_id) == track_key), None)
            if start is None:
                from ..services.notify import notice

                notice(self.shell.page, "warning", tr("That track is no longer in the work", "作品里已没有这条音轨",
                                                      "このトラックは作品にもうありません"))
                return
        await self.play(work, nodes, start, at=track_key, offline=here and self._offline, moment=position_ms)

    async def restore(self) -> None:
        """Start-up: the work last left part-way (within ``RESTORE_DAYS``) waits in the bar, paused at
        its track, as Settings → History and privacy allows. Anything played meanwhile wins."""
        from ...config import app_config
        from ...core import asmr
        from ...core.asmr import client

        history = getattr(self.shell, "play_history", None)
        from .play_history import recorded

        if (history is None or not app_config.audio_restore_queue or not asmr.enabled()
                or not recorded(asmr.SOURCE)):  # the history is off (or keeps no ASMR.one plays)
            return
        token = self.requests
        try:
            entries = await history.recent(site=asmr.SOURCE, limit=1)
        except Exception:
            return
        last = entries[0] if entries else None
        if (last is None or not last.resumable or not last.part_key
                or time.time() - last.last_played > RESTORE_DAYS * 86400):
            return
        work_id, _file = asmr.parse_key(last.key)
        if not work_id:
            return
        try:
            work, nodes = await asyncio.gather(asyncio.to_thread(client.work, work_id),
                                               asyncio.to_thread(client.tracks, work_id))
        except Exception:
            logger.info("The last audio queue could not be put back", exc_info=True)
            return
        if self.requests != token or self.active or getattr(self.shell, "_closed", False):
            return  # something was played while it loaded
        if work.adult and getattr(self.shell.state, "rating", "") == "general":
            return
        await self.play(work, nodes, None, at=last.part_key, quiet=True)

    def rating_changed(self, rating: str) -> None:
        """SFW now: a work that is not all-ages stops (an all-ages one plays on)."""
        if rating == "general" and self._adult and self.active:
            self.stop()

    def stop_online(self) -> None:
        """ASMR.one was turned off: a queue streaming from it stops (downloaded files play on)."""
        if self._held:
            self.stop()

    def stop(self) -> None:
        from ..components.player import _keep_volume, _unregister_player, release

        self._remember()
        self._moment = None
        self.loop.clear()
        self._history_meta = None
        history = getattr(self.shell, "play_history", None)
        if history is not None and self.state.work_key:
            history.stopped(self.state.work_key)
        self._session += 1
        for url in self._held:
            release(url)
        self._held = []
        if self._registered:
            _unregister_player(self.shell.page, self.ref)
            self._registered = False
        _keep_volume(self.shell.page)
        self.ref.current = None
        self._pending_seek = None
        self._duration_for = -1
        self._jump_target = -1
        self._starting = False
        state = self.state
        state.tracks, state.sources, state.work_key = (), (), ""
        self.now.work_key = self.now.track_key = ""
        state.playing = state.loading = state.expanded = False
        state.lyrics, state.lyric, state.near, state.error = (), -1, -1, ""
        self._sampled = None

    def _register(self) -> None:
        from ..components.player import _register_player

        if not self._registered:
            _register_player(self.shell.page, self.ref)
            self._registered = True

    # ── the player's controls ────────────────────────────────────────────────

    async def _quiet_others(self) -> None:
        """Audio and a video never play together: resuming the queue pauses the page's videos."""
        from ..components.player import _pause_all

        await _pause_all(self.shell.page, keep=self.ref)

    async def toggle(self) -> None:
        video = self.ref.current
        self._sampled = None  # the line holds until the next poll says it plays
        if video is not None:
            try:
                if not self.state.playing:
                    await self._quiet_others()
                await video.play_or_pause()
            except Exception:
                logger.debug("Play / pause failed", exc_info=True)

    async def pause(self) -> None:
        self._autoplay = False  # a queue still being prepared must not start on its own later
        video = self.ref.current
        if video is not None:  # (state.playing lags behind the player until the next poll)
            try:
                await video.pause()
            except Exception:
                logger.debug("Pausing the queue failed", exc_info=True)

    async def jump(self, index: int, moment: int | None = None) -> None:
        """Move to a track of the queue; ``moment``: and start it there (ms)."""
        video = self.ref.current
        if video is None or not 0 <= index < len(self.state.tracks):
            return
        self._remember()
        self._autoplay = True
        self._jump_target = index if index != self.state.index else -1  # (the same track sends no change)
        track = self.track
        self._moment = (self.state.tracks[index].key, moment) if moment is not None else None
        if moment is not None and index == self.state.index:
            self._pending_seek = (index, max(1, moment))  # its length is not known yet: the seek waits for it
        if index == self.state.index and track and track.subtitle and self.state.lyrics_state == "failed":
            self.state.lyrics_state = ""
            self.shell.page.run_task(self._load_lyrics, index, track)  # the same track again: retry
        try:
            await self._quiet_others()
            await video.jump_to(index)
            await video.play()
        except Exception:
            self._jump_target = -1
            logger.debug("Jumping in the queue failed", exc_info=True)

    async def step(self, offset: int) -> None:
        index = self.state.index + offset
        if offset < 0 and self.state.position > 3000:
            await self.seek_to(0)  # like any player: back first restarts the track
            return
        if 0 <= index < len(self.state.tracks):
            await self.jump(index)

    async def seek_by(self, offset_ms: int) -> None:
        await self.seek_to(max(0, self.state.position + offset_ms))

    async def seek_to(self, position_ms: int) -> bool:
        video = self.ref.current
        if video is None:
            return False
        duration = self.state.duration
        target = max(0, min(int(position_ms), duration - 500 if duration else int(position_ms)))
        try:
            await video.seek(target)
        except Exception:
            logger.debug("Seeking failed", exc_info=True)
            return False
        self._set_position(target)
        return True

    async def play_at(self, position_ms: int) -> None:
        """Play from a moment of this track (a subtitle line picked), also when it was paused."""
        if not await self.seek_to(position_ms):
            return
        try:
            await self._quiet_others()
            await self.ref.current.play()
        except Exception:
            logger.debug("Playing from a line failed", exc_info=True)

    async def add_mark(self) -> None:
        """Mark this moment; the line spoken names it."""
        from ..components.time_marks import add_mark

        state, track = self.state, self.track
        if track is not None:
            spoken = state.lyrics[state.near].text if 0 <= state.near < len(state.lyrics) else ""
            await add_mark(self.shell, track.key, state.position, spoken)

    # ── volume ───────────────────────────────────────────────────────────────

    def set_volume(self, level: float, *, keep: bool = True) -> None:
        """The queue's volume (0–100); the next video starts at it too.  ``keep``: remember it (not each
        step of a drag)."""
        from ..components.player import _keep_volume, _volume_changed

        self._volume_set = time.monotonic()
        _volume_changed(self.shell.page, level)
        self._sync_volume()
        if keep:
            _keep_volume(self.shell.page)

    def toggle_mute(self) -> None:
        if self.state.volume > 0:
            self._loud = self.state.volume
            self.set_volume(0)
        else:
            self.set_volume(self._loud or 100)

    def volume_reported(self, level) -> None:
        """The player's own report: right after a change here it still names the steps of the drag."""
        from ..components.player import _volume_changed

        if time.monotonic() - self._volume_set > VOLUME_SETTLE:
            _volume_changed(self.shell.page, level)
            self._sync_volume()

    def _sync_volume(self) -> None:
        """A video changed the volume meanwhile: they share it."""
        from ..components.player import _start_volume

        level = round(_start_volume(self.shell.page), 1)
        if level != self.state.volume:
            self.state.volume = level

    def key_action(self, action: str) -> bool:
        """A player shortcut while the full view is open."""
        page = self.shell.page
        if not self.state.expanded or not self.active:
            return False
        if action == "player_play_pause":
            page.run_task(self.toggle)
        elif action in ("player_seek_back", "player_seek_forward"):
            page.run_task(self.seek_by, -5000 if action == "player_seek_back" else 5000)
        elif action in ("player_volume_up", "player_volume_down"):
            self.set_volume(min(100, max(0, self.state.volume + (5 if action == "player_volume_up" else -5))))
        elif action == "player_mute":
            self.toggle_mute()
        elif action == "player_exit_fullscreen":
            self.set_expanded(False)
        else:
            return False
        return True

    def set_loop(self, mode: str) -> None:
        self.state.loop = mode if mode in ("off", "one", "all") else "off"

    def set_panel(self, panel: str) -> None:
        self.state.panel = panel if panel in ("cover", "lyrics", "queue", "marks") else ""

    def set_expanded(self, expanded: bool) -> None:
        self.state.expanded = bool(expanded) and self.active

    # ── events from the host ─────────────────────────────────────────────────

    async def loaded(self) -> None:
        """The player is ready: start at the chosen track (the playlist opens at its first)."""
        video = self.ref.current
        start = self.state.start_index
        if video is None:
            return
        try:
            if start:
                await video.jump_to(start)  # media_kit starts playing on a jump
                self.shell.page.run_task(self._settle, self._session)
            if self._autoplay:
                await video.play()
            else:
                await video.pause()  # something paused the queue while it was being prepared
        except Exception:
            logger.debug("Starting the queue failed", exc_info=True)

    async def _settle(self, session: int) -> None:
        """A player that never reports the start jump must not keep ignoring track changes."""
        await asyncio.sleep(2)
        if session == self._session:
            self._starting = False

    async def track_changed(self, index: int) -> None:
        from ..components.player import _sleep_at_end

        if not 0 <= index < len(self.state.tracks) or index == self.state.index and self.state.position:
            return
        if self._starting:
            if index != self.state.start_index:
                return  # the player's opening track, before it jumps to the chosen one
            self._starting = False  # the chosen track is on: changes from here on are the queue's
        moved_on = index != self._jump_target and index != self.state.index
        self._jump_target = -1
        self._remember()
        await self._prepare_track(index)
        # mpv moves to the next track itself: "end of this track" stops there.
        if moved_on and _sleep_at_end(self.shell.page):
            await self.pause()

    async def duration_known(self) -> None:
        from ..components.initial_seek import milliseconds

        if self._starting:
            return  # the opening track's length, before the jump to the chosen one
        video = self.ref.current
        try:
            duration = milliseconds(await video.get_duration()) if video is not None else 0
        except Exception:
            duration = 0
        if duration <= 0:
            return  # a player opening the queue may report 0 first: the resume waits for a real length
        self._duration_for = self.state.index
        await self._apply_pending_seek()

    async def _apply_pending_seek(self) -> None:
        """Seek to the resume point once both it and the track's duration are known (either comes first)."""
        pending = self._pending_seek
        if pending is None or pending[0] != self.state.index or self._duration_for != self.state.index:
            return
        self._pending_seek, moment = None, self._moment
        if await self.seek_to(pending[1]) and self._moment is moment:  # (not another one asked for meanwhile)
            self._moment = None  # reached: the track's own resume point counts again

    async def completed(self) -> None:
        """The last track ended (or one track, at the sleep timer's "end of this track")."""
        from ..components.player import _sleep_at_end

        self.shell.progress.remember(self.track.key if self.track else "", 0, 0)
        history = getattr(self.shell, "play_history", None)
        state = self.state
        if history is not None and state.work_key and state.loop == "off" and state.index >= len(state.tracks) - 1:
            history.finished(state.work_key)
        if _sleep_at_end(self.shell.page):
            await self.pause()

    # ── following the position ───────────────────────────────────────────────

    async def _prepare_track(self, index: int) -> None:
        state = self.state
        if state.index != index:
            self._duration_for = -1
        self.loop.clear()
        state.index, state.position, state.duration = index, 0, 0
        state.lyrics, state.lyric, state.near, state.lyrics_state = (), -1, -1, ""
        self._sampled = None
        track = self.track
        if track is None:
            return
        self.now.work_key, self.now.track_key = state.work_key, track.key
        # A moment asked for stays until it is reached: the player reports a queue's first track once more
        # after its jump, which prepares it again.
        if self._moment is not None and self._moment[0] != track.key:
            self._moment = None
        resume = await self.shell.progress.resume_position(track.key)
        if self.state.index != index or self.track is not track:
            return  # moved on while the resume point was read: that track sets its own
        if self._moment is not None:
            self._pending_seek = (index, max(1, self._moment[1]))  # (1: a track at 0 counts as not begun)
            await self._apply_pending_seek()
        elif resume >= RESUME_MIN_MS and (not track.duration or resume < track.duration * 1000 - 5000):
            self._pending_seek = (index, resume)
            await self._apply_pending_seek()  # the duration may have come while this was read
        else:
            self._pending_seek = None
        if track.subtitle is not None:
            self.shell.page.run_task(self._load_lyrics, index, track)

    async def _load_lyrics(self, index: int, track: Track) -> None:
        from ...core.asmr import parse_key
        from ...core.playback import video_player

        node = track.subtitle
        work_id, _file = parse_key(track.key)
        key = f"{work_id}/{node.file_id}"
        lines = self._lyrics.get(key)
        if lines is None:
            def work():
                from ...core.remote import connection

                # The copy the track itself plays from: on the NAS while one is paired, else here.
                copy = video_player.downloaded_target(f"asmr-{work_id}-{node.file_id}", self.manager)
                remote = connection.active()
                if copy and video_player.is_url(copy) and remote is not None:
                    return subtitle_lines_at(remote.client.session, copy, node.ext)
                return subtitle_lines(work_id, node, copy if copy and not video_player.is_url(copy) else "")

            try:
                lines = await asyncio.to_thread(work)
            except Exception:
                logger.debug("Subtitles did not load", exc_info=True)
                if self.state.index == index and self.track is track:
                    self.state.lyrics_state = "failed"  # not kept: playing the track again retries
                return
            self._lyrics[key] = lines
            if len(self._lyrics) > 64:
                self._lyrics.pop(next(iter(self._lyrics)))
        if self.state.index == index and self.track is track:
            self.state.lyrics_state = "" if lines else "none"
            self.state.lyrics = tuple(lines)
            self._show_line(self.state.position)

    def player_error(self, message: str) -> None:
        if message.lower().startswith(("can not open external file", "cannot open external file")):
            # mpv tries the .lrc beside a downloaded track as a subtitle on its own; the track still plays
            # (setting mpv_properties to stop it kept flet_video from reporting the playlist loaded).
            logger.debug("Audio player: %s", message)
            return
        self.state.error = message

    def _set_position(self, position: int) -> None:
        state = self.state
        state.position = position = max(0, position)  # media_kit reports a hair below 0 after a seek
        self._sampled = (position, time.monotonic()) if state.playing else None
        self._show_line(position)

    def _show_line(self, position: int) -> None:
        state = self.state
        if not state.lyrics:
            return
        line, near = asmr_lyrics.line_at(state.lyrics, position), asmr_lyrics.begun_at(state.lyrics, position)
        if line != state.lyric:
            state.lyric = line
        if near != state.near:
            state.near = near

    async def _until_poll(self, session: int) -> None:
        """Sleep to the next poll, changing the line on time when that falls between two polls."""
        end = time.monotonic() + POLL_SECONDS
        while (left := end - time.monotonic()) > 0:
            sampled, lyrics = self._sampled, self.state.lyrics
            change = -1
            if sampled is not None and lyrics:
                position = sampled[0] + int((time.monotonic() - sampled[1]) * 1000)
                change = asmr_lyrics.next_change(lyrics, position)
            if change < 0 or (change - position) / 1000 >= left:
                await asyncio.sleep(left)
                return
            await asyncio.sleep((change - position) / 1000)
            if session != self._session:
                return
            if self._sampled is sampled and self.state.lyrics is lyrics and not self._starting:
                self._show_line(change)

    async def _follow(self, session: int) -> None:
        from ..components.initial_seek import milliseconds

        polls = 0
        while session == self._session:
            await self._until_poll(session)
            self._sync_volume()
            video = self.ref.current
            if session != self._session or video is None:
                continue
            index = self.state.index  # a sample taken across a track change belongs to neither
            try:
                position = milliseconds(await video.get_current_position())
                duration = milliseconds(await video.get_duration())
                playing = bool(await video.is_playing())
            except Exception:
                continue
            if session != self._session:
                return
            state = self.state
            if state.index != index or self._starting:
                continue  # across a track change, or the opening track before the start jump
            if playing != state.playing:
                state.playing = playing
                self._sampled = None
            history = getattr(self.shell, "play_history", None)
            if history is not None and state.work_key:
                if playing and self._history_meta is not None:  # counted once a track really plays
                    meta, self._history_meta = self._history_meta, None
                    history.started(state.work_key, **meta)
                track = self.track
                if track is not None and duration:
                    history.progress(state.work_key, position, duration, playing=playing,
                                     part=(track.key, track.title, state.index, len(state.tracks)))
            if playing and self._to_mark:  # an unmarked work becomes "Listening" once it plays
                (work_id, epoch), self._to_mark = self._to_mark, None
                account = getattr(self.shell, "asmr_account", None)
                if account is not None and account.signed_in:
                    self.shell.page.run_task(account.played, work_id, epoch)
            if duration and duration != state.duration:
                state.duration = duration
            pending = self._pending_seek
            if pending is not None and pending[0] != state.index:
                self._pending_seek = pending = None  # left over from another track
            if pending is not None and duration > 0:
                # Tracks of the same length send no duration change: the poll has the length too.
                self._duration_for = state.index
                await self._apply_pending_seek()
            elif pending is None:
                self._set_position(position)
            polls += 1
            if polls % SAVE_EVERY == 0 and playing:
                self._remember()

    def _remember(self) -> None:
        track = self.track
        state = self.state
        if track is not None and state.duration and state.position:
            self.shell.progress.remember(track.key, state.position, state.duration)

    def close(self) -> None:
        self.stop()
