"""Downloading a season, or a whole series, from Jellyfin / Emby: what it takes is shown first.

Episodes already downloaded, in the task list, or that the account may not download are counted and left
out. The rest goes to the waiting list like any selection, so the download rules and file names apply.
"""
from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass, field

import flet as ft

from ...core.download.manager import download_manager
from ...core.mediaserver import MediaServerError, browse
from ...core.mediaserver.models import Item
from ...core.models import TaskStatus
from ...i18n import tr
from ...logging_setup import get_logger
from ...presentation.tools.common import format_bytes
from ...presentation.search.download_status import (SearchDownloadStatus, query_download_statuses,
                                                    statuses_from_states)
from ..icons import AppIcon
from ..services.dialogs import component_content
from ..stores.app_state import use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Space

logger = get_logger(__name__)
_HAVE = (SearchDownloadStatus.DOWNLOADED, SearchDownloadStatus.REMOTE)
_WAITING = {TaskStatus.QUEUED_META, TaskStatus.QUEUED_DOWNLOAD, TaskStatus.RESOLVING, TaskStatus.DOWNLOADING}


@dataclass
class SeasonPlan:
    id: str
    name: str
    take: list[Item] = field(default_factory=list)
    have: int = 0
    queued: int = 0
    refused: int = 0  # the server does not let this account download them

    @property
    def size(self) -> int:
        return sum(item.sources[0].size for item in self.take if item.sources)

    @property
    def total(self) -> int:
        return len(self.take) + self.have + self.queued + self.refused


def plan(episodes: Iterable[Item], have: set[str], queued: set[str]) -> list[SeasonPlan]:
    """The episodes by season, in the server's order."""
    seasons: dict[str, SeasonPlan] = {}
    for item in episodes:
        season = seasons.setdefault(item.season_id or item.season_name, SeasonPlan(
            item.season_id or item.season_name, item.season_name or tr("Episodes", "剧集", "エピソード")))
        if not item.can_download:
            season.refused += 1
        elif item.key in queued:
            season.queued += 1
        elif item.key in have:
            season.have += 1
        else:
            season.take.append(item)
    return list(seasons.values())


def summary(season: SeasonPlan) -> str:
    """"10 episodes, 4.2 GB · 2 downloaded · 1 in the list"."""
    count = len(season.take)
    size = f", {format_bytes(season.size)}" if season.size else ""
    parts = [tr(f"{count} episodes{size}", f"{count} 集{size.replace(', ', '，')}", f"{count} 話{size.replace(', ', '、')}")]
    if season.have:
        parts.append(tr(f"{season.have} downloaded", f"已下载 {season.have} 集", f"保存済み {season.have} 話"))
    if season.queued:
        parts.append(tr(f"{season.queued} in the task list", f"已在队列 {season.queued} 集", f"キュー内 {season.queued} 話"))
    if season.refused:
        parts.append(tr(f"{season.refused} not allowed by the server", f"服务器不允许下载 {season.refused} 集",
                        f"サーバーが許可していない {season.refused} 話"))
    return "  ·  ".join(parts)


async def _read(shell, item: Item) -> list[SeasonPlan]:
    session = shell.media_accounts[item.kind]
    series, season = (item.series_id, item.id) if item.type == "Season" else (item.id, "")
    episodes = await session.call(browse.all_episodes, item.kind, series, season)
    keys = [episode.key for episode in episodes]
    manager = shell.downloads.manager
    if not keys:
        statuses = {}
    elif getattr(manager, "remote", False):
        statuses = statuses_from_states(await asyncio.to_thread(manager.download_states, keys), keys)
    else:
        statuses = await asyncio.to_thread(query_download_statuses, download_manager.history, keys)
    queued = {entry.task.video_id for entry in shell.tasks.items.values() if entry.task.status in _WAITING}
    return plan(episodes, {key for key, status in statuses.items() if status in _HAVE}, queued)


@ft.component
def SeasonPicker(item: Item, chosen: dict, on_change):
    """``chosen``: season id → its plan, for the dialog's button; ``on_change()`` after each change."""
    shell = use_shell()
    palette = palette_for(shell.page)
    found, set_found = ft.use_state(None)
    error, set_error = ft.use_state("")
    picked, set_picked = ft.use_state(frozenset())

    async def load() -> None:
        try:
            seasons = await _read(shell, item)
        except Exception as exc:
            logger.info("Listing the episodes failed", exc_info=True)
            set_error(str(exc) if isinstance(exc, MediaServerError) else
                      tr("Could not list the episodes.", "无法读取剧集列表。", "エピソード一覧を取得できません。"))
            return
        set_found(tuple(seasons))
        choose(frozenset(season.id for season in seasons if season.take), seasons)

    def choose(ids: frozenset, seasons) -> None:
        set_picked(ids)
        chosen.clear()
        chosen.update({season.id: season for season in seasons if season.id in ids})
        on_change()

    ft.use_effect(lambda: shell.page.run_task(load), [])
    if error:
        return ft.Text(error, style=text_style(TYPE.body, color=palette.danger.fg))
    if found is None:
        return ft.Container(height=120, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
    if not found:
        return ft.Text(tr("No episodes here.", "这里没有剧集。", "エピソードがありません。"), style=text_style(TYPE.body))
    return ft.Column(tight=True, spacing=Space.XS, controls=[
        ft.Row(spacing=Space.SM, controls=[
            ft.Checkbox(value=season.id in picked, disabled=not season.take, on_change=lambda _e, season=season: choose(
                picked ^ {season.id}, found)),
            ft.Column(expand=True, spacing=0, controls=[
                ft.Text(season.name, style=text_style(TYPE.label)),
                ft.Text(summary(season), style=text_style(TYPE.meta, color=palette.on_surface_variant)),
            ]),
        ]) for season in found])


def open_season_download(shell, item: Item) -> None:
    page = shell.page
    chosen: dict[str, SeasonPlan] = {}
    button = ft.FilledButton(content=tr("Download", "下载", "ダウンロード"), icon=AppIcon.DOWNLOAD, disabled=True)

    def changed() -> None:
        episodes = [episode for season in chosen.values() for episode in season.take]
        size = sum(season.size for season in chosen.values())
        words = f" · {format_bytes(size)}" if size else ""
        button.disabled = not episodes
        button.content = tr(f"Download {len(episodes)}{words}", f"下载 {len(episodes)} 集{words}",
                            f"{len(episodes)} 話をダウンロード{words}") if episodes else tr("Download", "下载", "ダウンロード")
        button.update()

    async def download(_e) -> None:
        episodes = [episode.search_video() for season in chosen.values() for episode in season.take]
        page.pop_dialog()
        name = f"{item.series_name} {item.name}".strip() if item.type == "Season" else item.name
        await shell.downloads.stage_videos(episodes, rule_id=shell.downloads.page_rule("detail"), label=name)

    button.on_click = download
    width = min(480, max(280, (page.width or 480) - 2 * Space.XL))
    page.show_dialog(ft.AlertDialog(
        title=ft.Text(tr("Download the season", "下载本季", "シーズンをダウンロード") if item.type == "Season" else
                      tr("Download the series", "下载全剧", "シリーズをダウンロード")),
        content=ft.Container(width=width, content=ft.Column(tight=True, spacing=Space.SM, scroll=ft.ScrollMode.AUTO, controls=[
            ft.Text(item.name if item.type != "Season" else f"{item.series_name} · {item.name}",
                    style=text_style(TYPE.body), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
            component_content(SeasonPicker, item, chosen, changed)])),
        actions=[ft.TextButton(content=tr("Cancel", "取消", "キャンセル"), on_click=lambda _e: page.pop_dialog()), button]))
