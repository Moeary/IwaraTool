"""Edit one Hanime1 shelf in the shared Home layout editor."""
from __future__ import annotations

from dataclasses import dataclass, replace

import flet as ft

from ....i18n import tr
from ....presentation.home import hanime as rows
from ....presentation.home import layout as labels
from ...icons import AppIcon
from ...stores.app_state import use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Space
from ..search.categories import genre_chips


@dataclass(frozen=True)
class Form:
    index: int
    row: rows.RowSpec


def form_for(index: int, spec: rows.RowSpec | None) -> Form:
    return Form(index, spec or rows.RowSpec(rows.new_id(), rows.CUSTOM))


def _choices(options, selected: str, pick) -> ft.Row:
    return ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.XS, controls=[
        ft.Chip(label=label, selected=value == selected, show_checkmark=False,
                on_select=lambda _e, v=value: pick(v)) for value, label in options
    ])


@ft.component
def HanimeRowEditor(form: Form, specs, on_change, on_done, on_cancel):
    shell = use_shell()
    palette = palette_for(shell.page)
    text = labels.list_texts()
    fields = labels.field_labels()
    spec = form.row

    def edit(**changes):
        on_change(replace(form, row=replace(spec, **changes)))

    def save(_e):
        on_done(form.index, replace(
            spec, title=spec.title.strip(),
            keyword=spec.keyword.strip() if spec.mode == rows.CUSTOM else "",
            sort=spec.sort if spec.mode == rows.CUSTOM else "date",
            genre=spec.genre if spec.mode != rows.UPDATES else "",
        ))

    has_updates = any(row.mode == rows.UPDATES and i != form.index for i, row in enumerate(specs))
    modes = [(mode, rows.mode_label(mode)) for mode in rows.MODES if mode != rows.UPDATES or not has_updates]
    controls = [
        ft.Text(labels.editor_title(form.index >= 0), style=text_style(TYPE.subtitle)),
        _choices(modes, spec.mode, lambda value: edit(mode=value)),
        ft.TextField(key="row-title", value=spec.title, dense=True, max_length=60,
                     label=fields["title"], hint_text=fields["title_hint"],
                     on_change=lambda e: edit(title=e.control.value or "")),
    ]
    if spec.mode == rows.CUSTOM:
        controls.extend([
            ft.TextField(key="row-keyword", value=spec.keyword, dense=True, max_length=120,
                         label=tr("Keyword or creator (optional)", "关键词或作者（可留空）", "キーワード・作者（任意）"),
                         on_change=lambda e: edit(keyword=e.control.value or ""), on_submit=save),
            ft.Text(tr("Sort", "排序", "並べ替え"), style=text_style(TYPE.label)),
            _choices(rows.orders().items(), spec.sort, lambda value: edit(sort=value)),
        ])
    if spec.mode != rows.UPDATES:
        controls.extend([
            ft.Text(tr("Category", "分类", "カテゴリー"), style=text_style(TYPE.label)),
            ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.XS,
                   controls=genre_chips(spec.genre, lambda value: edit(genre=value))),
        ])
    controls.append(ft.Row(alignment=ft.MainAxisAlignment.END, spacing=Space.SM, controls=[
        ft.TextButton(content=text["cancel"], on_click=lambda _e: on_cancel()),
        ft.FilledButton(key="row-done", content=tr("Done", "完成", "完了"), icon=AppIcon.CHECK, on_click=save),
    ]))
    return ft.Container(padding=Space.LG, border_radius=Radius.CARD, bgcolor=palette.card,
                        border=ft.Border.all(1, palette.primary), content=ft.Column(spacing=Space.MD, controls=controls))
