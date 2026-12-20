"""Shared settings controls, provider labels and configuration signals."""
from __future__ import annotations

import os
from pathlib import Path

import flet as ft

from ....config import app_config
from ....core import hanime1, providers
from ....i18n import tr
from ....presentation.settings.texts import stext
from ... import layout
from .rows import dropdown, row


def is_compact(shell) -> bool:
    return shell.state.layout.width_class == layout.WIDTH_COMPACT


def shared_title(title: str) -> str:
    """A shared card's title: the General pages hold only shared settings, so it needs no mark."""
    return title


def iwara_title(title: str) -> str:
    return f"Iwara · {title}" if providers.multiple_providers() else title


def emit_setting(name: str, *args) -> None:
    from ....signal_bus import signal_bus

    getattr(signal_bus, name).emit(*args)


async def open_folder(path: str) -> None:
    if path and os.path.isdir(path):
        await ft.UrlLauncher().launch_url(Path(path).resolve().as_uri())


def hanime_quality(shell, *, streaming: bool, refresh, labelled: bool = True) -> ft.Control:
    key = "hanime1_preview_quality" if streaming else "hanime1_download_quality"
    label = stext("streaming_quality" if streaming else "preferred_quality")
    choices = [("Source", tr("Highest available", "站点最高画质", "利用可能な最高画質")),
               *((v, f"{v}p") for v in hanime1.QUALITY_CAPS)]
    return row(shell.page, f"Hanime1 · {label}" if labelled else label,
               dropdown(hanime1.preferred_quality(streaming=streaming), choices,
                        lambda v: (setattr(app_config, key, v), refresh()), width=200), compact=is_compact(shell))
