"""The desktop lyrics: a second, transparent window that stays on top and shows the line spoken.

Flet drives one window per client process.  The app's own executable, started with a page address,
is a plain client (that is how ``flet run`` uses it), so the lyrics window is such a client talking to
a small server inside this process: no second Python, and the same on Windows, macOS and Linux.  A
source run starts the development client the same way.

``_WATCH`` (a Windows job there) ends the client when this process goes away without closing it: a client left alone would
keep trying to reconnect, with its window on top of everything.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import flet as ft

from ...core.asmr.lyrics import Line
from ...i18n import tr
from ...logging_setup import get_logger
from ..components.audio_lyrics import row_layout
from ..icons import AppIcon
from ..runner import host_executable, is_packaged
from ..tokens import LYRIC_COLORS
from . import failures

logger = get_logger(__name__)

WIDTH = 900
TOOLBAR = 40
START_TIMEOUT = 20
COLORS = LYRIC_COLORS
SIZES = (20, 24, 28, 32, 38, 46)

# sh -c WATCH name EXE ARGS…: runs the client until it ends or the process that started this does.
_WATCH = ('"$@" & c=$!; trap \'kill -9 $c 2>/dev/null; exit 0\' TERM INT; '
          'while kill -0 $PPID 2>/dev/null && kill -0 $c 2>/dev/null; do sleep 2; done; kill -9 $c 2>/dev/null')


def client_executable() -> Path | None:
    """The program that shows a Flet page from an address."""
    if is_packaged():
        if sys.platform == "darwin":
            import ctypes

            size = ctypes.c_uint32(4096)
            buffer = ctypes.create_string_buffer(size.value)
            if ctypes.CDLL(None)._NSGetExecutablePath(buffer, ctypes.byref(size)):
                return None
            return Path(os.fsdecode(buffer.value))
        return host_executable()
    try:
        folder = Path(os.environ.get("FLET_VIEW_PATH") or "")
        if sys.platform == "darwin":
            app = next(folder.glob("*.app")) if folder.name else None
            return next((app / "Contents/MacOS").iterdir(), None) if app else None
        if not folder.name:
            from flet_desktop import ensure_client_cached

            folder = Path(ensure_client_cached()) / "flet"
        return folder / ("flet.exe" if sys.platform == "win32" else "flet")
    except (ImportError, OSError, StopIteration):
        logger.warning("No client for the lyrics window", exc_info=True)
        return None


def _end_with_this_process(process: subprocess.Popen):
    """Windows: a job that closes with this process takes the client along.  Returns its handle."""
    import ctypes
    from ctypes import wintypes

    class Limits(ctypes.Structure):
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", wintypes.DWORD), ("sets", ctypes.c_size_t * 2),
                    ("active", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("classes", wintypes.DWORD * 2),
                    ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    job = kernel.CreateJobObjectW(None, None)
    limits = Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (job and kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and kernel.AssignProcessToJobObject(job, wintypes.HANDLE(int(process._handle)))):
        logger.warning("The lyrics window would outlive a crash (%s)", ctypes.get_last_error())
    return job


def start_client(executable: Path, address: str) -> tuple[subprocess.Popen, object]:
    environ = {name: value for name, value in os.environ.items() if not name.startswith("FLET_")}
    environ["IWARATOOL_LYRICS_WINDOW"] = "1"  # the packaged Mac app then clears its window (flet_build.py)
    environ["FLET_HIDE_WINDOW_ON_START"] = "true"  # shown once it is transparent and in place
    quiet = dict(env=environ, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if sys.platform == "win32":
        process = subprocess.Popen([str(executable), address], **quiet)
        return process, _end_with_this_process(process)
    return subprocess.Popen(["/bin/sh", "-c", _WATCH, "iwaratool-lyrics", str(executable), address], **quiet), None


def fitting(text: str, size: float, rows: int = 2) -> float:
    """``size``, or smaller for a line that would need more rows than these."""
    line = (Line(0, 0, text),)
    while size > 16 and row_layout(line, WIDTH - 48, size, size)[0][0][0] > rows:
        size -= 2
    return size


class LyricsWindow:
    """One lyrics window from ``open`` to ``close``.  ``owner`` is the ``FloatingLyrics`` store."""

    def __init__(self, owner):
        self.owner = owner
        self.page: ft.Page | None = None
        self._server = None
        self._process: subprocess.Popen | None = None
        self._job = None
        self._executor: ThreadPoolExecutor | None = None
        self._ready = asyncio.Event()
        self._watcher: asyncio.Task | None = None
        self._closing = False

    async def open(self) -> bool:
        from flet.messaging.flet_socket_server import FletSocketServer

        executable = await asyncio.to_thread(client_executable)
        if executable is None or self._closing:
            return False
        try:
            self._executor = ThreadPoolExecutor(max_workers=2)
            self._server = FletSocketServer(loop=asyncio.get_running_loop(), on_session_created=self._connected,
                                            executor=self._executor)
            await self._server.start()
            if self._closing:
                await self._release()
                return False
            self._process, self._job = start_client(executable, self._server.page_url)
            await asyncio.wait_for(self._ready.wait(), START_TIMEOUT)
        except Exception:
            logger.warning("The lyrics window did not open", exc_info=True)
            await self.close()
            return False
        if self._closing:
            return False
        self._watcher = asyncio.create_task(self._watch_client(self._process))
        return True

    async def _connected(self, session) -> None:
        from flet.controls.context import _context_page, context

        page = session.page
        _context_page.set(page)
        context.reset_auto_update()
        try:
            await self._build(page)
        except Exception:
            logger.warning("Building the lyrics window failed", exc_info=True)

    async def _build(self, page: ft.Page) -> None:
        state = self.owner.state
        page.title = "IwaraTool " + tr("lyrics", "歌词", "歌詞")
        page.padding = 0
        page.bgcolor = ft.Colors.TRANSPARENT
        page.theme_mode = ft.ThemeMode.DARK
        window = page.window
        window.bgcolor = ft.Colors.TRANSPARENT
        window.title_bar_hidden = window.title_bar_buttons_hidden = window.frameless = True
        window.shadow = False
        window.always_on_top = True
        window.skip_task_bar = True
        window.resizable = window.maximizable = window.minimizable = False
        window.min_width = window.min_height = 1
        window.width, window.height = WIDTH, self._height()
        if state.place is not None:
            window.left, window.top = state.place
        else:
            window.alignment = ft.Alignment.BOTTOM_CENTER
        window.on_event = self._window_event
        self._make_controls()
        page.on_error = failures.client_failed
        page.add(self.root)
        failures.watch(page)  # its notices show in the main window
        self.page = page
        self.show()
        await asyncio.sleep(0.25)  # the first transparent frame, before anything can be seen
        window.visible = True
        page.update()
        window.ignore_mouse_events = state.locked
        page.update()
        self._ready.set()

    async def _watch_client(self, process: subprocess.Popen) -> None:
        while not self._closing:
            await asyncio.sleep(1)
            if process.poll() is not None and not self._closing:
                self.owner.window_gone(self)
                return

    def _window_event(self, event: ft.WindowEvent) -> None:
        if event.type in (ft.WindowEventType.MOVED, ft.WindowEventType.MOVE) and self._ready.is_set():
            window = event.control
            if window.left is not None and window.top is not None:
                self.owner.window_moved(float(window.left), float(window.top))

    # ── what it shows ────────────────────────────────────────────────────────

    def _height(self) -> int:
        size = SIZES[self.owner.state.size]
        second = size * 0.62 * 1.4 if self.owner.two_rows(self.owner.view) else 0
        return int(TOOLBAR + size * 1.35 * 2 + second + 20)

    @staticmethod
    def _outlined(lines: int) -> tuple[ft.Stack, ft.Text, ft.Text]:
        """White on white must still read: the text over its own dark outline."""
        edge = ft.Text(text_align=ft.TextAlign.CENTER, max_lines=lines, overflow=ft.TextOverflow.ELLIPSIS)
        face = ft.Text(text_align=ft.TextAlign.CENTER, max_lines=lines, overflow=ft.TextOverflow.ELLIPSIS)
        return ft.Stack(alignment=ft.Alignment.CENTER, controls=[edge, face]), edge, face

    def _make_controls(self) -> None:
        owner = self.owner

        def button(icon, tip: str, run) -> ft.IconButton:
            return ft.IconButton(icon=icon, icon_size=20, icon_color=ft.Colors.WHITE, tooltip=tip, width=36, height=36,
                                 style=ft.ButtonStyle(padding=0), on_click=lambda _e: owner.run(run))

        self.play = button(AppIcon.PLAY, "", owner.toggle)
        self.toolbar = ft.Row(height=TOOLBAR, spacing=2, alignment=ft.MainAxisAlignment.CENTER, opacity=0, controls=[
            button(AppIcon.SKIP_PREVIOUS, tr("Previous", "上一首", "前のトラック"), owner.previous),
            self.play,
            button(AppIcon.SKIP_NEXT, tr("Next", "下一首", "次のトラック"), owner.following),
            button(AppIcon.REMOVE, tr("Smaller", "缩小", "小さく"), owner.smaller),
            button(AppIcon.ADD, tr("Larger", "放大", "大きく"), owner.larger),
            button(AppIcon.PALETTE, tr("Color", "颜色", "色"), owner.next_color),
            button(AppIcon.LOCK, tr("Lock: clicks go through (unlock from the player)", "锁定：鼠标穿透（在播放器里解锁）",
                                    "ロック：クリックを通す（プレーヤーで解除）"), owner.lock),
            button(AppIcon.CLOSE, tr("Close", "关闭", "閉じる"), owner.turn_off),
        ])
        first, self.edge, self.face = self._outlined(2)
        self.second, self.next_edge, self.next_face = self._outlined(1)
        self.panel = ft.Container(
            expand=True, border_radius=14, padding=ft.Padding.symmetric(horizontal=16, vertical=4), on_hover=self._hover,
            content=ft.Column(spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                              controls=[self.toolbar, first, self.second]))
        self.root = ft.WindowDragArea(content=self.panel, maximizable=False, expand=True)

    def _hover(self, event) -> None:
        inside = event.data is True or event.data == "true"
        self.toolbar.opacity = 1 if inside else 0
        self.panel.bgcolor = ft.Colors.with_opacity(0.45, ft.Colors.BLACK) if inside else None
        self.panel.update()

    def show(self) -> None:
        """Draw the owner's state."""
        page = self.page
        if page is None or self._closing:
            return
        state, view = self.owner.state, self.owner.view
        size, color = SIZES[state.size], COLORS[state.color]

        def draw(edge: ft.Text, face: ft.Text, text: str, points: float, alpha: float) -> None:
            edge.value = face.value = text
            weight = ft.FontWeight.W_700
            edge.style = ft.TextStyle(size=points, height=1.35, weight=weight, foreground=ft.Paint(
                color=ft.Colors.with_opacity(0.75 * alpha, ft.Colors.BLACK), style=ft.PaintingStyle.STROKE,
                stroke_width=max(2.0, points / 9), stroke_join=ft.StrokeJoin.ROUND))
            face.style = ft.TextStyle(size=points, height=1.35, weight=weight, color=ft.Colors.with_opacity(alpha, color))

        draw(self.edge, self.face, view.text, fitting(view.text, size), 1.0)
        second = self.owner.second(view)
        draw(self.next_edge, self.next_face, second, fitting(second, size * 0.62, 1), 0.8)
        self.second.visible = self.owner.two_rows(view)
        self.play.icon = AppIcon.PAUSE if view.playing else AppIcon.PLAY
        self.play.tooltip = tr("Pause", "暂停", "一時停止") if view.playing else tr("Play", "播放", "再生")
        if state.locked:
            self.toolbar.opacity, self.panel.bgcolor = 0, None
        window = page.window
        window.height = self._height()
        if self._ready.is_set():
            window.ignore_mouse_events = state.locked
        page.update()

    def reset_place(self) -> None:
        if self.page is not None:
            self.page.window.alignment = None
            self.page.update()
            self.page.window.alignment = ft.Alignment.BOTTOM_CENTER
            self.page.update()

    # ── ending ───────────────────────────────────────────────────────────────

    def kill(self) -> None:
        """At once, without waiting (the app is quitting)."""
        self._closing = True
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            process.terminate()  # (on POSIX the watcher, which ends the client)

    async def close(self) -> None:
        self._closing = True
        self.kill()
        await self._release()

    async def _release(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            try:
                await server.close()
            except Exception:
                logger.debug("Closing the lyrics server failed", exc_info=True)
        if self._executor is not None:
            self._executor.shutdown(wait=False)
            self._executor = None
        if self._job:
            import ctypes

            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._job))
            self._job = None
        self.page = None
