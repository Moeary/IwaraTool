"""The window's controller: state, navigation, global preferences and events.

One ``Shell`` per window, handed to components through ``ShellContext``.
Components call its methods; it writes ``AppState`` and the components that
read the changed fields re-render.  Blocking work (the core's settings and
download queries) runs with ``asyncio.to_thread``.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable  # noqa: F401 - annotations

import flet as ft

from ..config import app_config
from ..core import account, hanime1, providers
from ..core.download.manager import download_manager
from ..core.playback import video_player
from ..core.remote import connection as nas
from ..i18n import current_language, tr
from ..logging_setup import get_logger
from ..presentation import clipboard_links, preferences
from ..presentation.downloads.task_statuses import badge_counts
from ..presentation.media import card_size
from ..presentation.shortcuts import SCOPE_PLAYER
from ..presentation.updates import apk_for, release_offer
from . import layout, routes
from .browsing import BrowsingActions, startup_site
from .navigation import ShellNavigator
from .platform import privacy
from .platform.capabilities import MOBILE_PLATFORMS, Capabilities, capabilities, current_host
from .services.dialogs import confirm
from .services.downloads import DownloadService
from .services.events import EventBridge
from .services.images import ImageService
from .services.system_notices import SystemNotices
from .shortcuts import ShortcutMap
from .stores.app_state import AppState
from .stores.bookmarks import BookmarkStores
from .stores.collection import CollectionStore, HanimeFeeds
from .stores.detail import DetailStore
from .stores.asmr_home import AsmrHomeStore
from .stores.asmr_work import AsmrWorks
from .stores.audio import AudioSession
from .stores.asmr_account import AsmrSession
from .stores.floating_lyrics import FloatingLyrics
from .stores.hanime import HanimeSession
from .stores.hanime_home import HanimeHomeStore
from .stores.home import HomeStore
from .stores.media_home import MediaHomeStore
from .stores.media_playback import MediaReports
from .stores.media_server import MediaServerSessions
from .stores.media_views import MediaViews
from .stores.library import LibraryStore
from .stores.play_history import HistoryStore
from .stores.time_marks import MarkStore
from .stores.playback_progress import PlaybackProgress
from .stores.repair import RepairStore
from .stores.rules import RulesStore
from .stores.search import SearchStore
from .stores.subscriptions import SubscriptionStore
from .stores.tasks import TaskStore
from .stores.tools import ToolsStore
from .window import WindowActions, platform_name

logger = get_logger(__name__)


class Shell(BrowsingActions, WindowActions):
    def __init__(self, page: ft.Page, *, start: str | None = None, theme_override: str = ""):
        self.page = page
        self.loop = asyncio.get_running_loop()
        self.theme_override = theme_override  # dev/screenshot runs: not saved
        desktop = platform_name(page) not in MOBILE_PLATFORMS
        video_player.set_external_available(Capabilities(platform_name(page), current_host()).external_player)
        first = start or routes.startup_destination(app_config.startup_page, desktop=desktop)
        if not routes.allowed(first, desktop=desktop):
            first = routes.HOME  # --route /repair on a phone
        selected = startup_site()
        self.state = AppState(
            layout=self._layout(page.width or 1280, page.height or 800),
            destination=first,
            path=routes.route(first),
            language=current_language(),
            theme_mode=theme_override or preferences.normalize_theme_mode(app_config.theme_mode),
            rating=selected.fixed_rating or preferences.current_rating(),
            site=preferences.current_site(),
            provider=selected.provider,
            logged_in=account.is_logged_in(download_manager),
            cover_size=card_size.saved_card_width(),
            nas=nas.backend().url if nas.backend() else "",
        )
        self.navigator = ShellNavigator(self._on_navigated, start=first)
        self.bridge = EventBridge(self.loop)
        self.events = self.bridge.group()
        self.shortcuts = ShortcutMap()
        self.player_keys = ShortcutMap((SCOPE_PLAYER,))  # the audio player's full view
        self.manager = download_manager
        # Settings records a new shortcut: the next key press goes here instead of running an action.
        self.key_capture: Callable[[str, str], None] | None = None
        self.back_steps: list[Callable[[], None]] = []  # what Back closes on the page first (components/back_step.py)
        self.typing: set[object] = set()  # text fields beside the audio player's keys, while they are edited
        # Where a video was when one player handed it to another (video page ⇄ mini player), in ms.
        self.handoff_positions: dict[str, int] = {}
        # The stream quality the user picked for that video, so the other player keeps it.
        self.handoff_quality: dict[str, str] = {}
        # Downloads and the library: this device's manager, or the NAS's (core/remote) when connected.
        downloads_manager = nas.active() or download_manager
        self.downloads = DownloadService(self, downloads_manager)
        self.tasks = TaskStore(downloads_manager)
        self.images = ImageService(download_manager)
        persistent = self.caps.native and not page.web
        self.search = SearchStore(self, download_manager, provider=selected.provider, persistent=persistent)
        search_page = self.navigator.destinations[routes.SEARCH]
        search_page.snapshot_state, search_page.restore_state = self.search.place, self.search.restore_place
        self.likes = CollectionStore(self, download_manager)
        self.hanime_feeds = HanimeFeeds(self, download_manager)
        local_path = app_config.history_db_path if persistent else None
        self.bookmarks = BookmarkStores(self, download_manager, local_path)
        self.progress = PlaybackProgress(persistent=persistent)
        self.play_history = HistoryStore(self, local_path)
        self.marks = MarkStore(self.play_history.core)
        self.hanime_account = HanimeSession(self)
        self.asmr_account = AsmrSession(self, download_manager)
        self.media_accounts = MediaServerSessions(self)
        self.media_views = MediaViews()  # how each Jellyfin / Emby container page was left
        self.media_reports = MediaReports(self)
        self.home = HomeStore(self, download_manager)
        self.hanime_home = HanimeHomeStore(self, download_manager)
        self.asmr_home = AsmrHomeStore(self, download_manager)
        self.media_homes = {kind: MediaHomeStore(self, download_manager, kind) for kind in providers.MEDIA_SERVERS}
        self.homes = {providers.IWARA: self.home, hanime1.SOURCE: self.hanime_home, providers.ASMR: self.asmr_home,
                      **self.media_homes}
        self.details = DetailStore(self, download_manager)
        self.asmr_works = AsmrWorks(self, download_manager)
        self.audio = AudioSession(self, download_manager)
        self.lyrics = FloatingLyrics(self)
        self.subscriptions = SubscriptionStore(self, download_manager)
        self.library = LibraryStore(self, downloads_manager)
        self.apply_downloads_routes()
        self.rules = RulesStore(self, download_manager)
        self.repair = RepairStore(self, download_manager)
        self.tools = ToolsStore(self)
        self.notices = SystemNotices(self, download_manager)
        self.drafts: dict[str, str] = {}  # unsent input (typed links…) kept across destination switches
        self._resize_handle: asyncio.TimerHandle | None = None
        self._awake = False
        self._offered_clipboard = ""
        self._profile_asked = False
        self._rail_reach: float | None = None  # where a rail drag has got to (moves arrive faster than renders)
        self._last_tool = "rules"  # the Tools entry reopens the tool used last (presentation/tools/hub.py keys)
        self._closed = False
        self._remote_done: set[str] | None = None  # finished NAS task IDs at the last poll (a new one re-reads the library)
        self._return_to = routes.HOME  # where Back leaves a phone's secondary page (settings, rules…)
        self._pending_size: tuple[float, float] | None = None
        self._video_fullscreen = False  # the layout holds still meanwhile (see set_video_fullscreen)
        self._video_fullscreen_ended = float("-inf")
        self._last_layout = float("-inf")  # when a resize last rebuilt the layout (see _schedule_layout)

    # ── navigation ───────────────────────────────────────────────────────────

    def _on_navigated(self, destination: str, path: str) -> None:
        if destination not in routes.PRIMARY and self.state.destination in routes.PRIMARY:
            self._return_to = self.state.destination
        self.state.destination = destination
        self.state.path = path
        self.state.can_back = self.navigator.can_go_back()
        self.state.account_open = False
        self.state.drawer_open = False
        self.leave_player()

    def leave_player(self) -> None:
        """The audio player's full view covers the page: shrink it to its bar to show where this led."""
        audio = getattr(self, "audio", None)
        if audio is not None and audio.state.expanded:
            audio.set_expanded(False)

    def select(self, destination: str) -> None:
        """A navigation item was clicked: switch, or return to the top when already there."""
        if not routes.allowed(destination, desktop=self.caps.desktop):
            return
        self.leave_player()
        if destination == self.state.destination:
            self.navigator.go_root(destination)
        else:
            self.navigator.switch(destination)

    def select_entry(self, entry: str) -> None:
        """A rail / bar / panel entry: Tools opens the tool used last (rules at first)."""
        if entry == routes.TOOLS and self.caps.desktop:
            if not self.state.layout.two_pane:
                self.select(routes.TOOLS)  # the narrow window's tool list
            elif self.state.destination in routes.TOOL_GROUP:
                self.navigator.go_root(self.state.destination)
            else:
                self.open_tool(self._last_tool)
            return
        self.select(entry)

    def open_tool(self, key: str) -> None:
        """A Tools hub entry: rules, repair, or an upload tool (presentation/tools/hub.py)."""
        self._last_tool = key
        target = {"rules": routes.RULES, "repair": routes.REPAIR}.get(key, routes.TOOLS)
        if not routes.allowed(target, desktop=self.caps.desktop):
            return
        if target == routes.TOOLS:
            self.tools.choose_tool(key)
            if not self.state.layout.two_pane:
                self.open(routes.route(routes.TOOLS, key))
                return
        if target == self.state.destination:
            self.navigator.go_root(target)
        else:
            self.navigator.switch(target)

    def open(self, path: str, *, before=None) -> None:
        """``before``: see ``ShellNavigator.open`` (searches come through ``open_search``)."""
        if not routes.allowed(path, desktop=self.caps.desktop):
            return  # a link to a desktop-only page (repair, tools) on a phone
        self.leave_player()
        self.navigator.open(path, before=before)

    def back(self) -> bool:
        """One step back; False when there is none left (the phone then leaves the app).

        What lies over the page goes first, from the top: the account panel, the drawer, the audio
        player's full view; then, on a phone, a selection on the page."""
        if self.state.account_open:
            self.state.account_open = False
            return True
        if self.state.drawer_open:
            self.state.drawer_open = False
            return True
        if self.audio.state.expanded:
            self.audio.set_expanded(False)
            return True
        if self.caps.mobile and self.back_steps:
            self.back_steps[-1]()
            return True
        if self.navigator.back():
            return True
        if self.secondary_page():
            self.navigator.switch(self._return_to)
            return True
        if self.caps.mobile and self.state.destination != routes.HOME:
            # Material: back from another top-level destination goes home before it leaves the app.
            self.navigator.switch(routes.HOME)
            return True
        return False

    def cycle_destination(self, step: int) -> None:
        items = self.visible_destinations()
        if self.state.destination not in items:
            self.navigator.switch(items[0])
            return
        index = (items.index(self.state.destination) + step) % len(items)
        self.navigator.switch(items[index])

    def secondary_page(self) -> bool:
        """Phones: settings, rules and the other overflow destinations open over the bar's five
        (Material's bar holds 3–5), full screen with Back instead of a sixth bar item."""
        return self.state.layout.nav_mode == layout.NAV_BAR and self.state.destination not in routes.PRIMARY

    def visible_destinations(self) -> tuple[str, ...]:
        return routes.available(routes.PRIMARY + routes.SECONDARY, desktop=self.state.layout.is_desktop)

    # ── events from the core ─────────────────────────────────────────────────

    def connect(self) -> None:
        self.page.on_platform_brightness_change = self._on_platform_brightness
        self.events.on("language_changed", self._on_language)
        self.events.on("font_changed", lambda: self.apply_theme())
        self.events.on("home_layout_changed", self._on_home_layout_changed)
        self.events.on("content_rating_changed", self._on_rating_changed)
        self.events.on("site_changed", self._on_site_changed)
        self.events.on("history_changed", self._on_history_changed, coalesce=lambda *_a: "history")
        self.events.on("login_state_changed", self._on_login_changed)
        self.events.on("shortcuts_changed", self.shortcuts.refresh)
        self.events.on("shortcuts_changed", self.player_keys.refresh)
        self.events.on("release_update_available", self._on_release)
        for name in ("subscription_sources_changed", "subscription_source_added"):
            self.events.on(name, self._reload_subscriptions, coalesce=lambda *_args: "subscriptions")
        # Background notices (subscription refresh): in the window, or a system notification when it is
        # in the background (services/system_notices.py); the subscription list is read again too.
        self.events.on("desktop_notification_requested", self._on_desktop_notification)
        # Finished / failed downloads: every transition (no coalescing), batched by SystemNotices.
        self.events.on("task_status_changed", self.notices.on_task_status)
        for name in ("rules_changed", "active_rule_changed", "page_rule_changed"):
            self.events.on(name, self.rules.refresh, coalesce=lambda *_args: "rules")
        # A finished download is a new library record (the old page re-read on completion too).
        self.events.on("task_status_changed", self._on_task_finished,
                       coalesce=lambda _task_id="", status="", *_a: ("library", status))  # one per status: "completed" survives
        for name in ("task_added", "tasks_added", "task_status_changed", "task_removed", "tasks_removed", "staging_changed"):
            self.events.on(name, self._schedule_badges, coalesce=lambda *_args: "badges")
        self.tasks.attach(self)
        self.page.run_task(self.progress.prepare)
        self.page.run_task(self._watch_remote)
        if self.caps.native and not self.page.web and privacy.enabled():
            self.page.run_task(privacy.apply)
        if self.caps.native and not self.page.web:
            self.page.run_task(self.audio.restore)

    @property
    def remote(self) -> bool:
        """Downloads and the library are on a NAS (``core/remote``)."""
        return bool(getattr(self.downloads.manager, "remote", False))

    async def use_downloads_backend(self) -> None:
        """After connecting to or leaving a NAS: point the downloads and the library at it, read both again."""
        manager = nas.active() or download_manager
        self.downloads.manager = manager
        self.tasks.manager = manager
        self.library.switch_manager(manager)
        self._remote_done = None
        self.tasks.apply_snapshot([])
        self.apply_downloads_routes()
        self.state.nas = nas.backend().url if nas.backend() else ""  # re-renders the navigation and pages
        await self.downloads.load_remote_rules()
        await self.tasks.reload()
        await self.refresh_badges()
        await self.reread_download_marks()

    async def reread_download_marks(self, *, everywhere: bool = True) -> None:
        """What is downloaded or queued, read again where pages mark it (search results, subscriptions):
        from the NAS while connected, from this device otherwise.  ``everywhere=False`` (a NAS download
        finished) leaves subscriptions alone unless they show: their pages read them again when opened."""
        self.state.download_marks_revision += 1
        await self.search.refresh_statuses()
        await self.likes.refresh_statuses()
        await self.homes[self.state.provider].refresh_statuses()
        if self.state.hanime:
            await self.hanime_feeds.refresh_statuses()
        await self.bookmarks.current.refresh_statuses()
        shown = everywhere or self.state.destination == routes.SUBSCRIPTIONS
        if shown and self.subscriptions.state.loaded:
            await self.subscriptions.load()
            await self.subscriptions.reload_items()

    def apply_downloads_routes(self) -> None:
        """Rules are the NAS's when downloads go there: the Rules page (this device's rules) is left out."""
        if self.remote:
            routes.hide({routes.RULES}, reason="nas")
        else:
            routes.unhide("nas")

    async def _watch_remote(self) -> None:
        """A NAS sends no events: read its tasks every few seconds (often while downloads run or show)."""
        from ..core.models import TaskStatus

        if self.remote:
            await self.downloads.load_remote_rules()
        while not self._closed:
            if not self.remote:
                await asyncio.sleep(5)
                continue
            await self.tasks.reload()
            active, staged = self.tasks.badges
            self.state.active_downloads, self.state.staged_downloads = active, staged
            # A task finished since the last read (by its ID: counts miss the first one and cleared lists).
            done = {task_id for task_id, item in self.tasks.items.items() if item.task.status == TaskStatus.COMPLETED}
            if self._remote_done is not None and done - self._remote_done:
                self.library.request_reload()
                self.page.run_task(self.reread_download_marks, everywhere=False)
            self._remote_done = done
            busy = active or self.state.destination == routes.DOWNLOADS
            await asyncio.sleep(2 if busy else 10)

    def close(self) -> None:
        self._closed = True
        self.events.close()
        self.bridge.close()
        self.images.close()
        self.search.close()
        self.hanime_home.close()
        self.asmr_home.close()
        self.likes.clear()
        self.hanime_account.close()
        self.asmr_account.close()
        self.media_reports.close()
        self.media_accounts.close()
        for store in self.media_homes.values():
            store.close()
        self.bookmarks.close()
        self.play_history.close()
        self.details.close()
        self.asmr_works.close()
        self.audio.close()
        self.lyrics.close()
        self.repair.close()
        self.notices.close()
        self.tools.close()
        self.library.flush()

    def _on_release(self, release: dict) -> None:
        offer = release_offer(release if isinstance(release, dict) else {})
        if offer is None:
            return

        async def ask() -> None:
            title, message, informative, open_label, _later = offer.question
            url = offer.url
            if self.caps.server:
                # The server updates by pulling a new image, not from the viewer's browser.
                informative = tr("Update the server: docker compose pull && docker compose up -d "
                                 "(or pull the source and restart). Open the release notes?",
                                 "请在服务器上更新：docker compose pull && docker compose up -d"
                                 "（源码运行则拉取新代码后重启）。是否打开发布说明？",
                                 "サーバーを更新してください: docker compose pull && docker compose up -d"
                                 "（ソース実行ならコードを更新して再起動）。リリースノートを開きますか？")
            elif self.page.platform == ft.PagePlatform.ANDROID and not self.page.web:
                # Straight to the APK built for this phone's processor (the universal one otherwise).
                apk = apk_for(release.get("apks") or {}, await self._device_abis())
                if apk:
                    url = apk
                    informative = tr("Download the APK for this device now?", "是否立即下载适合本机的 APK？",
                                     "この端末向けの APK を今すぐダウンロードしますか？")
                    open_label = tr("Download", "下载", "ダウンロード")
            if await confirm(self.page, title, message, confirm_label=open_label, informative=informative):
                await ft.UrlLauncher().launch_url(url)

        self.page.run_task(ask)

    async def _device_abis(self) -> list[str]:
        try:
            info = await self.page.get_device_info()
            return [str(abi) for abi in (getattr(info, "supported_abis", None) or [])]
        except Exception:
            logger.debug("Device ABIs unknown", exc_info=True)
            return []

    def _on_login_changed(self, logged_in: bool) -> None:
        self.state.iwara_login_epoch += 1
        self.likes.clear()
        self.details.clear_site(hanime=False)
        self.state.logged_in = bool(logged_in)
        self.state.profile = {}
        self._profile_asked = False
        self.home.on_login_changed()
        if logged_in:
            self.page.run_task(self.load_profile)

    async def load_profile(self) -> None:
        """The account panel's avatar and name, fetched once per sign-in."""
        if not self.state.logged_in or self.state.profile or self._profile_asked:
            return
        self._profile_asked = True  # one try per sign-in (the panel asks on every render until then)
        epoch = self.state.iwara_login_epoch
        try:
            profile = await asyncio.to_thread(account.current_profile, self.manager)
        except Exception:
            logger.debug("Reading the account profile failed", exc_info=True)
            return
        if profile and self.state.logged_in and epoch == self.state.iwara_login_epoch:
            self.state.profile = profile

    def _on_history_changed(self, *_args) -> None:
        self.state.download_marks_revision += 1
        self.page.run_task(self.search.refresh_statuses)
        self.page.run_task(self.homes[self.state.provider].refresh_statuses)
        if self.state.hanime:
            self.page.run_task(self.hanime_feeds.refresh_statuses)
        else:
            self.page.run_task(self.likes.refresh_statuses)
        self.page.run_task(self.bookmarks.current.refresh_statuses)
        self.library.request_reload()

    def _on_task_finished(self, _task_id: str = "", status: str = "", *_args) -> None:
        if status == "completed":
            self.library.request_reload()

    def _reload_subscriptions(self, *_args) -> None:
        if self.subscriptions.state.loaded:
            self.page.run_task(self.subscriptions.load)

    def _on_desktop_notification(self, title: str = "", message: str = "", *_args) -> None:
        self.page.run_task(self.notices.show, str(title or ""), str(message or ""))
        self._reload_subscriptions()

    def _on_home_layout_changed(self) -> None:
        for store in self.homes.values():
            store.sync_layout()
        self.state.home_revision += 1

    def _on_language(self, _code: str) -> None:
        self._on_home_layout_changed()
        self.state.language = current_language()
        self.apply_theme()

    def _schedule_badges(self, *_args) -> None:
        self.page.run_task(self.refresh_badges)

    async def refresh_badges(self) -> None:
        if self.remote:
            await self.tasks.reload()
            self.state.active_downloads, self.state.staged_downloads = self.tasks.badges
            return
        try:
            active, staged = await asyncio.to_thread(badge_counts, download_manager)
        except Exception:
            logger.exception("Could not count downloads for the navigation badge")
            return
        self.state.active_downloads, self.state.staged_downloads = active, staged
        await self._keep_awake(active > 0)

    @property
    def caps(self):
        """What this platform can do (``platform/capabilities.py``)."""
        return capabilities(self.state.layout)

    async def offer_copied_link(self) -> None:
        """Only keep the canonical work link for de-duplication, never the raw clipboard."""
        if not self.caps.mobile:
            return
        try:
            text = str(await ft.Clipboard().get() or "")
        except Exception:
            logger.debug("Clipboard unavailable", exc_info=True)
            return
        link = clipboard_links.copied_link(text, rating=self.state.rating)
        if link is None:
            self._offered_clipboard = ""
            return
        if self._offered_clipboard == link.url:
            return
        self._offered_clipboard = link.url
        from .services.notify import notice

        notice(self.page, "info", clipboard_links.offer_title(link), link.url,
               action=clipboard_links.open_label(), on_action=lambda: self.open_link(link, from_clipboard=True),
               duration_ms=8000)

    async def _keep_awake(self, wanted: bool) -> None:
        """Phones: the app is suspended when the screen sleeps, so keep it on while downloads run (8.2)."""
        if not self.caps.keep_awake or wanted == self._awake:
            return
        self._awake = wanted
        try:
            if wanted:
                await ft.Wakelock().enable()
            else:
                await ft.Wakelock().disable()
        except Exception:  # an unsupported platform or a dev run with --platform
            logger.debug("Wakelock unavailable", exc_info=True)

    async def restore_login(self) -> None:
        if self.state.hanime:
            self.page.run_task(self.hanime_account.restore)
        if self.state.asmr:
            self.page.run_task(self.asmr_account.restore)
        if self.state.media_server:
            self.page.run_task(self.media_accounts[self.state.media_server].restore)
        try:
            await asyncio.to_thread(account.restore_login, download_manager)
        except Exception:
            logger.exception("Signing in at start-up failed")
