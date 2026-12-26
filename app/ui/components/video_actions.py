"""``VideoActions``: the unified action list as a menu or an action sheet.

Entries come from ``presentation.media.video_actions`` (same order as the old
right-click menus).  Where the downloaded copy is takes a history lookup, so
the list is built when the menu opens, not for every card on screen.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import flet as ft

from ...core import hanime1, site as sites, works
from ...core.download.history_actions import remote_unreachable_message
from ...core.download.locations import FileLocation
from ...core.media_sources import disabled_reason
from ...core.playback import video_player
from ...core.search.models import SearchVideo
from ...core.download.quality_upgrade import BEST_QUALITY, quality_rank
from ...i18n import tr
from ...presentation.media import detail_info
from ...presentation.media import video_actions as va
from ...presentation.media.cards import KIND_IMAGE, CardView, not_played_online
from .. import routes
from ..icons import AppIcon, StateIcon
from ..services.notify import notice
from ..theme import text_style
from ..services.media_urls import save_to_device
from ..tokens import TYPE, Space
from . import bookmarks

_ICONS = {
    va.DETAIL: AppIcon.OPEN_IN_NEW,
    va.PLAY: AppIcon.PLAY,
    va.PLAY_BUILTIN: AppIcon.PLAY,
    va.PLAY_EXTERNAL: AppIcon.OPEN_IN_NEW,
    va.OPEN_FOLDER: AppIcon.FOLDER_OPEN,
    va.COPY_PATH: AppIcon.COPY,
    va.SAVE_TO_DEVICE: AppIcon.SAVE_TO_DEVICE,
    va.NAS_FOLDER: AppIcon.FOLDER_OPEN,
    va.COPY_NAS_PATH: AppIcon.COPY,
    va.DOWNLOAD: AppIcon.DOWNLOAD,
    va.BOOKMARK: StateIcon.SAVED.rest,
    va.UNBOOKMARK: StateIcon.SAVED.active,
    va.WATCH_LATER: StateIcon.SAVED.rest,
    va.REMOVE_LATER: StateIcon.SAVED.active,
    va.OPEN_BROWSER: AppIcon.BROWSER,
    va.COPY_LINK: AppIcon.LINK,
    va.AUTHOR_PAGE: AppIcon.AUTHOR,
    va.SELECT: StateIcon.SELECT.rest,
    va.UPGRADE: AppIcon.UPGRADE,
}


def plays_externally(action: va.VideoAction) -> bool:
    """Resolve the default player the same way in the menu and the library panel."""
    return action.id == va.PLAY_EXTERNAL or (
        action.id == va.PLAY and bool(action.value) and video_player.opens_externally(action.value))


class VideoMenu:
    """What a page's video cards offer; ``item_for`` maps a card to its ``SearchVideo``."""

    def __init__(
        self,
        shell,
        *,
        scope: str,
        item_for: Callable[[CardView], Any],
        on_select: Callable[[CardView], None] | None = None,
        download: bool = True,
        play_here: Callable[[CardView], None] | None = None,
        on_external_play: Callable[[CardView], None] | None = None,
        upgrade: bool = False,
        collection: str = "",
    ):
        """``play_here``: play a downloaded file in this page's own player instead of on the post's page."""
        self.shell = shell
        self.scope = scope
        self.item_for = item_for
        self.play_here = play_here
        self.on_external_play = on_external_play
        self.on_select = on_select
        self.download = download  # False on the library: its records are downloaded already
        self.upgrade = upgrade  # the library: download a lower-quality file again in a better one
        self.collection = collection

    @property
    def manager(self):
        """The downloads' manager: records, watched marks and upgrades are the NAS's when connected."""
        return self.shell.downloads.manager

    def _kind(self, card: CardView) -> str:
        return "image" if card.kind == KIND_IMAGE else "video"

    async def actions(self, card: CardView, *, touch: bool = False) -> list[va.VideoAction]:
        video = self.item_for(card)
        if not isinstance(video, SearchVideo):
            return []
        history_id = card.history_id
        image = card.kind == KIND_IMAGE
        location = FileLocation()
        if history_id and not image:
            location = await asyncio.to_thread(va.record_location, self.manager, history_id)
        site = sites.site_of_item(video)
        url = hanime1.visit_url(detail_info.page_url(self._kind(card), history_id, site) if history_id
                                else str(video.source_url or ""))
        online = not hanime1.native_id(history_id) or self.shell.search.hanime_available()
        save_action = None
        if online and history_id and not image:
            session = self.shell.hanime_account if self.shell.state.hanime else None
            if not session or not session.signed_in or self.collection in (bookmarks.CREATORS, bookmarks.SAVED):
                save_action = await bookmarks.menu_action(self.shell.bookmarks.current, video, history_id)
            elif session.allowed and hanime1.native_id(history_id):
                # A card menu should not fetch a private watch page just to check its state.
                # The Watch Later grid is the only place we know that removal is appropriate.
                remove = self.collection == "saves"
                label = tr("Remove from Watch later", "从稍后观看移除", "後で見るから削除") if remove else tr(
                    "Save to Watch later", "收藏到稍后观看", "後で見るに保存")
                save_action = va.VideoAction(va.REMOVE_LATER if remove else va.WATCH_LATER, label,
                                             va.GROUP_DOWNLOAD, str(session.state.epoch))
        work_site = works.site_of(history_id)
        download = (self.download and self.shell.caps.downloads and card.selectable and not image and online
                    and not disabled_reason((history_id,)))  # DLsite Play only plays online
        label = (await asyncio.to_thread(self.shell.downloads.page_action, self.scope))[0] if download else ""
        actions = va.video_actions(
            location,
            url=url,
            detail=bool(history_id) and online,
            can_stream=bool(history_id) and not image and online and (
                video.downloadable or work_site is not None and not not_played_online(video)),
            download=download, download_text=label,
            # An audio work's author is its circle: the entry lists the circle's works.
            author=(video.author_name if work_site else video.author_username) if online else "",
            select=touch and self.on_select is not None and card.selectable,
            open_folder=self.shell.caps.open_downloads,
            external_default=self._external_default(location),
            save_to_device=self.shell.caps.save_to_device,
            save_action=save_action,
        )
        if (self.upgrade and online and history_id and not image and (location.local_path or self.shell.remote)
                and not location.is_remote):
            record = await asyncio.to_thread(self.manager.history.get_record, history_id) or {}
            quality = str(record.get("quality", "") or "")
            if quality_rank(quality) < quality_rank(BEST_QUALITY):
                actions.append(va.VideoAction(va.UPGRADE, va.upgrade_label(quality), va.GROUP_DOWNLOAD))
        return actions

    def _external_default(self, location) -> bool | None:
        """Where Settings plays this downloaded file; None where no choice is offered."""
        if not self.shell.caps.external_player or not location.local_path:
            return None
        return video_player.opens_externally(location.local_path)

    async def play(self, card: CardView) -> None:
        """The card's Play entry (Settings → click actions "play"); its detail page when it has none."""
        play = next((a for a in await self.actions(card) if a.id == va.PLAY), None)
        if play is not None:
            await self.run(card, play)
        elif card.history_id:
            await self.run(card, va.VideoAction(va.DETAIL, va.detail_label(), va.GROUP_DETAIL))

    async def choose_player(self, card: CardView) -> bool:
        """Long-press on a downloaded file: in the app or in an external player (plus Select); False if no choice."""
        if not self.shell.caps.external_player or not card.history_id or card.kind == KIND_IMAGE:
            return False
        location = await asyncio.to_thread(va.record_location, self.manager, card.history_id)
        external = self._external_default(location)
        if external is None:
            return False
        choices = va.player_choices(location, external_default=external)
        if self.on_select is not None and card.selectable:
            choices.append(va.VideoAction(va.SELECT, va.select_label(), va.GROUP_PAGE))
        open_action_sheet(self.shell.page, card.title, choices, lambda action: self.shell.page.run_task(self.run, card, action))
        return True

    async def run(self, card: CardView, action: va.VideoAction) -> None:
        shell, page = self.shell, self.shell.page
        video = self.item_for(card)
        kind = self._kind(card)
        if plays_externally(action):
            mode = video_player.external_mode() if action.id == va.PLAY_EXTERNAL else None
            ok, message = await asyncio.to_thread(video_player.open_local_video, action.value, mode=mode)
            if not ok:
                notice(page, "error", va.cannot_open_title(), message)
            else:
                audio = getattr(shell, "audio", None)
                if audio is not None and audio.active:
                    page.run_task(audio.pause)  # the other player plays now: the audio queue stops
                if self.on_external_play is not None:
                    self.on_external_play(card)
                if card.history_id:
                    await asyncio.to_thread(self.manager.set_videos_watched, [card.history_id], True)
            return
        if action.id in (va.PLAY, va.PLAY_BUILTIN) and self.play_here is not None and card.history_id:
            self.play_here(card)
            return
        if action.id in (va.DETAIL, va.PLAY, va.PLAY_BUILTIN):
            shell.details.remember(video, card.history_id)
            if action.id in (va.PLAY, va.PLAY_BUILTIN) and works.site_of(card.history_id):
                shell.works.model(card.history_id).request_play()  # a work plays in the audio player
            elif action.id in (va.PLAY, va.PLAY_BUILTIN):
                shell.details.model(kind, card.history_id).state.playing = True
            shell.open(routes.route(routes.DETAIL, kind, card.history_id))
        elif action.id == va.OPEN_FOLDER:
            ok, message = await asyncio.to_thread(self.manager.open_history_output, card.history_id, open_file=False)
            if not ok:
                notice(page, "warning", va.cannot_open_title(), message)
        elif action.id == va.NAS_FOLDER:
            location = await asyncio.to_thread(va.record_location, self.manager, card.history_id)
            notice(page, "warning", va.cannot_open_title(), remote_unreachable_message(location, for_folder=True))
        elif action.id == va.SAVE_TO_DEVICE:
            await save_to_device(page, action.value)
        elif action.id in (va.COPY_PATH, va.COPY_NAS_PATH, va.COPY_LINK):
            await ft.Clipboard().set(action.value)
            notice(page, "success", va.copied_title(), action.value, duration_ms=1800)
        elif action.id == va.OPEN_BROWSER:
            await ft.UrlLauncher().launch_url(action.value)
        elif action.id == va.DOWNLOAD and isinstance(video, SearchVideo):
            await shell.downloads.stage_videos([video], rule_id=shell.downloads.page_rule(self.scope),
                                               label=video.title or video.video_id)
        elif action.id in (va.BOOKMARK, va.UNBOOKMARK) and isinstance(video, SearchVideo):
            await bookmarks.run_menu_action(shell.bookmarks.current, video, card.history_id, action)
        elif action.id in (va.WATCH_LATER, va.REMOVE_LATER) and hanime1.native_id(card.history_id):
            from .hanime_account import watch_later

            if action.value == str(shell.hanime_account.state.epoch):
                await watch_later(shell, shell.hanime_account.state.epoch, card.history_id, action.id == va.WATCH_LATER)
        elif action.id == va.AUTHOR_PAGE:
            if hanime1.native_id(card.history_id):
                shell.open_search(lambda: shell.search.search_for(hanime1.SOURCE, action.value))
            elif site := works.site_of(card.history_id):
                from ...core.asmr import search as asmr_search

                shell.open_search(lambda: shell.search.browse_works(
                    site.key, keyword=asmr_search.condition("circle", action.value)))
            else:
                shell.open(routes.route(routes.AUTHOR, action.value))
        elif action.id == va.SELECT and self.on_select is not None:
            self.on_select(card)
        elif action.id == va.UPGRADE and card.history_id:
            summary = await asyncio.to_thread(self.manager.upgrade_quality, [card.history_id], force=True)
            notice(page, *va.upgrade_notice(summary))


def menu_items(actions: list[va.VideoAction], on_pick: Callable[[va.VideoAction], None]) -> list[ft.PopupMenuItem]:
    items: list[ft.PopupMenuItem] = []
    group = None
    for action in actions:
        if group is not None and action.group != group:
            items.append(ft.PopupMenuItem())  # no content: a divider
        group = action.group
        items.append(ft.PopupMenuItem(content=action.label, icon=_ICONS.get(action.id),
                                      on_click=lambda _e, action=action: on_pick(action)))
    return items


def open_action_sheet(page: ft.Page, title: str, actions: list[va.VideoAction],
                      on_pick: Callable[[va.VideoAction], None]) -> None:
    """Phones: the same entries as a bottom sheet."""

    def pick(action: va.VideoAction) -> None:
        page.pop_dialog()
        on_pick(action)

    rows: list[ft.Control] = [ft.Container(
        padding=ft.Padding.symmetric(horizontal=Space.LG, vertical=Space.SM),
        content=ft.Text(title, style=text_style(TYPE.label), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
    )]
    group = None
    for action in actions:
        if group is not None and action.group != group:
            rows.append(ft.Divider(height=1))
        group = action.group
        rows.append(ft.ListTile(leading=ft.Icon(_ICONS.get(action.id)), title=ft.Text(action.label),
                                on_click=lambda _e, action=action: pick(action)))
    page.show_dialog(ft.BottomSheet(
        show_drag_handle=True,
        content=ft.Container(
            padding=ft.Padding.only(bottom=Space.LG),
            content=ft.Column(tight=True, spacing=0, scroll=ft.ScrollMode.AUTO, controls=rows),
        ),
    ))
