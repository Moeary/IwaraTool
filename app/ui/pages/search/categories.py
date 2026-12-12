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
from ....presentation.search.options import sort_choices
from ... import layout, routes
from ...components.field_clear import clear_suffix
from ...components.page_frame import PageFrame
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


@ft.component
def TagBrowser(filters: Refinements, on_change):
    shell = use_shell()
    groups, set_groups = ft.use_state(tuple)
    error, set_error = ft.use_state("")
    query, set_query = ft.use_state("")
    active, set_active = ft.use_state("")
    attempt, retry = ft.use_state(0)
    palette = palette_for(shell.page)

    async def load():
        if not shell.state.hanime or not shell.search.hanime_available():
            return
        set_error("")
        try:
            found = await asyncio.to_thread(client.tag_groups)
        except hanime1.HanimeError as exc:
            set_error(str(exc))
            return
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
        ft.TextField(value=query, hint_text=tr("Find a tag in all groups", "在所有分组中查找标签", "全グループからタグを検索"),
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
        if not term:
            names = [("", tr("All groups", "全部分组", "全グループ")), *((name, name) for name, _ in groups)]
            controls.append(ft.Row(scroll=ft.ScrollMode.AUTO, spacing=Space.XS, controls=[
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


@ft.component
def CategoryPage(destination: str, path: str):
    return CategoryDraft(key=path, origin=next(iter(routes.parse(path).parts), ""))


@ft.component
def CategoryDraft(origin: str):
    shell = use_shell()
    if not shell.state.hanime:
        return ft.Container()
    initial = shell.hanime_home.state if origin == "home" else shell.search.state
    genre, set_genre = ft.use_state(initial.genre)
    sort, set_sort = ft.use_state(initial.sort)
    keyword, set_keyword = ft.use_state(initial.keyword if not hanime1.is_site_url(initial.keyword) else "")
    filters, set_filters = ft.use_state(initial.hanime)
    revision, set_revision = ft.use_state(0)
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT

    def reset(_e):
        set_keyword("")
        set_genre("")
        set_sort("date")
        set_filters(Refinements())
        set_revision(revision + 1)

    def apply(_e):
        shell.search.browse_hanime(keyword=keyword, genre=genre, sort=sort, filters=filters)
        shell.search.set_options_open(True)
        # A later Back or a tap on Categories must start from the applied search, not the old chart.
        if origin:
            shell.navigator.show(routes.route(routes.CATEGORIES))
        if origin == "search" and shell.state.can_back:
            shell.back()
        else:
            shell.open(routes.route(routes.SEARCH))

    title = tr("Categories & tags", "分类与标签", "カテゴリーとタグ")
    types = ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.XS, controls=[
        ft.Chip(label=genre_label(key), selected=genre == key, show_checkmark=False,
                on_select=lambda _e, key=key: set_genre(key))
        for key in ("", *hanime1.GENRES)
    ])
    picks = ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=[
        picker(shell, tr("Sort", "排序", "並べ替え"), sort,
               [(k, label) for label, k in sort_choices(hanime1.SOURCE, "videos", "")], set_sort, icon=AppIcon.SORT),
        *_date_pickers(shell, filters, set_filters),
        picker(shell, tr("Length", "时长", "長さ"), filters.duration,
               [(value, duration_label(value)) for value in ("", *DURATIONS)],
               lambda v: set_filters(replace(filters, duration=v))),
    ])
    content = ft.ListView(expand=True, spacing=Space.MD, padding=ft.Padding.only(bottom=Space.LG), controls=[
        ft.TextField(value=keyword, prefix_icon=AppIcon.SEARCH, dense=True,
                     hint_text=tr("Keyword or creator (optional)", "关键词或作者（可留空）", "キーワード・作者（任意）"),
                     on_change=lambda e: set_keyword(e.control.value or ""), on_submit=apply,
                     suffix=clear_suffix(lambda _e: set_keyword("")) if keyword else None),
        types, picks,
        ft.Divider(height=1),
        TagBrowser(filters, set_filters, key=f"tags:{revision}"),
    ])
    summary = selected_filters(filters, set_filters)
    body = ft.Column(expand=True, spacing=Space.SM, controls=[
        content,
        *([ft.Row(scroll=ft.ScrollMode.AUTO, spacing=Space.SM, controls=summary)] if summary else []),
        ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
            ft.TextButton(content=tr("Reset", "重置", "リセット"), on_click=reset),
            ft.FilledButton(content=tr("Show results", "查看结果", "結果を表示"), icon=AppIcon.SEARCH, on_click=apply),
        ]),
    ])
    return PageFrame(title=title if compact else f"Hanime1 · {title}", body=body)
