"""The cover of what plays, for Android's media controls: the notification, the lock screen and whatever the phone
draws from the media session (a floating capsule or island at the camera, a watch, a car)."""
from __future__ import annotations

import os

import flet as ft

from ..platform import privacy
from ..stores.app_state import subscribe


def use_artwork(shell, key: str, url: str) -> str:
    """Hook: the cover's file on this device; "" in privacy mode, until it is there, and off Android."""
    if not shell.caps.picture_in_picture:  # (the same for as long as the window lives, as hooks need it)
        return ""
    subscribe(privacy.state)  # switched while something plays: the controls follow at once
    wanted = bool(key) and not privacy.enabled()
    found, set_found = ft.use_state(("", ""))
    latest = ft.use_ref("")
    latest.current = key

    async def load() -> None:
        if not wanted or found[0] == key and found[1]:
            return
        # (the mini player knows no address, but the page it came from has the cover already)
        path = await shell.images.get("video", key, url)
        if latest.current == key:
            set_found((key, os.path.abspath(path) if path else ""))

    ft.use_effect(load, [wanted, key, url])
    return found[1] if wanted and found[0] == key else ""
