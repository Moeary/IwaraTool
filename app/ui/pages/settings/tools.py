"""FFmpeg and keyboard shortcuts."""
from __future__ import annotations

import asyncio

import flet as ft

from ....config import app_config
from ....presentation import shortcuts as keys
from ....presentation.settings import values as sv
from ....presentation.settings.texts import stext
from ...icons import AppIcon
from ...services import pickers
from ...services.notify import notice
from ...shortcuts import HANDLED
from ...stores.app_state import use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Space
from .rows import buttons, card, hint, text_field, use_refresh


@ft.component
def FfmpegCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    report, set_report = ft.use_state(sv.ffmpeg_report(None, "", checking=True))
    palette = palette_for(page)

    async def check() -> None:
        from ....core.tools.ffmpeg import locate

        set_report(sv.ffmpeg_report(None, "", checking=True))
        try:
            info, error = await asyncio.to_thread(locate, str(app_config.ffmpeg_path or "")), ""
        except Exception as exc:  # a broken binary must not take the page down
            info, error = None, str(exc)
        set_report(sv.ffmpeg_report(info, error))

    ft.use_effect(lambda: page.run_task(check), [])

    def set_path(text: str) -> None:
        if sv.set_ffmpeg_path(text):
            page.run_task(check)
            if shell.tools.loaded:
                page.run_task(shell.tools.refresh_ffmpeg)
        refresh()

    async def browse() -> None:
        path = await pickers.pick_file(stext("choose_ffmpeg"))
        if path:
            set_path(path)

    state, status, details = report
    color = {sv.FFMPEG_OK: palette.success.fg, sv.FFMPEG_MISSING: palette.danger.fg}.get(state)
    return card(page, "ffmpeg", [
        ft.Row(controls=[text_field(app_config.ffmpeg_path, set_path, hint_text=stext("detect_automatically"), key=f"ff:{tick}")]),
        buttons(
            ft.OutlinedButton(content=stext("browse"), icon=AppIcon.FOLDER, on_click=lambda _e: page.run_task(browse)),
            ft.OutlinedButton(content=stext("check"), icon=AppIcon.REFRESH, on_click=lambda _e: page.run_task(check)),
        ),
        ft.Text(status, style=text_style(TYPE.label, color=color)),
        hint(page, details) if details else None,
    ], description=stext("upload_compression_and_cover_preview_run"))


@ft.component
def ShortcutsCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()
    recording, set_recording = ft.use_state("")
    palette = palette_for(page)
    titles = keys.scope_titles()

    def stop() -> None:
        shell.key_capture = None
        set_recording("")

    def record(action_id: str) -> None:
        def captured(chord: str, raw: str) -> None:
            folded = raw.casefold()
            if folded == "escape" and chord == "Esc":
                stop()
                return
            if folded in ("backspace", "delete") and chord in ("Backspace", "Del"):
                chord = ""  # unassign
            elif not chord:
                return  # a lone modifier: wait for the real key
            stop()
            conflict = keys.choose_key(action_id, chord)
            if conflict is not None:
                notice(page, "warning", *keys.conflict_text(conflict), duration_ms=5000)
            refresh()

        shell.key_capture = captured
        set_recording(action_id)

    ft.use_effect(lambda: None, [], cleanup=lambda: setattr(shell, "key_capture", None))

    def restore(action_id: str) -> None:
        conflict = keys.restore_key(action_id)
        if conflict is not None:
            notice(page, "warning", *keys.conflict_text(conflict), duration_ms=5000)
        refresh()

    def restore_all(_e) -> None:
        keys.restore_all()
        refresh()

    sections: list[ft.Control] = [
        hint(page, stext("click_a_key_to_record_a")),
        buttons(ft.OutlinedButton(content=stext("reset_all_to_defaults"), icon=AppIcon.SYNC, on_click=restore_all)),
    ]
    for scope in keys.SCOPE_ORDER:
        actions = [a for a in keys.all_actions() if a.scope == scope and a.id in HANDLED]
        if not actions:
            continue
        sections.append(ft.Text(titles.get(scope, scope), style=text_style(TYPE.label, color=palette.primary)))
        for action in actions:
            text = keys.native_text(keys.key_for(action.id)) or stext("unassigned")
            active = recording == action.id
            sections.append(ft.Row(spacing=Space.SM, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                ft.Text(action.label, style=text_style(TYPE.body), expand=True),
                ft.OutlinedButton(content=stext("press_the_new_keys") if active else text, width=180,
                                  icon=AppIcon.KEYBOARD if active else None,
                                  on_click=lambda _e, a=action.id: stop() if recording == a else record(a)),
                ft.IconButton(icon=AppIcon.UNDO, tooltip=stext("restore_the_default"),
                              on_click=lambda _e, a=action.id: restore(a)),
            ]))
    return card(page, stext("keyboard_shortcuts"), sections)
