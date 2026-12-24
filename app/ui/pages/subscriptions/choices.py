"""Shared controls for account and device lists on wide and compact screens."""
from __future__ import annotations

from collections import Counter

import flet as ft

from ....i18n import tr
from ... import routes
from ...icons import AppIcon
from ...stores.app_state import use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from .overview import split_view


def list_tabs(shell, tab, labels: dict[str, str]):
    def choose(e):
        value = next(iter(e.control.selected or ()), tab)
        if value in labels and value != tab:
            shell.navigator.show(routes.route(routes.SUBSCRIPTIONS, value))

    return ft.Row(spacing=0, controls=[
        ft.SegmentedButton(expand=True, show_selected_icon=False, selected=[tab], on_change=choose,
                           style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=Space.XS)),
                           segments=[ft.Segment(value=key, label=label) for key, label in labels.items()]),
    ])


def choice_field(choices, selected: str, select, label: str):
    # A typed filter is not a creator or a playlist ID. Only select actual entries.
    values = dict(choices)
    searchable = len(values) > 8
    totals = Counter(values.values())
    seen = Counter()
    options = []
    for key, name in values.items():
        seen[name] += 1
        text = f"{name} ({seen[name]})" if totals[name] > 1 else name
        options.append(ft.DropdownOption(key=key, text=text))

    def choose(event):
        key = event.control.value
        if key in values:
            select(key)

    if searchable:
        label += " · " + tr("Type to filter", "输入名称筛选", "名前で絞り込み")
    return ft.Container(padding=ft.Padding.only(top=Space.SM), content=ft.Row(controls=[ft.Dropdown(
        expand=True, dense=True, label=label, value=selected,
        enable_filter=searchable, editable=searchable, options=options, on_select=choose,
    )]))


@ft.component
def CreatorList(choices, selected: str, select, remove=None):
    shell = use_shell()
    palette = palette_for(shell.page)
    query, set_query = ft.use_state("")
    many = len(choices) > 9
    term = query.strip().casefold() if many else ""
    rows = []
    for name, label in choices:
        if name and term not in name.casefold():
            continue
        current = name == selected
        rows.append(ft.Container(
            border_radius=Radius.CONTROL, ink=True, bgcolor=palette.primary_container if current else None,
            padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.XS) if remove else Space.MD,
            on_click=lambda _e, value=name: select(value),
            content=ft.Row(height=Size.ROW_DESKTOP if remove else None, controls=[
                ft.Icon(AppIcon.AUTHOR if name else AppIcon.AUTHORS, size=Size.ICON,
                        color=palette.primary if current else palette.on_surface_variant),
                ft.Text(label, style=text_style(TYPE.label), expand=True, max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS, tooltip=label),
                *([remove] if current and remove else []),
            ]),
        ))
    all_option = int(any(not name for name, _ in choices))
    works = bool(shell.state.works)  # there they are circles and voice actors
    if term and len(rows) == all_option:
        rows.append(ft.Text(tr("No match", "没有匹配项", "該当なし")))
    count = len(choices) - all_option
    title = (tr("Following", "我关注的社团与声优", "フォロー中のサークル・声優") if works else
             tr("Following", "我关注的作者", "フォロー中の作者"))
    controls = [ft.Text(f"{title} · {count}", style=text_style(TYPE.subtitle))]
    if many:
        controls.append(ft.TextField(value=query, dense=True, prefix_icon=AppIcon.SEARCH,
                                     hint_text=tr("Find by name", "按名称查找", "名前で検索"),
                                     on_change=lambda e: set_query(e.control.value or "")))
    controls.append(ft.ListView(expand=True, spacing=2, controls=rows))
    return ft.Column(expand=True, spacing=Space.MD, controls=controls)


def creator_layout(view, choices, selection, select, videos, remove=None):
    if view.two_pane:
        return split_view(view, CreatorList(choices, selection, select, remove), videos, default=248)
    if len(choices) > 8 or any(len(label) > 22 for _, label in choices):
        picker = choice_field(choices, selection, select, tr("Creator", "关注的作者", "フォロー中の作者"))
        if remove:
            picker.expand = True
            picker = ft.Row(spacing=Space.XS, controls=[picker, remove])
    else:
        picker = ft.Row(scroll=ft.ScrollMode.AUTO, spacing=Space.SM, controls=[
            ft.Chip(label=name, selected=value == selection, show_checkmark=False,
                    on_delete=remove.on_click if remove and value == selection else None,
                    delete_icon_tooltip=remove.tooltip if remove and value == selection else None,
                    on_select=lambda _e, value=value: select(value)) for value, name in choices
        ])
    return ft.Column(expand=True, spacing=Space.MD, controls=[picker, videos()])
