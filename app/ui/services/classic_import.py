"""Import the data of v1.2 or earlier (the PySide6 "Classic" build) (``core/classic_import.py``).

``import_classic`` is the Settings action (find or pick the folder, confirm,
stage the restore); ``offer_classic_import`` is the one-time prompt on a
desktop start: when older data can be found without asking (macOS, or a copy
unpacked beside this one), or, on Windows / Linux, when this copy has no
history or subscriptions yet and the old folder has to be picked (#41).
"""
from __future__ import annotations

import asyncio
import sys

import flet as ft

from ...config import app_config
from ...core import backup, classic_import
from ...logging_setup import get_logger
from ...presentation.settings import values as sv
from ...presentation.settings.texts import stext
from . import pickers
from .dialogs import confirm
from .notify import notice

logger = get_logger(__name__)

OFFERED_KEY = "classic_import_offered"


async def import_classic(page: ft.Page, source: str = "") -> bool:
    """Stage the Classic data as a restore; True when staged (a restart applies it)."""
    source = source or await asyncio.to_thread(classic_import.classic_data_dir, own=app_config.app_data_dir)
    if not source:
        chosen = await pickers.pick_directory(stext("choose_classic_folder"), page=page)
        if not chosen:
            return False
        source = await asyncio.to_thread(classic_import.find_data_dir, chosen)
        if not source:
            notice(page, "error", stext("failed"), stext("no_iwaratool_data_in_folder"), duration_ms=6000)
            return False
    if not await confirm(page, stext("import_classic_data"), stext("import_classic_replaces"),
                         informative=f"{source}\n{stext('import_classic_login_again')}",
                         confirm_label=stext("stage_restore")):
        return False
    try:
        staged = await asyncio.to_thread(classic_import.stage_import, source, app_config.app_data_dir)
    except Exception as exc:
        logger.exception("Classic import failed")
        notice(page, "error", stext("failed"), str(exc), duration_ms=6000)
        return False
    notice(page, "success", stext("done"), sv.restore_staged_text(len(staged)), duration_ms=8000)
    return True


async def offer_classic_import(page: ft.Page) -> None:
    """Once per data folder: offer to bring older data over.

    Windows / Linux keep data beside the program, so a new version unpacked
    elsewhere starts empty; there it is offered only while this copy has no
    history or subscriptions, so the import never replaces real use.
    """
    if app_config.get_ui_flag(OFFERED_KEY, False):
        return
    data_dir = app_config.app_data_dir
    if await asyncio.to_thread(backup.has_pending_restore, data_dir):
        return
    portable = sys.platform != "darwin"
    if portable and not await asyncio.to_thread(classic_import.looks_unused, data_dir):
        return
    source = await asyncio.to_thread(classic_import.classic_data_dir, own=data_dir)
    if source:
        app_config.set_ui_value(OFFERED_KEY, True)
        notice(page, "info", stext("classic_data_found"), f"{stext('import_classic_offer')}\n{source}",
               action=stext("import"), on_action=lambda: page.run_task(import_classic, page, source),
               duration_ms=15000)
    elif portable:
        app_config.set_ui_value(OFFERED_KEY, True)
        notice(page, "info", stext("used_an_older_version"), stext("import_older_hint"),
               action=stext("choose_folder"), on_action=lambda: page.run_task(import_classic, page),
               duration_ms=20000)
