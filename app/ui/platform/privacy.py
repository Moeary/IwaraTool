"""Privacy mode (Settings → History and privacy): what plays stays off the system's surfaces.

On, as it is until switched off: the media controls in the notification, on the lock screen and in the
system's Now Playing show "IwaraTool" with no work or series line and no cover, and Android keeps no
picture of the app in recent apps (Android 13+: screenshots still work; older Android hides it the only
way it can, which blocks them).
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import flet as ft

from ...config import app_config
from ...logging_setup import get_logger

logger = get_logger(__name__)
NEUTRAL_TITLE = "IwaraTool"


@ft.observable
@dataclass
class PrivacyState:
    switched: int = 0  # how often, for the players to follow a change at once


state = PrivacyState()


def enabled() -> bool:
    return bool(app_config.privacy_mode)


def media_title(title: str) -> str:
    return NEUTRAL_TITLE if enabled() else title


def media_subtitle(subtitle: str) -> str:
    return "" if enabled() else subtitle


async def apply() -> None:
    """Tell the Android window (the packaged app only; elsewhere there is nothing to hide)."""
    if os.environ.get("FLET_PLATFORM", "").lower() != "android":
        return
    from .android_login import AppWindow

    try:
        await AppWindow().set_private(enabled())
    except Exception:
        logger.info("Could not change the window's privacy", exc_info=True)


async def set_enabled(on: bool) -> None:
    app_config.privacy_mode = bool(on)
    state.switched += 1
    await apply()
