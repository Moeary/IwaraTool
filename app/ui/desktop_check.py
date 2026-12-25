"""Desktop self-check of a packaged build (``build.py`` smoke test, ``IWARATOOL_SMOKE_DESKTOP=1``).

Runs inside the packaged app, against its temporary smoke-test data folder:

- close to tray / Dock: a close request with "keep running" on must make the
  native window report HIDE (tray) or MINIMIZE (Dock), or report SHOW /
  RESTORE when shown again (events come from the Flutter client, so they
  prove the window really changed);
- the Windows tray icon is running;
- launch at login: the entry for this executable is written, read back and
  removed (macOS / Linux in a temporary home; Windows in the real Run key, left
  as it was);
- a system notification is accepted by the OS command;
- audio tracks (``IWARATOOL_SMOKE_TRACKS``: a short file with two of them, made by ``build.py``): the
  patched flet-video lists both, switches to the second and reports it playing;
- a playlist put in another order (the audio player's shuffled queue): the entry that plays goes on;
- the audio player's subtitle panel (``lyrics_view.dart``) is in this client and glides to a new line.
  A window that draws nothing (GitHub's macOS machines) cannot show it: one of Flet's own controls,
  put next to it, tells that apart from a panel that does not work.  The next two are left out there;
- the picture behind the audio player (``backdrop_view.dart``) is read from a file and drawn, sharp and blurred;
- a control Flutter cannot build is reported by this client (``client_errors.dart``), and nothing else failed.

Returns a report; ``failures`` lists what did not work.
"""
from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import flet as ft

from ..config import app_config
from ..core import login_items, system_notify, web_session
from .platform import tray
from .services import failures

WAIT = 8.0
STEP = 15.0  # any one client round trip; a step that hangs is reported, not waited for
HIDDEN = {ft.WindowEventType.HIDE, ft.WindowEventType.MINIMIZE}
# SHOW / RESTORE only follow a hidden / minimized window, so they also prove the close step
# (on macOS the client reports RESTORE but not MINIMIZE for a minimize the app asked for).
SHOWN = {ft.WindowEventType.SHOW, ft.WindowEventType.RESTORE}


async def _wait_for(events: list, wanted: set, start: int, wait: float = WAIT) -> str:
    deadline = asyncio.get_running_loop().time() + wait
    while asyncio.get_running_loop().time() < deadline:
        for event in events[start:]:
            if event in wanted:
                return event.value
        await asyncio.sleep(0.1)
    return ""


# What a client reports even without a window session: our own CLOSE, and the start-up resize.
_NO_SESSION_EVENTS = (ft.WindowEventType.CLOSE, ft.WindowEventType.RESIZE, ft.WindowEventType.RESIZED)


async def _window(page: ft.Page, report: dict) -> None:
    app_config.minimize_to_tray = True  # the smoke test's own temporary settings
    tray.sync(page)
    service = tray.service(page)
    report["tray_running"] = service.running
    if sys.platform == "win32" and not service.running:
        report["failures"].append("the tray icon did not start")
    service.hint_shown = True  # the notification is checked on its own below
    events: list = []
    handler = page.window.on_event

    async def recording(event) -> None:
        events.append(event.type)
        if handler is not None:
            await handler(event)

    page.window.on_event = recording
    page.update()
    await asyncio.sleep(1.0)  # let the window settle (initial FOCUS / SHOW)
    start = len(events)
    report["step"] = "close"
    # what the red button / X sends
    await asyncio.wait_for(recording(SimpleNamespace(type=ft.WindowEventType.CLOSE)), STEP)
    report["after_close"] = await _wait_for(events, HIDDEN, start, wait=3.0)
    start = len(events)
    report["step"] = "show"
    await asyncio.wait_for(service.show_window(), STEP)
    report["after_show"] = await _wait_for(events, SHOWN, start)
    report["window_events"] = [e.value for e in events]
    if not [e for e in events if e not in _NO_SESSION_EVENTS]:
        # No native event beyond the start-up resize: a client without a window session that would
        # minimize or hide (the CI Macs).  Nothing to judge by; say so instead of passing or failing.
        report["window_check"] = "inconclusive: this client reports no window events"
    elif not report["after_close"] and not report["after_show"]:
        report["failures"].append("closing with keep-running on did not hide or minimize the window")
    elif not report["after_show"]:
        report["failures"].append("the window did not come back")
    else:
        report["window_check"] = "passed"
    report["step"] = "done"
    service.stop()
    page.window.on_event = handler


def _login_item(report: dict) -> None:
    if not login_items.is_supported():
        return
    args = login_items.launch_arguments()
    report["login_command"] = args
    target = args[-1] if sys.platform == "darwin" else args[0]  # the bundle `open -a` starts, or the exe
    if not Path(target).exists():
        report["failures"].append(f"launch-at-login target {target} does not exist")
    if sys.platform == "win32":
        was = login_items.is_enabled()
        login_items.set_enabled(True)
        enabled = login_items.is_enabled()
        if not was:
            login_items.set_enabled(False)
        report["login_item"] = enabled and (was or not login_items.is_enabled())
    else:
        with tempfile.TemporaryDirectory() as home:
            login_items.set_enabled(True, home=Path(home), args=args)
            enabled = login_items.is_enabled(home=Path(home))
            login_items.set_enabled(False, home=Path(home))
            report["login_item"] = enabled and not login_items.is_enabled(home=Path(home))
    if not report["login_item"]:
        report["failures"].append("the launch-at-login entry could not be written, read and removed")


async def _audio_tracks(page: ft.Page, report: dict, path: str) -> None:
    """flet-video's audio tracks on a file with two: listed, switched, and the switch told."""
    import flet_video as ftv

    from .components.player_controls import PlayerVideo

    told: list[str] = []  # the playing track of each report, which the player's menu is made from

    def playing(tracks) -> str:
        return next((track.id for track in tracks if track.selected), "")

    video = PlayerVideo(playlist=[ftv.VideoMedia(path)], autoplay=True, volume=0, width=160, height=90,
                        on_media_tracks_change=lambda e: told.append(playing(e.audio)))
    page.overlay.append(video)
    page.update()
    try:
        found: list = []
        deadline = asyncio.get_running_loop().time() + WAIT
        while asyncio.get_running_loop().time() < deadline:  # the tracks are known once the file opened
            found = await video.get_audio_tracks()
            if len(found) >= 2 and playing(found):
                break
            await asyncio.sleep(0.3)
        tracks = [track.id for track in found]
        report["audio_tracks"] = tracks
        if len(tracks) < 2:
            report["failures"].append(f"audio tracks: expected two, got {found!r}")
            return
        if not await video.set_audio_track(tracks[1]):
            report["failures"].append("audio tracks: set_audio_track refused the second track")
            return
        await asyncio.sleep(0.5)
        now = playing(await video.get_audio_tracks())
        report["audio_track_after_switch"] = now
        report["audio_tracks_told"] = told
        if now != tracks[1]:
            report["failures"].append(f"audio tracks: still playing {now!r} after switching to {tracks[1]!r}")
        if told[-1:] != [tracks[1]]:
            report["failures"].append(f"audio tracks: the switch was not reported ({told!r})")
    finally:
        page.overlay.remove(video)
        page.update()


async def _playlist_order(page: ft.Page, report: dict, path: str) -> None:
    """``arrange_playlist`` (scripts/tools/player_order.dart) on the same short file under three names."""
    import shutil

    import flet_video as ftv

    from .components.initial_seek import milliseconds
    from .components.player_controls import PlayerVideo

    with tempfile.TemporaryDirectory() as folder:
        files = [shutil.copy(path, Path(folder) / f"{name}{Path(path).suffix}") for name in "abc"]
        places: list[int] = []
        video = PlayerVideo(playlist=[ftv.VideoMedia(str(file)) for file in files], autoplay=True, volume=0,
                            playlist_mode=ftv.PlaylistMode.SINGLE, width=160, height=90,
                            on_playlist_index_change=lambda e: places.append(e.index))
        page.overlay.append(video)
        page.update()

        async def moment() -> int:
            return milliseconds(await video.get_current_position())

        try:
            deadline = asyncio.get_running_loop().time() + WAIT
            while not places and asyncio.get_running_loop().time() < deadline:  # (open)
                await asyncio.sleep(0.1)
            await video.jump_to(2)
            while not 300 <= await moment() <= 1500 and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.05)
            before, told = await moment(), len(places)
            place = await video.arrange([2, 0, 1])
            after = await moment()
            video.playlist = [video.playlist[at] for at in (2, 0, 1)]
            video.update()
            await asyncio.sleep(0.6)
            later = await moment()
            during = set(places[told:]) - {0}  # the moves themselves are not told
            await video.jump_to(2)  # back to the place it had before the new order: told again
            await asyncio.sleep(0.6)
            report["playlist_order"] = {"place": place, "moments": [before, after, later], "places": places}
            if place != 0 or not before <= after < later or during or places[-1:] != [2]:
                report["failures"].append(f"playlist order: {report['playlist_order']}")
        finally:
            page.overlay.remove(video)
            page.update()


async def _lyrics_view(page: ft.Page, report: dict) -> None:
    from ..core.asmr.lyrics import Line
    from .components.lyrics_view import LyricsView, encoded

    lines = tuple(Line(index * 1000, 0, f"line {index}") for index in range(40))
    view = LyricsView(lines=encoded(lines), near=2, active=2, width=300, height=200)
    drawn = asyncio.Event()
    probe = ft.Container(width=20, height=20, on_size_change=lambda _e: drawn.set())
    page.overlay.extend((probe, view))
    page.update()
    try:
        try:
            await asyncio.wait_for(drawn.wait(), WAIT)
        except TimeoutError:
            if sys.platform != "darwin":
                raise
            report["lyrics_check"] = "inconclusive: this window draws no frames"
            return
        await asyncio.sleep(0.5)
        first = await view.get_offset()
        view.near = view.active = 6
        view.update()
        await asyncio.sleep(2)
        second = await view.get_offset()
        report["lyrics_view"] = [first, second]
        if not 0 < first < second:
            report["failures"].append(f"subtitle panel: went from {first} to {second}")
    finally:
        page.overlay.remove(view)
        page.overlay.remove(probe)
        page.update()


def _picture(width: int, height: int) -> bytes:
    """A small PNG, gray from left to right."""
    import struct
    import zlib

    def part(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    row = b"\0" + bytes(x * 255 // width for x in range(width))
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + part(b"IDAT", zlib.compress(row * height)) + part(b"IEND", b""))


async def _backdrop_view(page: ft.Page, report: dict) -> None:
    from .components.backdrop_view import BackdropView

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "picture.png"
        path.write_bytes(_picture(400, 300))
        tones: list = []
        view = BackdropView(src=str(path), width=200, height=200, on_tones=lambda e: tones.append(e.data))
        page.overlay.append(view)
        page.update()
        try:
            sizes = []
            for blur in (0, 60):
                view.blur = blur
                view.update()
                await asyncio.sleep(1)
                sizes.append(await view.get_drawn())
            report["backdrop_view"] = {"sizes": sizes, "tones": tones}
            sharp, blurred = sizes
            if sharp != (400, 300) or not 0 < blurred[1] < 300 or len(tones) != 1:
                report["failures"].append(f"picture behind the player: drawn as {sizes}, tones {tones}")
        finally:
            page.overlay.remove(view)
            page.update()


async def _client_errors(page: ft.Page, report: dict) -> None:
    broken = ft.Row(wrap=True, controls=[ft.Text("self-check", expand=True)])  # a row that wraps has no rest to take
    page.overlay.append(broken)
    page.update()
    try:
        for _ in range(int(WAIT * 4)):
            await asyncio.sleep(0.25)
            if heard := [text for text in failures.client_told if "ParentData" in text]:
                report["client_errors"] = heard[0]
                return
        report["failures"].append("client errors: a control that cannot be built was not reported")
    finally:
        page.overlay.remove(broken)
        page.update()


async def run(page: ft.Page) -> dict:
    report: dict = {"failures": [], "http": web_session.description()}
    import os

    if web_session.curl is None:  # every desktop has a build of it: the package must have it and load it
        report["failures"].append(f"curl_cffi did not load: {report['http']}")

    tracks_file = os.environ.get("IWARATOOL_SMOKE_TRACKS", "")
    if tracks_file:
        try:
            await asyncio.wait_for(_audio_tracks(page, report, tracks_file), 2 * STEP)
        except Exception as exc:
            report["failures"].append(f"audio track check: {exc!r}")
        try:
            await asyncio.wait_for(_playlist_order(page, report, tracks_file), 2 * STEP)
        except Exception as exc:
            report["failures"].append(f"playlist order check: {exc!r}")
    try:
        await asyncio.wait_for(_lyrics_view(page, report), STEP)
    except Exception as exc:
        report["failures"].append(f"subtitle panel check: {exc!r}")
    if "lyrics_check" not in report:  # this window draws frames: without them no control is built
        try:
            await asyncio.wait_for(_backdrop_view(page, report), STEP)
        except Exception as exc:
            report["failures"].append(f"backdrop check: {exc!r}")
        try:
            await asyncio.wait_for(_client_errors(page, report), STEP)
        except Exception as exc:
            report["failures"].append(f"client errors check: {exc!r}")
    if tray.available():
        try:
            await asyncio.wait_for(_window(page, report), 4 * STEP)
        except Exception as exc:  # report, never hang the smoke test (TimeoutError names the step)
            report["failures"].append(f"window check ({report.get('step', 'start')}): {exc!r}")
    try:
        await asyncio.wait_for(asyncio.to_thread(_login_item, report), STEP)
    except Exception as exc:
        report["failures"].append(f"login item check: {exc!r}")
    report["notification"] = await asyncio.to_thread(
        system_notify.notify, "IwaraTool", "Packaged build self-check")
    if not report["notification"] and sys.platform in ("win32", "darwin"):
        report["failures"].append("the system notification command failed")
    report["failures"] += [f"a part of the interface failed (see the log): {what}" for what in failures.recent]
    return report
