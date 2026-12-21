"""What this platform can do, in one place.

Features a platform lacks are hidden, not shown and then refused.  The
interface asks ``capabilities(shell.state.layout)`` instead of testing the
platform name itself.  ``IWARATOOL_PLATFORM`` (``main.py --platform``)
makes a desktop run behave as another platform, to check the phone build's
pages and settings without a device.

``host`` says where Python runs relative to the screen:

- ``native``: the desktop or phone app, Python on the device it shows on;
- ``server``: the web server mode (``main.py --web``, the Docker image),
  Python on a NAS or server and the interface in a browser elsewhere — the
  server's folders, aria2 and ffmpeg are "local", the viewer's are not;
- ``browser``: the WebAssembly page (``flet build web``), Python inside the
  browser — no threads, no file system, network only through a relay.

``platform`` stays the viewer's operating system in both web hosts (a phone
browser lays out like the phone app).
"""
from __future__ import annotations

import os
from dataclasses import dataclass

MOBILE_PLATFORMS = frozenset({"android", "ios"})
OVERRIDE_VARIABLE = "IWARATOOL_PLATFORM"
HOST_NATIVE = "native"
HOST_SERVER = "server"
HOST_BROWSER = "browser"
HOST_VARIABLE = "IWARATOOL_HOST"  # set by app/server (server) and the WebAssembly start-up (browser)


def platform_override() -> str:
    return os.environ.get(OVERRIDE_VARIABLE, "").strip().lower()


def current_host() -> str:
    value = os.environ.get(HOST_VARIABLE, "").strip().lower()
    return value if value in (HOST_SERVER, HOST_BROWSER) else HOST_NATIVE


@dataclass(frozen=True)
class Capabilities:
    platform: str
    host: str = HOST_NATIVE

    @property
    def mobile(self) -> bool:
        return self.platform in MOBILE_PLATFORMS

    @property
    def desktop(self) -> bool:
        return not self.mobile

    @property
    def native(self) -> bool:
        return self.host == HOST_NATIVE

    @property
    def rotate(self) -> bool:
        """The app can turn the screen (a phone or tablet app, not a phone's browser)."""
        return self.mobile and self.native

    @property
    def web(self) -> bool:
        """The interface is a browser page (server mode or WebAssembly)."""
        return not self.native

    @property
    def server(self) -> bool:
        """Python runs on a server the browser talks to (``main.py --web``, Docker)."""
        return self.host == HOST_SERVER

    @property
    def wasm(self) -> bool:
        """Python runs inside the browser (no threads, files or direct network)."""
        return self.host == HOST_BROWSER

    @property
    def downloads(self) -> bool:
        """Files can be downloaded and kept: the queue, the library, rules and subscriptions' downloads
        (the WebAssembly page only through a NAS)."""
        return not self.wasm or self.remote

    @property
    def remote(self) -> bool:
        """Downloads and the library are on an IwaraTool server (``core/remote``), not on this device."""
        from ...core.remote import connection

        return connection.active() is not None

    @property
    def open_downloads(self) -> bool:
        """A downloaded file's folder can be opened here (not when the files are on a NAS)."""
        return self.open_folder and not self.remote

    # Repair walks arbitrary folders; the tools run an ffmpeg program: neither exists on phones
    # (nor in the browser).  In server mode both work on the server's folders.
    @property
    def repair(self) -> bool:
        return self.desktop and not self.wasm

    @property
    def tools(self) -> bool:
        return self.desktop and not self.wasm

    @property
    def logs(self) -> bool:
        """Log files are kept (not on the WebAssembly page, which writes none)."""
        return not self.wasm

    @property
    def open_folder(self) -> bool:
        """A file manager can be opened at a folder (on the device the window is on)."""
        return self.desktop and self.native

    @property
    def local_aria2(self) -> bool:
        """aria2 may run where Python runs (phones use a remote one, 8.2; so does the browser)."""
        return self.desktop and not self.wasm

    @property
    def player_command(self) -> bool:
        """A custom external player command can be run."""
        return self.desktop and self.native

    @property
    def external_player(self) -> bool:
        """A downloaded file can be handed to the system's player (long-press offers it)."""
        return self.desktop and self.native

    @property
    def keyboard_shortcuts(self) -> bool:
        return self.desktop

    @property
    def window(self) -> bool:
        """A window to close, minimize and remember (the close prompt, tray notes)."""
        return self.desktop and self.native

    @property
    def picture_in_picture(self) -> bool:
        """The player can shrink to a floating window and keep playing in the background (Android)."""
        return self.platform == "android" and self.native

    @property
    def floating_lyrics(self) -> bool:
        """The line spoken can stay over other apps (a transparent window; an overlay on Android)."""
        return self.native and self.platform != "ios"

    @property
    def keep_awake(self) -> bool:
        """Downloads stop when the app sleeps, so keep the screen on while they run (8.2)."""
        return self.mobile and self.native

    @property
    def server_files(self) -> bool:
        """Folders and files are picked on the server (the browser's own pickers cannot name them)."""
        return self.server

    @property
    def save_to_device(self) -> bool:
        """A downloaded file can be saved again on the viewer's device (through the browser)."""
        return self.server or self.remote


def capabilities(layout_state) -> Capabilities:
    """The capabilities of the platform a ``LayoutState`` was measured on."""
    return Capabilities(str(getattr(layout_state, "platform", "") or "macos").lower(), current_host())
