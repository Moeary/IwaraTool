"""Customize Home (``/settings/rows/<site>``): which rows show, in what order, and what each searches.

Iwara and Hanime1 use the same row list and draft lifecycle. The editor is keyed by provider, and works
whichever site is on screen.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import flet as ft

from ....core import hanime1
from ....core.home import feed
from ....core.home.feed import MODE_BROWSE, HomeSectionSpec
from ....i18n import tr
from ....presentation.home import hanime as hanime_layout
from ....presentation.home import layout as rows_rules
from ... import layout, routes
from ...components.page_frame import PageFrame
from ...icons import AppIcon, StateIcon
from ...services.dialogs import confirm
from ...stores.app_state import use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from . import hanime_rows
from .common import rows_title
from .rows import dropdown, hint


@dataclass(frozen=True)
class Form:
    index: int  # -1 adds a row
    mode: str = MODE_BROWSE
    content: str = "video"
    title: str = ""
    value: str = ""
    sort: str = ""
    error: str = ""


def _form_for(index: int, spec: HomeSectionSpec | None) -> Form:
    if spec is None:
        return Form(index=-1, sort=rows_rules.pick_sort(MODE_BROWSE, ""))
    return Form(index=index, mode=spec.mode, content=spec.content, title=spec.title, value=spec.value,
                sort=rows_rules.pick_sort(spec.mode, spec.sort))


@ft.component
def RowEditor(form: Form, original: HomeSectionSpec | None, on_change, on_done, on_cancel):
    shell = use_shell()
    page = shell.page
    palette = palette_for(page)
    labels = rows_rules.field_labels()
    texts = rows_rules.list_texts()
    mode = form.mode

    def set_mode(value: str) -> None:
        on_change(replace(form, mode=value, sort=rows_rules.pick_sort(value, form.sort), error=""))

    def save(_e=None) -> None:
        spec = rows_rules.build_spec(original, mode=form.mode, content=form.content, title=form.title,
                                     value=form.value, sort=form.sort)
        if spec is None:
            on_change(replace(form, error=rows_rules.missing_value_text()))
            return
        on_done(form.index, spec)

    caption, placeholder = rows_rules.value_caption(mode)
    controls: list[ft.Control | None] = [
        ft.Text(rows_rules.editor_title(original is not None), style=text_style(TYPE.subtitle)),
        ft.TextField(label=labels["title"], hint_text=labels["title_hint"], value=form.title, dense=True,
                     on_change=lambda e: on_change(replace(form, title=e.control.value or ""))),
        dropdown(mode, [(m, rows_rules.mode_label(m)) for m in rows_rules.MODES], set_mode, width=280),
        dropdown(form.content, rows_rules.content_choices(), lambda v: on_change(replace(form, content=v)), width=280)
        if rows_rules.shows_content(mode) else None,
        ft.TextField(label=caption, hint_text=placeholder, value=form.value, dense=True, autofocus=original is None,
                     error=form.error or None, on_submit=save,
                     on_change=lambda e: on_change(replace(form, value=e.control.value or "", error="")))
        if rows_rules.needs_value(mode) else None,
        dropdown(form.sort, rows_rules.sort_choices(mode), lambda v: on_change(replace(form, sort=v)), width=280)
        if rows_rules.shows_sort(mode) else None,
        hint(page, form.error if form.error and not rows_rules.needs_value(mode) else rows_rules.mode_hint(mode),
             danger=bool(form.error) and not rows_rules.needs_value(mode)),
        ft.Row(spacing=Space.SM, alignment=ft.MainAxisAlignment.END, controls=[
            ft.TextButton(content=texts["cancel"], on_click=lambda _e: on_cancel()),
            ft.FilledButton(content=tr("Done", "完成", "完了"), icon=AppIcon.CHECK, on_click=save),
        ]),
    ]
    return ft.Container(padding=Space.LG, border_radius=Radius.CARD, bgcolor=palette.card,
                        border=ft.Border.all(1, palette.primary),
                        content=ft.Column(spacing=Space.MD, controls=[c for c in controls if c is not None]))


@ft.component
def _Editor(hanime: bool, index: int, specs, on_done, on_cancel):
    # The edit route owns the current field values. Back discards just this form.
    original = specs[index] if index >= 0 else None
    make_form = hanime_rows.form_for if hanime else _form_for
    form, set_form = ft.use_state(lambda: make_form(index, original))
    if hanime:
        return hanime_rows.HanimeRowEditor(form, specs, set_form, on_done, on_cancel)
    return RowEditor(form, original, set_form, on_done, on_cancel)


@ft.component
def HomeRowsPage(provider: str, editing: str = ""):
    shell = use_shell()
    page = shell.page
    palette = palette_for(page)
    texts = rows_rules.list_texts()
    hanime = provider == hanime1.SOURCE
    storage = hanime_layout if hanime else feed
    presentation = hanime_layout if hanime else rows_rules
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT
    specs, set_specs = ft.use_state(storage.load_specs)
    saved = storage.load_specs()
    dirty = [s.to_json() for s in specs] != [s.to_json() for s in saved]

    def toggle(index: int, value: bool) -> None:
        set_specs([replace(s, enabled=value) if i == index else s for i, s in enumerate(specs)])

    def remove(index: int) -> None:
        set_specs([s for i, s in enumerate(specs) if i != index])

    def edit(index: int = -1) -> None:
        # Use the position within this draft, never an imported row ID in a URL.
        part = "add" if index < 0 else f"edit-{index}"
        shell.open(routes.route(routes.SETTINGS, "rows", provider, part))

    def done(index: int, spec: HomeSectionSpec | hanime_layout.RowSpec) -> None:
        if index < 0:
            set_specs([*specs, spec])
        else:
            set_specs([spec if i == index else s for i, s in enumerate(specs)])
        shell.back()

    async def reset() -> None:
        title, question = rows_rules.reset_question()
        if await confirm(page, title, question, confirm_label=texts["reset"]):
            set_specs(storage.default_specs())

    def save(_e) -> None:
        from ....signal_bus import signal_bus

        storage.save_specs(list(specs))
        signal_bus.home_layout_changed.emit()
        shell.back()

    def row(index: int, spec: HomeSectionSpec | hanime_layout.RowSpec) -> ft.Control:
        checkbox = ft.Checkbox(key=f"row-enabled-{spec.id}", value=spec.enabled,
                               on_change=lambda e: toggle(index, bool(e.control.value)))
        info = ft.Column(spacing=0, expand=True, controls=[
            ft.Text(spec.display_title(), style=text_style(TYPE.label), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text(presentation.spec_summary(spec), style=text_style(TYPE.meta, color=palette.on_surface_variant),
                    max_lines=2 if compact else 1, overflow=ft.TextOverflow.ELLIPSIS),
        ])
        actions = [
            ft.IconButton(key=f"row-up-{spec.id}", icon=StateIcon.EXPAND.active, tooltip=texts["up"], disabled=index == 0,
                          on_click=lambda _: set_specs(rows_rules.move(specs, index, -1))),
            ft.IconButton(key=f"row-down-{spec.id}", icon=StateIcon.EXPAND.rest, tooltip=texts["down"],
                          disabled=index == len(specs) - 1, on_click=lambda _: set_specs(rows_rules.move(specs, index, 1))),
            ft.IconButton(key=f"row-edit-{spec.id}", icon=AppIcon.EDIT, tooltip=texts["edit"],
                          on_click=lambda _: edit(index)),
            ft.IconButton(icon=AppIcon.DELETE, tooltip=texts["remove"], on_click=lambda _: remove(index)),
        ]
        if compact:
            content = ft.Column(spacing=0, controls=[
                ft.Row(spacing=Space.XS, controls=[checkbox, info]),
                ft.Row(alignment=ft.MainAxisAlignment.SPACE_EVENLY, controls=actions),
            ])
        else:
            content = ft.Row(spacing=Space.XS, controls=[checkbox, info, *actions])
        return ft.Container(key=spec.id, bgcolor=palette.card, border_radius=Radius.CONTROL, content=content,
                            padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=Space.XS))

    title = rows_title(shell, "Hanime1" if hanime else "Iwara")
    if editing:
        index = next((i for i in range(len(specs)) if editing == f"edit-{i}"), -1)
        if index >= 0 or editing == "add":
            editor = _Editor(hanime, index, specs, done, shell.back, key=editing)
            return PageFrame(title=title, body=ft.ListView(expand=True, controls=[editor]), max_width=layout.MAX_WIDTH_FORM)
    note = rows_rules.empty_note(specs)
    if hanime and not any(s.enabled for s in specs):
        note = tr("Choose at least one row.", "请至少保留一个显示的栏目。", "少なくとも 1 行を選択してください。")
    body = ft.Column(spacing=Space.MD, controls=[
        hint(page, presentation.customize_hint()),
        *[row(i, s) for i, s in enumerate(specs)],
        *([hint(page, note, danger=True)] if note else []),
        ft.Row(wrap=True, spacing=Space.SM, controls=[
            ft.OutlinedButton(key="row-add", content=texts["add"], icon=AppIcon.ADD,
                              disabled=len(specs) >= rows_rules.MAX_SECTIONS,
                              on_click=lambda _e: edit()),
            ft.TextButton(content=texts["reset"], on_click=lambda _e: page.run_task(reset)),
        ]),
        ft.Container(height=Size.TOUCH_TARGET),
    ])
    disabled = not dirty or bool(hanime and note)
    if compact:
        actions = [ft.IconButton(key="rows-save", icon=AppIcon.SAVE, tooltip=texts["save"], disabled=disabled, on_click=save)]
    else:
        actions = [ft.FilledButton(key="rows-save", content=texts["save"], icon=AppIcon.SAVE, disabled=disabled, on_click=save)]
    return PageFrame(title=title, body=ft.ListView(expand=True, controls=[body]), actions=actions,
                     max_width=layout.MAX_WIDTH_FORM)
