"""Hanime1's category browser and advanced search. Edit a draft, submit only on Apply."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date

import flet as ft

from ....core import hanime1
from ....core.hanime1 import client
from ....core.hanime1.catalog import DATES, DURATIONS, MAX_TAGS, Refinements, calendar_parts
from ....i18n import tr
from ....presentation.search.hanime import date_label, duration_label, genre_label, match_tag
from ... import layout
from ...components.field_clear import clear_suffix
from ...icons import AppIcon, StateIcon
from ...stores.app_state import use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space


def picker(shell, title: str, selected: str, choices, on_pick, *, icon=None) -> ft.Control:
    label = next((text for key, text in choices if selected == key), title)
    return ft.PopupMenuButton(
        tooltip=title,
        content=ft.Container(
            padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.SM),
            border_radius=Radius.CONTROL, border=ft.Border.all(1, palette_for(shell.page).outline_variant),
            content=ft.Row(tight=True, spacing=Space.XS, controls=[
                *([ft.Icon(icon, size=Size.ICON_SM)] if icon else []),
                ft.Text(label, style=text_style(TYPE.label)),
                ft.Icon(StateIcon.EXPAND.rest, size=Size.ICON_SM),
            ]),
        ),
        items=[ft.PopupMenuItem(content=text, checked=selected == key, on_click=lambda _e, key=key: on_pick(key))
               for key, text in choices],
    )


def selected_filters(filters: Refinements, on_change) -> list[ft.Control]:
    """Each applied condition can be removed individually, including from the results."""
    chips = []
    if len(filters.tags) > 1:
        mode = tr("Any tag", "任一标签", "いずれか") if filters.broad else tr("All tags", "全部符合", "すべて一致")
        chips.append(ft.Text(mode, style=text_style(TYPE.meta)))
    for tag in filters.tags:
        chips.append(ft.Chip(label=tag, on_delete=lambda _e, tag=tag: on_change(
            replace(filters, tags=tuple(t for t in filters.tags if t != tag)))))
    if filters.date:
        chips.append(ft.Chip(label=date_label(filters.date), on_delete=lambda _e: on_change(replace(filters, date=""))))
    if filters.duration:
        chips.append(ft.Chip(label=duration_label(filters.duration),
                             on_delete=lambda _e: on_change(replace(filters, duration=""))))
    return chips


def _date_pickers(shell, filters: Refinements, set_filters) -> list[ft.Control]:
    year, month = calendar_parts(filters.date)
    dates = [(d, date_label(d)) for d in ("", *DATES)]
    custom = tr("Year / month", "按年月", "年月別")
    dates.append(("custom", custom))

    def select_date(value):
        value = f"{date.today().year} 年" if value == "custom" else value
        set_filters(replace(filters, date=value))

    controls = [picker(shell, tr("Date", "日期", "期間"), "custom" if year else filters.date, dates,
                       select_date, icon=AppIcon.DATE)]
    if year:
        def calendar(y, m):
            set_filters(replace(filters, date=f"{y} 年" + (f" {m} 月" if m else "")))

        controls.extend([
            picker(shell, tr("Year", "年份", "年"), year,
                   [(str(y), str(y)) for y in range(date.today().year, 1989, -1)], lambda y: calendar(y, month)),
            picker(shell, tr("Month", "月份", "月"), month,
                   [("", tr("All months", "全年", "全月"))] +
                   [(str(m), tr(f"Month {m}", f"{m} 月", f"{m} 月")) for m in range(1, 13)],
                   lambda m: calendar(year, m)),
        ])
    return controls


def _tag_browser(shell, filters: Refinements, on_change, reset_version: int):
    """Dialog controls must be concrete, so keep the tag hooks on the dialog itself."""
    groups, set_groups = ft.use_state(tuple)
    error, set_error = ft.use_state("")
    query, set_query = ft.use_state("")
    active, set_active = ft.use_state("")
    attempt, retry = ft.use_state(0)
    palette = palette_for(shell.page)

    def reset():
        set_query("")
        set_active("")

    ft.use_effect(reset, [reset_version])

    async def load():
        if not shell.state.hanime or not shell.search.hanime_available():
            return
        set_error("")
        try:
            found = await asyncio.to_thread(client.tag_groups)
        except hanime1.HanimeError as exc:
            set_error(str(exc))
            return
        if shell.state.hanime and shell.search.hanime_available():
            set_groups(found)

    ft.use_effect(load, [attempt])

    def toggle(tag):
        if tag in filters.tags:
            tags = tuple(t for t in filters.tags if t != tag)
        else:
            tags = (*filters.tags, tag)
        on_change(replace(filters, tags=tags))

    heading = tr("Tags", "标签", "タグ")
    total = sum(len(tags) for _, tags in groups)
    controls = [
        ft.Row(wrap=True, spacing=Space.MD, run_spacing=Space.XS, controls=[
            ft.Text(f"{heading} · {total}" if total else heading, style=text_style(TYPE.subtitle)),
            ft.Switch(label=tr("Match any tag", "任意一个标签即可", "いずれかのタグに一致"),
                      value=filters.broad, disabled=not filters.tags,
                      on_change=lambda e: on_change(replace(filters, broad=e.control.value))),
        ]),
        ft.TextField(value=query, width=580, hint_text=tr("Find a tag in all groups", "在所有分组中查找标签", "全グループからタグを検索"),
                     dense=True, prefix_icon=AppIcon.SEARCH, on_change=lambda e: set_query(e.control.value or ""),
                     suffix=clear_suffix(lambda _e: set_query("")) if query else None),
    ]
    if error:
        controls.extend([
            ft.Text(error, style=text_style(TYPE.body, color=palette.danger.fg)),
            ft.OutlinedButton(content=tr("Retry", "重试", "再試行"), icon=AppIcon.REFRESH,
                              on_click=lambda _e: retry(attempt + 1)),
        ])
    elif not groups:
        controls.append(ft.ProgressBar())
    else:
        term = query.strip()
        if not term and len(groups) > 1:
            names = [("", tr("All groups", "全部分组", "全グループ")), *((name, name) for name, _ in groups)]
            controls.append(ft.Row(wrap=True, spacing=Space.XS, run_spacing=Space.XS, controls=[
                ft.Chip(label=text, selected=key == active, show_checkmark=False, on_select=lambda _e, k=key: set_active(k))
                for key, text in names
            ]))
        at_limit = len(filters.tags) >= MAX_TAGS
        if at_limit:
            controls.append(ft.Text(tr(f"Up to {MAX_TAGS} tags", f"最多选择 {MAX_TAGS} 个标签",
                                       f"最大 {MAX_TAGS} 個のタグを選択できます")))
        shown = 0
        for name, tags in groups:
            if not term and active and name != active:
                continue
            values = [tag for tag in tags if not term or match_tag(tag, term)]
            if values:
                shown += len(values)
                controls.append(ft.Text(name, style=text_style(TYPE.label, color=palette.primary)))
                controls.append(ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.XS, controls=[
                    ft.Chip(label=tag, selected=tag in filters.tags, show_checkmark=False,
                            disabled=at_limit and tag not in filters.tags, on_select=lambda _e, t=tag: toggle(t))
                    for tag in values
                ]))
        if not shown:
            controls.append(ft.Text(tr("No matching tags", "没有匹配的标签", "該当するタグがありません")))
    return ft.Column(spacing=Space.SM, controls=controls)


def genre_chips(genre: str, choose) -> list[ft.Control]:
    return [
        ft.Chip(key=f"genre-{key}", label=genre_label(key), selected=genre == key, show_checkmark=False,
                on_select=lambda _e, key=key: choose(key))
        for key in ("", *hanime1.GENRES)
    ]


def category_title() -> str:
    return tr("Categories & tags", "分类与标签", "カテゴリーとタグ")


@ft.component
def CategoryDialog(on_close, on_apply):
    """Unmount on dismissal. No search or navigation mutation until Apply."""
    shell = use_shell()
    initial = shell.search.state
    genre, set_genre = ft.use_state(initial.genre)
    filters, set_filters = ft.use_state(initial.hanime)
    revision, set_revision = ft.use_state(0)
    closed = ft.use_ref(False)
    view = shell.state.layout
    compact = view.width_class == layout.WIDTH_COMPACT

    def reset(_e):
        set_genre("")
        set_filters(Refinements())
        set_revision(revision + 1)

    def close(_e=None):
        if not closed.current:
            closed.current = True
            on_close()

    def apply(_e):
        if closed.current:
            return
        close()
        if shell.state.hanime and shell.search.hanime_available():
            on_apply(genre=genre, filters=filters)

    picks = ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=[
        *_date_pickers(shell, filters, set_filters),
        picker(shell, tr("Length", "时长", "長さ"), filters.duration,
               [(value, duration_label(value)) for value in ("", *DURATIONS)],
               lambda v: set_filters(replace(filters, duration=v))),
    ])
    content = ft.ListView(expand=True, spacing=Space.MD, padding=ft.Padding.only(bottom=Space.SM), controls=[
        ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.XS, controls=genre_chips(genre, set_genre)),
        picks,
        ft.Divider(height=1),
        _tag_browser(shell, filters, set_filters, revision),
    ])
    summary = selected_filters(filters, set_filters)
    body = ft.Column(spacing=Space.SM, controls=[
        content,
        *([ft.Row(scroll=ft.ScrollMode.AUTO, spacing=Space.SM, controls=summary)] if summary else []),
    ])
    close_label = tr("Cancel", "取消", "キャンセル")
    padding = Space.MD if compact else Space.XL
    ft.use_dialog(ft.AlertDialog(
        title=ft.Row(controls=[
            ft.Text(category_title(), expand=True, style=text_style(TYPE.section_title_compact)),
            ft.IconButton(tooltip=close_label, icon=AppIcon.CLOSE, on_click=close),
        ]),
        on_dismiss=close, inset_padding=Space.MD,
        title_padding=ft.Padding.only(left=padding, right=Space.SM, top=Space.SM),
        content_padding=ft.Padding.symmetric(horizontal=padding, vertical=Space.SM),
        content=ft.Container(width=min(580, view.width - 2 * (padding + Space.MD)),
                             height=max(130, min(388, view.height - 164)), content=body),
        actions_padding=ft.Padding.only(left=Space.SM, right=padding, bottom=Space.MD),
        actions=[
            ft.TextButton(content=tr("Reset", "重置", "リセット"), on_click=reset),
            ft.FilledButton(content=tr("Apply", "应用", "適用"), icon=AppIcon.CHECK, on_click=apply),
        ],
    ))
    return ft.Container(width=0, height=0)
