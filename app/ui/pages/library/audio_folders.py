"""``/library/folders``: add the audio works lying in folders on this device to the library.

Choose a folder; the works in it are listed against what the library has, those with something to do first and
ticked.  Adding runs in the background, a work at a time, and can be stopped (``stores/audio_folders.py``).
"""
from __future__ import annotations

import flet as ft

from ....config import app_config
from ....core import asmr
from ....core.asmr import folder_import
from ....presentation.history import audio_folders as text
from ....i18n import tr
from ... import layout, routes
from ...components.page_frame import PageFrame
from ...icons import AppIcon
from ...platform.storage import folder_access
from ...services import pickers
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space

FOLDERS_PART = "folders"  # /library/folders (history ids are never this short)
MARK_W = 40  # the check box, or what stands in its place


def offered(shell) -> bool:
    """Files here and a library here: not in the browser alone, nor while downloads go to a NAS."""
    return shell.caps.downloads and not shell.caps.remote


def _row(shell, store, candidate, chosen: bool, result, busy: bool, palette) -> ft.Control:
    folder = candidate.work.folder
    choosable = store.choosable(candidate)
    failed = isinstance(result, str)
    said = result if failed else text.state_text(candidate) if result is None else text.outcome_text(result)
    color = palette.danger.fg if failed else palette.primary if result is not None or choosable else palette.on_surface_variant
    opens = not choosable and candidate.state != folder_import.NEW  # it is in the library, with nothing to do

    def tap(_e) -> None:
        if choosable and not busy:
            store.toggle(folder)
        elif opens:
            shell.open(routes.route(routes.LIBRARY, asmr.work_key(candidate.work.work_id)))

    mark = ft.Checkbox(value=chosen, disabled=busy, on_change=lambda _e: store.toggle(folder)) if choosable else \
        ft.Icon(AppIcon.CHECK, size=Size.ICON, color=palette.on_surface_variant)
    return ft.Container(
        padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=Space.XS), border_radius=Radius.CONTROL,
        bgcolor=palette.primary_container if chosen else None, on_click=tap, tooltip=folder,
        content=ft.Row(spacing=Space.SM, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Container(width=MARK_W, alignment=ft.Alignment.CENTER, content=mark),
            ft.Column(spacing=2, expand=True, controls=[
                ft.Text(candidate.title, style=text_style(TYPE.card_title), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
                ft.Text(text.meta_text(candidate), style=text_style(TYPE.meta, color=palette.on_surface_variant),
                        max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                ft.Text(said, style=text_style(TYPE.meta, color=color), max_lines=3, overflow=ft.TextOverflow.ELLIPSIS),
            ]),
            *([ft.Icon(AppIcon.CHEVRON_RIGHT, size=Size.ICON, color=palette.on_surface_variant)] if opens else []),
        ]))


@ft.component
def _WorkRow(shell, store, candidate, chosen, result, busy, asks_site, palette, language):
    return _row(shell, store, candidate, chosen, result, busy, palette)


WorkRow = ft.memo(_WorkRow)  # one ticked or finished does not build the others again


@ft.component
def Progress(store):
    shell = use_shell()
    progress = store.progress
    subscribe(progress)
    adding = bool(progress.total)
    said = text.stopping_text() if progress.stopping else \
        text.adding_text(progress.done, progress.total, progress.title) if adding else \
        text.scanning_text(progress.folders, progress.works)
    return ft.Column(spacing=Space.XS, tight=True, controls=[
        ft.ProgressBar(value=progress.done / progress.total if adding else None),
        ft.Row(controls=[
            ft.Text(said, style=text_style(TYPE.meta, color=palette_for(shell.page).on_surface_variant), expand=True,
                    max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
            ft.TextButton(content=tr("Stop", "停止", "停止"), icon=AppIcon.STOP, disabled=progress.stopping,
                          on_click=lambda _e: store.stop()),
        ]),
    ])


def _head(shell, store, choose) -> list[ft.Control]:
    """What this does, the folder, and whether the site is asked."""
    state = store.state
    muted = palette_for(shell.page).on_surface_variant
    enabled = asmr.enabled()
    picked = [ft.Text(text.folder_text(state.folder), style=text_style(TYPE.meta, color=muted), expand=True, max_lines=3,
                      overflow=ft.TextOverflow.ELLIPSIS, tooltip=state.folder)] if state.folder else []
    button = ft.OutlinedButton if state.folder else ft.FilledButton
    return [
        ft.Text(text.about_text(), style=text_style(TYPE.body, color=muted)),
        ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            button(content=text.choose_text(bool(state.folder)), icon=AppIcon.FOLDER_OPEN, disabled=bool(state.busy),
                   on_click=lambda _e: shell.page.run_task(choose)), *picked]),
        ft.Row(spacing=Space.LG, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Column(spacing=Space.XXS, expand=True, controls=[
                ft.Text(text.site_label(asmr.site_name()), style=text_style(TYPE.body)),
                ft.Text(text.site_help(enabled), style=text_style(TYPE.meta, color=muted))]),
            ft.Switch(value=store.asks_site, disabled=not enabled or bool(state.busy),
                      on_change=lambda e: store.set_ask_site(bool(e.control.value))),
        ]),
    ]


def _summary(shell, store) -> list[ft.Control]:
    """How many were found, and ticking all of them or none."""
    state = store.state
    palette = palette_for(shell.page)
    choosable = sum(map(store.choosable, state.works))
    rows: list[ft.Control] = []
    if state.works:
        every = len(state.chosen) >= choosable
        rows.append(ft.Row(controls=[
            ft.Text(text.found_text(len(state.works), choosable), style=text_style(TYPE.label), expand=True),
            *([ft.TextButton(content=tr("Select none", "全不选", "選択を解除") if every else tr("Select all", "全选", "すべて選択"),
                             disabled=bool(state.busy),
                             on_click=lambda _e: store.choose_none() if every else store.choose_all())] if choosable else [])]))
        if state.unreadable:
            rows.append(ft.Text(text.unreadable_text(state.unreadable), style=text_style(TYPE.meta, color=palette.warning.fg)))
    elif state.looked and not state.busy:
        rows.append(ft.Container(padding=ft.Padding.symmetric(vertical=Space.XL), alignment=ft.Alignment.CENTER, content=ft.Column(
            tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=Space.MD, controls=[
                ft.Icon(AppIcon.EMPTY, size=Size.ICON_LG * 2, color=palette.on_surface_variant),
                ft.Text(text.nothing_text(state.unreadable), style=text_style(TYPE.body), text_align=ft.TextAlign.CENTER)])))
    if state.report:
        rows.append(ft.Container(padding=Space.MD, border_radius=Radius.CONTROL, bgcolor=palette.warning.bg, content=ft.Column(
            tight=True, spacing=Space.XXS, controls=[
                ft.Text(text.gave_up_title(), style=text_style(TYPE.label, color=palette.warning.fg)),
                ft.Text(f"{state.report}\n{text.gave_up_help()}", style=text_style(TYPE.meta), selectable=True)])))
    return rows


@ft.component
def AudioFoldersPage():
    shell = use_shell()
    store = shell.library.audio_folders
    state = store.state
    subscribe(state)
    page = shell.page
    palette = palette_for(page)
    asks_site = store.asks_site
    ft.use_effect(store.refresh, [])

    async def choose() -> None:
        if not await folder_access(page):
            return
        folder = await pickers.pick_directory(text.title_text(), state.folder or str(app_config.download_dir or ""), page=page)
        if folder:
            await store.look(folder)

    async def add() -> None:
        outcomes, failed = await store.add()
        if outcomes or failed:
            notice(page, "warning" if failed else "success", *text.added_notice(outcomes, failed))

    works = ft.ListView(expand=True, spacing=Space.XS, build_controls_on_demand=True, padding=ft.Padding.only(bottom=Space.LG), controls=[
        ft.Container(padding=ft.Padding.only(bottom=Space.SM), content=ft.Column(spacing=Space.MD, controls=[
            *_head(shell, store, choose), *_summary(shell, store)])),
        *[WorkRow(shell, store, found, found.work.folder in state.chosen, state.results.get(found.work.folder),
                  bool(state.busy), asks_site, palette, shell.state.language, key=found.work.folder) for found in state.works],
    ])
    chosen = len(state.chosen)
    foot: list[ft.Control] = []
    if state.busy:
        foot.append(Progress(store))
    elif any(map(store.choosable, state.works)):
        foot.append(ft.Row(alignment=ft.MainAxisAlignment.END, controls=[
            ft.FilledButton(content=text.add_text(chosen), icon=AppIcon.ADD, disabled=not chosen,
                            on_click=lambda _e: page.run_task(add))]))
    if foot and shell.audio.now.work_key:
        foot.append(ft.Container(height=72))  # the audio bar lies over the page
    return PageFrame(title=text.title_text(), max_width=layout.MAX_WIDTH_FORM,
                     body=ft.Column(expand=True, spacing=Space.SM, controls=[works, *foot]))
