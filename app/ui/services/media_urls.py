"""What a picture or video source must be for the client that shows it.

The desktop and phone clients open a path on their own device.  A browser in
server mode cannot: a server path becomes a signed ``/media/f/...`` address
and a stream ``/media/s/...`` (``core/playback/web_media.py``), both made
absolute against the address the browser opened the app at.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from ...core.playback import web_media


def _is_url(target: str) -> bool:
    return target.startswith(("http://", "https://", "data:", "blob:"))


_SCHEMES = {"ws": "http", "wss": "https", "http": "http", "https": "https"}


def origin(page) -> str:
    """``scheme://host[:port]`` the browser reached the app at, '' when unknown.

    Flet reports the WebSocket's address (``ws://host:port``) as ``page.url``.
    """
    parts = urlsplit(str(getattr(page, "url", "") or ""))
    scheme = _SCHEMES.get(parts.scheme.lower(), "")
    return f"{scheme}://{parts.netloc}" if scheme and parts.netloc else ""


def absolute(page, path: str) -> str:
    return origin(page) + path if path.startswith("/") else path


def browser_src(page, target: str, *, download: bool = False) -> str:
    """``target`` (a path or URL) as the page's client can load it."""
    from ...core.remote import connection

    nas = connection.media_url(target) if target and not _is_url(target) else ""
    if nas:
        return nas  # a file the NAS's library listed (core/remote)
    if not target or not getattr(page, "web", False) or not web_media.enabled():
        return target
    if _is_url(target):
        return target
    if target.startswith(web_media.prefix() + "/"):
        return absolute(page, target)  # a stream the proxy published
    return absolute(page, web_media.file_url(target, download=download))


async def save_to_device(page, path: str) -> None:
    """Server mode: the browser downloads the server's file (``Content-Disposition: attachment``).

    Downloads on a NAS (``core/remote``): the system browser downloads the NAS's file to this device.
    """
    import asyncio

    import flet as ft

    from ...core.remote import connection

    remote = connection.active()
    if remote is not None:
        from ...core.remote.client import RemoteError

        try:
            url = await asyncio.to_thread(remote.media_link, path, download=True)
        except RemoteError:
            url = ""
        if url:
            await ft.UrlLauncher().launch_url(url, web_only_window_name="_blank")
        return

    # The same tab: an attachment starts a download and the app stays where it is.
    await ft.UrlLauncher().launch_url(browser_src(page, path, download=True), web_only_window_name="_self")
