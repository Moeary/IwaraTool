"""The history page's "Statistics": how long was played, per day, item and author (``core/play_stats.py``)."""
from __future__ import annotations

import asyncio
import datetime as dt

import flet as ft

from ....core import providers
from ....core.play_stats import Ranked, Stats, grouped, stats
from ....i18n import tr
from ....presentation import play_history as words
from ... import routes
from ...components.cover import Cover
from ...icons import AppIcon
from ...stores.app_state import use_shell
from ...stores.play_history import site_label
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Space

SPANS = (7, 30, 0)  # days; 0: everything
CHART_HEIGHT = 140
BAR_GAP = 2


def span_label(days: int) -> str:
    return {7: tr("7 days", "近 7 天", "7 日間"), 30: tr("30 days", "近 30 天", "30 日間")}.get(days, tr("All", "全部", "すべて"))


def _day(text: str, *, year: bool = False) -> str:
    date = dt.date.fromisoformat(text)
    return date.isoformat() if year else f"{date.month}/{date.day}"


def _card(shell, content: ft.Control, **size) -> ft.Control:
    return ft.Container(padding=Space.MD, border_radius=Radius.CARD, bgcolor=palette_for(shell.page).card,
                        content=content, **size)


def _figure(shell, value: str, label: str, width: float) -> ft.Control:
    palette = palette_for(shell.page)
    return _card(shell, ft.Column(spacing=0, tight=True, controls=[
        ft.Text(value, style=text_style(TYPE.section_title_compact), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
        ft.Text(label, style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS),
    ]), width=width)


def _chart(shell, found: Stats, width: float) -> ft.Control:
    """Time per day (weeks or months over a long span); a bar's own numbers are in its tooltip."""
    palette = palette_for(shell.page)
    room = width - 2 * Space.MD
    bars = grouped(found.days, 31 if room >= 420 else 16)
    top = max((ms for _a, _b, ms in bars), default=0) or 1
    step = room / max(1, len(bars))
    bar = min(28.0, max(3.0, step - BAR_GAP))
    several_years = found.days and found.days[0][0][:4] != found.days[-1][0][:4]
    shown = {0, len(bars) - 1, *range(0, len(bars) - 1, max(1, -(-len(bars) * (76 if several_years else 40) // int(room))))}
    if len(bars) > 2:  # the last label needs its own room
        shown -= {n for n in shown if 0 < len(bars) - 1 - n < (76 if several_years else 40) / step}
    columns = []
    for first, last, ms in bars:
        when = _day(first, year=several_years) + ("" if last == first else f" – {_day(last, year=several_years)}")
        columns.append(ft.Container(
            width=step, height=CHART_HEIGHT, alignment=ft.Alignment.BOTTOM_CENTER,
            tooltip=f"{when}\n{words.amount_text(ms) if ms else tr('Nothing played', '没有播放', '再生なし')}",
            content=ft.Container(
                width=bar, height=max(2.0, CHART_HEIGHT * ms / top) if ms else 1,
                border_radius=ft.BorderRadius.only(top_left=min(4, bar / 2), top_right=min(4, bar / 2)),
                bgcolor=palette.primary if ms else palette.outline_variant)))
    kind = (tr("Per day", "每天", "1 日ごと") if all(a == b for a, b, _ms in bars) else
            tr("Per week", "每周", "1 週ごと") if len(found.days) <= (31 if room >= 420 else 16) * 7 else
            tr("Per month", "每月", "1 か月ごと"))
    label = text_style(TYPE.meta, color=palette.on_surface_variant)
    return _card(shell, ft.Column(spacing=Space.SM, controls=[
        ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
            ft.Text(kind, style=text_style(TYPE.label)),
            ft.Text(tr(f"Most: {words.amount_text(top)}", f"最多 {words.amount_text(top)}", f"最長 {words.amount_text(top)}"),
                    style=label)]),
        ft.Row(spacing=0, controls=columns),
        ft.Stack(height=18, width=room, controls=[
            ft.Text(_day(bars[n][0], year=several_years), style=label, no_wrap=True,
                    **({"right": 0} if n == len(bars) - 1 and n else {"left": n * step}))
            for n in sorted(shown)]),
    ]), width=width)


def _ranking(shell, title: str, rows: tuple[Ranked, ...], width: float, on_open, *, covers: bool) -> ft.Control:
    palette = palette_for(shell.page)
    top = max((row.listened_ms for row in rows), default=0) or 1
    lines: list[ft.Control] = []
    for number, row in enumerate(rows, 1):
        meta = "  ·  ".join(part for part in (
            row.author if covers else "", site_label(row.site),
            tr(f"{row.plays} plays", f"{row.plays} 次", f"{row.plays} 回")) if part)
        lines.append(ft.Container(
            border_radius=Radius.CONTROL, padding=ft.Padding.symmetric(horizontal=Space.XS, vertical=Space.XS),
            on_click=lambda _e, row=row: on_open(row),
            content=ft.Row(spacing=Space.SM, controls=[
                ft.Text(str(number), width=22, text_align=ft.TextAlign.RIGHT,
                        style=text_style(TYPE.label, color=palette.on_surface_variant)),
                *([Cover("video", row.key, row.cover, 44, aspect=1, radius=Radius.CHIP,
                         icon=AppIcon.AUDIO if row.site in providers.AUDIO_WORKS else AppIcon.VIDEO)]
                  if covers else []),
                ft.Column(expand=True, spacing=2, controls=[
                    ft.Row(spacing=Space.SM, controls=[
                        ft.Text(row.title or row.key, expand=True, style=text_style(TYPE.body), max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS, tooltip=row.title or None),
                        ft.Text(words.amount_text(row.listened_ms), style=text_style(TYPE.label))]),
                    ft.ProgressBar(value=row.listened_ms / top, bar_height=4, border_radius=2, color=palette.primary,
                                   bgcolor=ft.Colors.TRANSPARENT),
                    ft.Text(meta, style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS),
                ]),
            ])))
    return _card(shell, ft.Column(spacing=Space.XS, controls=[
        ft.Text(title, style=text_style(TYPE.subtitle)), *lines]), width=width)


@ft.component
def StatsView(site: str, width: float, revision: int, on_author):
    """``on_author(name)``: show that author's plays."""
    shell = use_shell()
    palette = palette_for(shell.page)
    days, set_days = ft.use_state(30)
    found, set_found = ft.use_state(None)

    async def load() -> None:
        set_found(await asyncio.to_thread(stats, shell.play_history.core, days=days, site=site))

    ft.use_effect(lambda: shell.page.run_task(load), [days, site, revision])
    spans = ft.Row(spacing=Space.XS, controls=[
        ft.Chip(label=span_label(value), selected=value == days, show_checkmark=False,
                on_select=lambda _e, value=value: set_days(value)) for value in SPANS])
    if found is None:
        return ft.Column(controls=[spans, ft.Container(padding=Space.XL, alignment=ft.Alignment.CENTER,
                                                       content=ft.ProgressRing())])
    if not found.listened_ms:
        return ft.Column(controls=[spans, ft.Container(padding=Space.XL, alignment=ft.Alignment.CENTER, content=ft.Text(
            tr("Nothing played in this time.", "这段时间没有播放记录。", "この期間の再生はありません。"),
            color=palette.on_surface_variant))])
    gap = Space.MD
    wide = width >= 760
    across = 4 if width >= 640 else 2
    tile = (width - gap * (across - 1)) / across
    average = found.listened_ms // max(1, found.active_days)
    half = (width - gap) / 2 if wide else width
    controls: list[ft.Control] = [
        spans,
        ft.Row(wrap=True, spacing=gap, run_spacing=gap, controls=[
            _figure(shell, words.amount_text(found.listened_ms), tr("Played in all", "总时长", "合計再生時間"), tile),
            _figure(shell, words.amount_text(average), tr("On a day with plays", "有播放的日子平均", "再生した日の平均"), tile),
            _figure(shell, str(found.active_days), tr("Days with plays", "播放天数", "再生した日数"), tile),
            _figure(shell, str(found.items), tr("Different items", "作品数", "作品数"), tile),
        ]),
        _chart(shell, found, width),
    ]
    if len(found.sites) > 1:
        controls.append(ft.Text("  ·  ".join(f"{site_label(name)} {words.amount_text(ms)}" for name, ms in found.sites),
                                style=text_style(TYPE.meta, color=palette.on_surface_variant)))
    ranks = [_ranking(shell, tr("Most played", "常看常听", "よく再生した作品"), found.top_items, half,
                      lambda row: shell.open(routes.route(routes.DETAIL, "video", row.key)), covers=True)]
    if found.top_authors:
        ranks.append(_ranking(shell, tr("Circles and authors", "社团与作者", "サークル・作者"), found.top_authors, half,
                              lambda row: on_author(row.title), covers=False))
    controls.append(ft.Row(spacing=gap, vertical_alignment=ft.CrossAxisAlignment.START, controls=ranks) if wide
                    else ft.Column(spacing=gap, controls=ranks))
    return ft.Column(spacing=gap, controls=controls)
