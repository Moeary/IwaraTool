"""A Hanime1 film's versions, and its files with either Chinese subtitles, above the page's buttons.

Each version has a page, a download and a resume point of its own; the subtitles are one choice for
every film, as on the site.
"""
from __future__ import annotations

import asyncio

import flet as ft

from ....core import hanime1
from ....core.download.manager import download_manager
from ....i18n import tr
from ....logging_setup import get_logger
from ....presentation.media.detail_info import subtitle_names
from ....presentation.search.download_status import (SearchDownloadStatus, query_download_statuses,
                                                     statuses_from_states)
from ... import routes
from ...icons import AppIcon
from ...stores.app_state import subscribe, use_shell
from ...stores.detail import DetailModel
from ...theme import palette_for, text_style
from ...tokens import TYPE, Size, Space

logger = get_logger(__name__)
_HAVE = (SearchDownloadStatus.DOWNLOADED, SearchDownloadStatus.REMOTE)


def open_version(shell, model: DetailModel, key: str) -> None:
    """The version's page in place of this one (Back leaves the film); one playing goes on from its second."""
    if key == model.item_id:
        return
    other = model.version(key)
    if model.state.playing:
        shell.handoff_positions[key] = model.position
        other.state.playing = True
        shell.play_history.anew(key)
    shell.navigator.show(routes.route(routes.DETAIL, "video", key))


async def _downloaded(shell, keys: list[str]) -> frozenset[str]:
    manager = shell.downloads.manager
    try:
        if getattr(manager, "remote", False):
            found = statuses_from_states(await asyncio.to_thread(manager.download_states, keys), keys)
        else:
            found = await asyncio.to_thread(query_download_statuses, download_manager.history, keys)
    except Exception:
        logger.debug("Reading which versions are downloaded failed", exc_info=True)
        return frozenset()
    return frozenset(key for key, status in found.items() if status in _HAVE)


@ft.component
def HanimeChoices(model: DetailModel):
    shell = use_shell()
    subscribe(model.state)
    palette = palette_for(shell.page)
    versions = model.versions()
    have, set_have = ft.use_state(frozenset())
    downloads = shell.caps.downloads

    async def look() -> None:
        if versions and downloads:
            set_have(await _downloaded(shell, [version.key for version in versions]))

    ft.use_effect(look, [model.item_id, shell.state.nas, shell.state.download_marks_revision])

    def label(text: str) -> ft.Control:
        return ft.Text(text, style=text_style(TYPE.label, color=palette.on_surface_variant))

    def row(*controls: ft.Control) -> ft.Control:
        return ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.XS,
                      vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=list(controls))

    async def queue_all() -> None:
        film = model.film
        await shell.downloads.stage_videos([film.at(version.key).video for version in versions],
                                           rule_id=shell.downloads.page_rule("detail"), label=film.title)

    rows: list[ft.Control] = []
    if versions:
        chips = [ft.Chip(
            key=version.key, label=version.name, selected=version.key == model.item_id, show_checkmark=False,
            leading=ft.Icon(AppIcon.CHECK, size=Size.ICON_SM, color=palette.success.fg) if version.key in have else None,
            tooltip=tr("Downloaded", "已下载", "保存済み") if version.key in have else None,
            on_select=lambda _e, key=version.key: open_version(shell, model, key),
        ) for version in versions]
        if downloads:
            chips.append(ft.IconButton(
                key="all-versions", icon=AppIcon.DOWNLOAD,
                tooltip=tr(f"Download all {len(versions)} versions", f"下载全部 {len(versions)} 个版本",
                           f"{len(versions)} つのバージョンをすべてダウンロード"),
                on_click=lambda _e: shell.page.run_task(queue_all)))
        rows.append(row(label(tr("Version", "版本", "バージョン")), *chips))
    if model.has_both_subtitles() and not model.state.local:  # (a downloaded copy plays as it is)
        current = hanime1.subtitle_language() or hanime1.SUBTITLES[0]
        hint = tr("For playing and downloading, on every film that has both", "播放与下载所用的字幕，对所有提供两种字幕的影片生效",
                  "再生とダウンロードに使う字幕です。両方ある動画すべてに適用されます")
        rows.append(row(label(tr("Subtitles", "字幕", "字幕")), *[ft.Chip(
            key=language, label=name, selected=language == current, show_checkmark=False, tooltip=hint,
            on_select=lambda _e, language=language: model.choose_subtitles(language),
        ) for language, name in subtitle_names().items()]))
    return ft.Column(spacing=Space.SM, controls=rows)
