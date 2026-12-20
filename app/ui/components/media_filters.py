"""The filter form of a Jellyfin / Emby list: watched state, favorites, and its genres, tags, studios
and years (the values found in that place, each list narrowed by a search box)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import flet as ft

from ...core.mediaserver import browse
from ...i18n import tr
from .. import layout
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space

SHOWN = 120  # chips per list before the search box has to narrow it


def _kept(options: tuple[str, ...], chosen: set[str], fixed: tuple[str, ...]) -> tuple[str, ...]:
    """What was chosen, in the server's order, with the page's own values first even when not listed."""
    return tuple(dict.fromkeys([*fixed, *(value for value in options if value in chosen)]))


def open_media_filters(shell, query: browse.Query, values: browse.FilterValues,
                       on_apply: Callable[[browse.Query], None], *, base: browse.Query | None = None) -> None:
    """``base``: the page's own query, whose filters (a tag page's tag) stay when the form is cleared."""
    page = shell.page
    palette = palette_for(page)
    compact = shell.state.layout.nav_mode == layout.NAV_BAR
    chosen = {"genres": set(query.genres), "tags": set(query.tags), "studios": set(query.studios),
              "years": {str(year) for year in query.years}}
    played = ft.SegmentedButton(
        selected=[query.played or "any"], show_selected_icon=False,
        segments=[ft.Segment(value=value or "any", label=browse.played_label(value)) for value in browse.PLAYED_FILTERS],
    )
    favorite = ft.Switch(value=query.favorite, label=tr("Favorites only", "仅收藏", "お気に入りのみ"))

    def chip_list(name: str, options: tuple[str, ...]) -> ft.Control:
        wrap = ft.Row(wrap=True, spacing=Space.XS, run_spacing=Space.XS)
        count = ft.Text("", style=text_style(TYPE.meta, color=palette.on_surface_variant))

        def toggle(value: str, selected: bool) -> None:
            (chosen[name].add if selected else chosen[name].discard)(value)
            fill(search.value or "")

        def fill(text: str) -> None:
            words = text.casefold().strip()
            # What is chosen always shows, then what matches the search.
            found = [value for value in options if value in chosen[name]]
            found += [value for value in options if value not in chosen[name] and (not words or words in value.casefold())]
            wrap.controls = [
                ft.Chip(label=value, selected=value in chosen[name], show_checkmark=True,
                        on_select=lambda e, value=value: toggle(value, bool(e.control.selected)))
                for value in found[:SHOWN]
            ]
            hidden = len(found) - SHOWN
            count.value = tr(f"{hidden} more; type to narrow", f"另有 {hidden} 项，输入文字筛选",
                             f"ほか {hidden} 件。入力して絞り込み") if hidden > 0 else ""
            if shown:  # (a control not on the page yet raises on .page / .update())
                wrap.update()
                count.update()

        search = ft.TextField(dense=True, hint_text=tr("Find", "查找", "検索"), visible=len(options) > 12,
                              on_change=lambda e: fill(e.control.value or ""))
        shown = False
        fill("")
        shown = True
        return ft.Column(spacing=Space.XS, controls=[search, wrap, count])

    sections: list[ft.Control] = [
        ft.Column(spacing=Space.XS, controls=[
            ft.Text(tr("Watched", "观看状态", "視聴状態"), style=text_style(TYPE.label)),
            ft.Row([played], scroll=ft.ScrollMode.AUTO),
        ]),
        favorite,
    ]
    for name, title, options in (
        ("genres", tr("Genres", "类型", "ジャンル"), values.genres),
        ("tags", tr("Tags", "标签", "タグ"), values.tags),
        ("studios", tr("Studios", "工作室", "スタジオ"), values.studios),
        ("years", tr("Years", "年份", "年"), tuple(str(year) for year in values.years)),
    ):
        if options:
            sections.append(ft.Column(spacing=Space.XS, controls=[
                ft.Text(title, style=text_style(TYPE.label)), chip_list(name, options)]))
    if not any((values.genres, values.tags, values.studios, values.years)):
        sections.append(ft.Text(tr("The server lists no genres, tags, studios or years here.",
                                   "服务器在此处没有列出类型、标签、工作室或年份。",
                                   "サーバーはここにジャンル・タグ・スタジオ・年を挙げていません。"),
                                style=text_style(TYPE.meta, color=palette.on_surface_variant)))

    def apply(_e) -> None:
        page.pop_dialog()
        value = (list(played.selected or ["any"]) or ["any"])[0]
        on_apply(replace(
            query, played="" if value == "any" else value, favorite=bool(favorite.value),
            genres=_kept(values.genres, chosen["genres"], base.genres if base else ()),
            tags=_kept(values.tags, chosen["tags"], base.tags if base else ()),
            studios=_kept(values.studios, chosen["studios"], base.studios if base else ()),
            years=tuple(int(year) for year in _kept(tuple(str(y) for y in values.years), chosen["years"],
                                                    tuple(str(y) for y in base.years) if base else ())),
        ))

    def clear(_e) -> None:
        page.pop_dialog()
        on_apply(query.cleared(base))

    form = ft.Column(spacing=Space.LG, tight=True, scroll=ft.ScrollMode.AUTO, controls=sections)
    buttons = [
        ft.TextButton(content=tr("Clear", "清除", "クリア"), on_click=clear),
        ft.TextButton(content=tr("Cancel", "取消", "キャンセル"), on_click=lambda _e: page.pop_dialog()),
        ft.FilledButton(content=tr("Apply", "应用", "適用"), on_click=apply),
    ]
    title = tr("Filter", "筛选", "絞り込み")
    if compact:
        page.show_dialog(ft.BottomSheet(
            show_drag_handle=True, scrollable=True,
            content=ft.Container(padding=ft.Padding.only(left=Space.LG, right=Space.LG, bottom=Space.LG),
                                 content=ft.Column(tight=True, spacing=Space.MD, controls=[
                                     ft.Text(title, style=text_style(TYPE.section_title_compact)), form,
                                     ft.Row(alignment=ft.MainAxisAlignment.END, controls=buttons)])),
        ))
    else:
        page.show_dialog(ft.AlertDialog(
            title=ft.Text(title),
            content=ft.Container(width=Size.DIALOG_MAX_WIDTH - 2 * Space.XL, height=min(560, shell.state.layout.usable_height - 200),
                                 content=form),
            actions=buttons,
        ))
