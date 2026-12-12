"""The window's controller: state, navigation, global preferences and events.

One ``Shell`` per window, handed to components through ``ShellContext``.
Components call its methods; it writes ``AppState`` and the components that
read the changed fields re-render.  Blocking work (the core's settings and
download queries) runs with ``asyncio.to_thread``.
"""
from __future__ import annotations

from collections.abc import Callable  # noqa: F401 - annotations

import asyncio
from dataclasses import replace

import flet as ft

from ..config import app_config
from ..core import account, hanime1, site as sites
from ..core.download.manager import download_manager
from ..core.remote import connection as nas
from ..core.playback import video_player
from ..i18n import current_language, tr
from ..logging_setup import get_logger
from ..presentation import clipboard_links, preferences
from ..presentation.media import card_size
from ..presentation.updates import apk_for, release_offer
from ..presentation.downloads.task_statuses import badge_counts
from . import layout, routes
from .navigation import ShellNavigator
from .services.system_notices import SystemNotices
from .platform.capabilities import MOBILE_PLATFORMS, Capabilities, capabilities, current_host, platform_override
from .services.dialogs import confirm
from .services.downloads import DownloadService
from .services.events import EventBridge
from .services.images import ImageService
from .shortcuts import ShortcutMap, event_chord
from .stores.app_state import AppState
from .stores.detail import DetailStore
from .stores.library import LibraryStore
from .stores.repair import RepairStore
from .stores.rules import RulesStore
from .stores.tools import ToolsStore
from .stores.subscriptions import SubscriptionStore
from .stores.home import HomeStore
from .stores.search import SearchStore
from .stores.collection import CollectionStore
from .stores.hanime import HanimeSession
from .stores.tasks import TaskStore
from .theme import apply_theme
from .tokens import Size

logger = get_logger(__name__)

RAIL_EXTENDED_KEY = "flet_rail_extended"
RAIL_WIDTH_KEY = "flet_rail_width"
RESIZE_SETTLE = 0.016  # one frame: dragging the window edge does not rebuild on every pixel
FULLSCREEN_EXIT_SETTLE = 0.6  # leaving a fullscreen video: the turn back to portrait reports its size meanwhile

_NAV_SHORTCUTS = {
    "nav_home": routes.HOME,
    "nav_subscriptions": routes.SUBSCRIPTIONS,
    "nav_search": routes.SEARCH,
    "nav_download": routes.DOWNLOADS,
    "nav_history": routes.LIBRARY,
    "nav_rules": routes.RULES,
    "nav_repair": routes.REPAIR,
    "nav_tools": routes.TOOLS,
    "nav_settings": routes.SETTINGS,
    "open_settings": routes.SETTINGS,
}


def platform_name(page: ft.Page) -> str:
    """The page's platform, or the one ``--platform`` asks a desktop run to behave as."""
    return platform_override() or str(page.platform.value if page.platform else "macos").lower()


class Shell:
    def __init__(self, page: ft.Page, *, start: str | None = None, theme_override: str = ""):
        self.page = page
        self.loop = asyncio.get_running_loop()
        self.theme_override = theme_override  # dev/screenshot runs: not saved
        desktop = platform_name(page) not in MOBILE_PLATFORMS
        video_player.set_external_available(Capabilities(platform_name(page), current_host()).external_player)
        first = start or routes.startup_destination(app_config.startup_page, desktop=desktop)
        if not routes.allowed(first, desktop=desktop):
            first = routes.HOME  # --route /repair on a phone
        browsing_hanime = (SearchStore.hanime_available() and
                           app_config.get_ui_value("browse_source", app_config.search_default_source) == hanime1.SOURCE)
        if first in (routes.CATEGORIES, routes.SUBSCRIPTIONS):
            first = routes.CATEGORIES if browsing_hanime else routes.SUBSCRIPTIONS
        self.state = AppState(
            layout=self._layout(page.width or 1280, page.height or 800),
            destination=first,
            path=routes.route(first),
            language=current_language(),
            theme_mode=theme_override or preferences.normalize_theme_mode(app_config.theme_mode),
            rating=preferences.current_rating(),
            site=preferences.current_site(),
            hanime=browsing_hanime,
            logged_in=account.is_logged_in(download_manager),
            cover_size=card_size.saved_card_width(),
            nas=nas.backend().url if nas.backend() else "",
        )
        self.navigator = ShellNavigator(self._on_navigated, start=first)
        self.bridge = EventBridge(self.loop)
        self.events = self.bridge.group()
        self.shortcuts = ShortcutMap()
        self.manager = download_manager
        # Settings records a new shortcut: the next key press goes here instead of running an action.
        self.key_capture: Callable[[str, str], None] | None = None
        # Where a video was when one player handed it to another (video page ⇄ mini player), in ms.
        self.handoff_positions: dict[str, int] = {}
        # The stream quality the user picked for that video, so the other player keeps it.
        self.handoff_quality: dict[str, str] = {}
        # Downloads and the library: this device's manager, or the NAS's (core/remote) when connected.
        downloads_manager = nas.active() or download_manager
        self.downloads = DownloadService(self, downloads_manager)
        self.tasks = TaskStore(downloads_manager)
        self.images = ImageService(download_manager)
        self.search = SearchStore(self, download_manager, start_hanime=browsing_hanime)
        self.hanime_home = SearchStore(self, download_manager, hanime_home=True)
        self.likes = CollectionStore(self, download_manager)
        self.hanime_collection = CollectionStore(self, download_manager)
        self.hanime_account = HanimeSession(self)
        self.home = HomeStore(self, download_manager)
        self.details = DetailStore(self, download_manager)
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

    # ── layout ───────────────────────────────────────────────────────────────

    def _layout(self, width: float, height: float) -> layout.LayoutState:
        extended = app_config.get_ui_flag(RAIL_EXTENDED_KEY, True)
        try:
            dragged = float(app_config.get_ui_value(RAIL_WIDTH_KEY, 0) or 0)
        except (TypeError, ValueError):
            dragged = 0.0
        padding = self.page.media.padding
        insets = layout.Insets(padding.left, padding.top, padding.right, padding.bottom)
        return layout.LayoutState(width, height, platform_name(self.page), safe_insets=insets,
                                  rail_extended_preference=extended,
                                  rail_width_preference=layout.clamp_rail_width(dragged) if dragged else 0)

    def on_resize(self, event: ft.PageResizeEvent) -> None:
        self._pending_size = (event.width, event.height)
        self._schedule_layout()

    def on_media_change(self, _event) -> None:
        if self._pending_size is None:
            current = self.state.layout
            self._pending_size = (current.width, current.height)
        self._schedule_layout()

    def _schedule_layout(self) -> None:
        if self._resize_handle is None:
            self._resize_handle = self.loop.call_later(RESIZE_SETTLE, self._apply_size)

    def _apply_size(self) -> None:
        self._resize_handle = None
        if self._pending_size is None or self._video_fullscreen:
            return
        width, height = self._pending_size
        self._pending_size = None
        current = self.state.layout
        updated = self._layout(width, height)
        if current != updated:
            self.state.layout = updated
            self._sync_notice_frame()

    # ── the mini player (components/mini_player.py) ─────────────────────────

    def start_mini(self, video_id: str, title: str, site: str) -> None:
        """Keep a video playing in the corner after its page was left."""
        if hanime1.native_id(video_id) and not self.search.hanime_available():
            return
        if video_id:
            self.state.mini = {"video_id": video_id, "title": title, "site": site}

    def stop_mini(self, *, forget: bool = True) -> None:
        mini = self.state.mini
        if not mini:
            return
        if forget:
            self.handoff_positions.pop(mini.get("video_id", ""), None)
            self.handoff_quality.pop(mini.get("video_id", ""), None)
        self.state.mini = {}

    def expand_mini(self) -> None:
        """Back to the mini player's video page, playing on from where it is."""
        mini = self.state.mini
        if not mini:
            return
        video_id = mini["video_id"]
        self.stop_mini(forget=False)  # its last reported position waits in handoff_positions
        self.details.model("video", video_id).state.playing = True
        self.open(routes.route(routes.DETAIL, "video", video_id))

    def set_video_fullscreen(self, on: bool) -> None:
        """A video entered or left fullscreen.

        Fullscreen turns a phone to landscape and hides the system bars; a new
        layout for that size would rebuild the page under the player, which
        drops the video out of fullscreen.  The size is applied on the way out.
        """
        if on == self._video_fullscreen:
            return
        self._video_fullscreen = on
        if on:
            if self._resize_handle is not None:
                self._resize_handle.cancel()
                self._resize_handle = None
        else:
            self._video_fullscreen_ended = self.loop.time()
            if self._pending_size is not None:
                # The size seen so far may still be the fullscreen one: give the turn
                # back and the system bars time to report the size after the exit.
                if self._resize_handle is not None:
                    self._resize_handle.cancel()
                self._resize_handle = self.loop.call_later(FULLSCREEN_EXIT_SETTLE, self._apply_size)
        if self.caps.mobile:
            self.page.run_task(self._allow_orientations, on)

    async def _allow_orientations(self, landscape: bool) -> None:
        orientations = [ft.DeviceOrientation.LANDSCAPE_LEFT, ft.DeviceOrientation.LANDSCAPE_RIGHT] if landscape else []
        try:
            await self.page.set_allowed_device_orientations(orientations)
        except Exception:
            logger.debug("Could not change the allowed orientations", exc_info=True)

    def _sync_notice_frame(self) -> None:
        from .services.notify import set_frame

        state = self.state.layout
        set_frame(self.page, width=state.width, bottom_inset=Size.NAV_BAR if state.nav_mode == layout.NAV_BAR else 0)

    def drag_rail(self, dx: float) -> None:
        """The rail's edge moved: wider shows the wide rail at that width, narrow the labelled rail."""
        state = self.state.layout
        reach = (self._rail_reach if self._rail_reach is not None else state.nav_width) + dx
        self._rail_reach = reach
        if reach < layout.RAIL_COLLAPSE_BELOW:
            changed = replace(state, rail_extended_preference=False)
        else:
            changed = replace(state, rail_extended_preference=True, rail_width_preference=layout.clamp_rail_width(reach))
        if changed != state:
            self.state.layout = changed

    def end_rail_drag(self) -> None:
        self._rail_reach = None
        state = self.state.layout
        app_config.set_ui_value(RAIL_EXTENDED_KEY, state.rail_extended_preference)
        if state.rail_width_preference:
            app_config.set_ui_value(RAIL_WIDTH_KEY, int(state.rail_width_preference))

    def toggle_rail(self) -> None:
        extended = not self.state.layout.rail_extended_preference
        app_config.set_ui_value(RAIL_EXTENDED_KEY, extended)
        self.state.layout = self._layout(self.state.layout.width, self.state.layout.height)

    # ── navigation ───────────────────────────────────────────────────────────

    def _on_navigated(self, destination: str, path: str) -> None:
        if destination not in routes.ALL_PRIMARY and self.state.destination in routes.ALL_PRIMARY:
            self._return_to = self.state.destination
        self.state.destination = destination
        self.state.path = path
        self.state.can_back = self.navigator.can_go_back()
        self.state.account_open = False
        self.state.drawer_open = False

    def select(self, destination: str) -> None:
        """A navigation item was clicked: switch, or return to the top when already there."""
        if destination in (routes.SUBSCRIPTIONS, routes.CATEGORIES):
            destination = routes.CATEGORIES if self.state.hanime else routes.SUBSCRIPTIONS
        if not routes.allowed(destination, desktop=self.caps.desktop):
            return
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

    def open(self, path: str) -> None:
        destination = routes.parse(path).destination
        if ((destination == routes.CATEGORIES and not self.state.hanime)
                or (destination == routes.SUBSCRIPTIONS and self.state.hanime)):
            return
        if not routes.allowed(path, desktop=self.caps.desktop):
            return  # a link to a desktop-only page (repair, tools) on a phone
        self.navigator.open(path)

    def back(self) -> bool:
        if self.state.account_open:
            self.state.account_open = False
            return True
        if self.state.drawer_open:
            self.state.drawer_open = False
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
        return self.state.layout.nav_mode == layout.NAV_BAR and self.state.destination not in routes.ALL_PRIMARY

    def visible_destinations(self) -> tuple[str, ...]:
        return routes.available(routes.primary(self.state.hanime) + routes.SECONDARY, desktop=self.state.layout.is_desktop)

    # ── global preferences (each also announced on signal_bus) ──────────────

    def set_rating(self, rating: str) -> None:
        self.state.rating = preferences.set_rating(rating)
        if self.state.hanime:
            self.set_site(self.state.site)

    def cycle_rating(self) -> None:
        self.state.rating = preferences.cycle_rating()
        if self.state.hanime:
            self.set_site(self.state.site)

    def browsing_changed(self, hanime: bool) -> None:
        """Search, history, creator links and the site picker share one browsing context."""
        if self.state.hanime == hanime:
            return
        self.state.hanime = hanime
        app_config.set_ui_value("browse_source", hanime1.SOURCE if hanime else "iwara")
        if self._return_to in routes.BROWSING:
            self._return_to = routes.HOME
        self.navigator.reset_browsing()
        if hanime:
            self.page.run_task(self.hanime_account.restore)

    async def choose_site(self, key: str) -> None:
        """Offer the opt-in at the point of use. Never turn off SFW to switch sites."""
        if key == hanime1.SOURCE:
            if not hanime1.available() or preferences.current_rating() == "general":
                return
            if not hanime1.enabled():
                if not await confirm(
                    self.page, tr("Enable Hanime1?", "启用 Hanime1？", "Hanime1 を有効にしますか？"),
                    tr("Hanime1 is for adults only. Its public pages use a separate session.",
                       "Hanime1 仅限成年人。浏览公开内容时使用独立会话，不共享 Iwara 登录信息。",
                       "Hanime1 は成人向けです。公開ページの閲覧に Iwara のログイン情報は使いません。"),
                    confirm_label=tr("Enable and open", "启用并进入", "有効にして開く"),
                ):
                    return
                app_config.hanime1_enabled = True
        self.set_site(key)

    def disable_hanime(self) -> None:
        if hanime1.native_id(self.state.mini.get("video_id", "")):
            self.stop_mini()
        self.details.clear_site(hanime=True)
        self.search.disable_hanime()
        self.hanime_home.disable_hanime()
        self.hanime_account.close()
        app_config.set_ui_value("browse_source", "iwara")

    def set_site(self, key: str) -> None:
        if key == hanime1.SOURCE:
            if not self.search.hanime_available():
                return
            if not self.state.hanime:
                self.search.set_source(key, auto=self.state.destination == routes.SEARCH)
        elif key in sites.SITES:
            if self.state.hanime:
                self.search.set_source(self.search.iwara_source, auto=self.state.destination == routes.SEARCH)
            preferences.set_site(key)
            self.state.site = preferences.current_site()
        self.state.drawer_open = False
        self.state.account_open = False

    def toggle_site(self) -> None:
        if self.state.hanime:
            self.set_site(sites.SITE_TV)
        elif self.state.site == sites.SITE_AI and self.search.hanime_available():
            self.set_site(hanime1.SOURCE)
        else:
            self.set_site(sites.other(self.state.site))

    def set_language(self, language: str) -> None:
        preferences.set_language(language)  # language_changed re-themes and re-renders

    def set_theme_mode(self, mode: str) -> None:
        self.theme_override = ""
        self.state.theme_mode = preferences.set_theme_mode(mode)
        self.apply_theme()

    def set_cover_size(self, width: float, *, save: bool = True) -> None:
        """Every grid follows one cover width; a slider drag saves only when released."""
        width = card_size.clamp_card_width(round(width))
        self.state.cover_size = width
        if save:
            card_size.save_card_width(width)

    def toggle_theme(self) -> None:
        from .theme import resolve_mode

        self.set_theme_mode("light" if resolve_mode(self.page) == "dark" else "dark")

    def apply_theme(self) -> None:
        apply_theme(
            self.page,
            theme_mode=self.state.theme_mode,
            language=self.state.language,
            user_font=str(app_config.ui_font_family or ""),
        )
        self.sync_window_brightness()
        self.page.update()

    def sync_window_brightness(self) -> None:
        """The native title bar and window frame follow the app's theme, not only the system's.

        Without this the macOS title bar (and the Windows caption) stays light in
        the app's dark mode and the other way round.  ``auto`` follows the
        system, so it is set again when the system switches.
        """
        if not self.caps.window:
            return
        from .theme import resolve_mode

        self.page.window.brightness = ft.Brightness.DARK if resolve_mode(self.page) == "dark" else ft.Brightness.LIGHT

    def _on_platform_brightness(self, _e=None) -> None:
        self.sync_window_brightness()
        self.page.update()

    def open_account(self) -> None:
        self.state.account_open = True

    def close_account(self) -> None:
        self.state.account_open = False

    def open_drawer(self) -> None:
        self.state.drawer_open = True

    def close_drawer(self) -> None:
        self.state.drawer_open = False

    # ── events from the core ─────────────────────────────────────────────────

    def connect(self) -> None:
        self.page.on_platform_brightness_change = self._on_platform_brightness
        self.events.on("language_changed", self._on_language)
        self.events.on("font_changed", lambda: self.apply_theme())
        self.events.on("content_rating_changed", self._on_rating_changed)
        self.events.on("site_changed", self._on_site_changed)
        self.events.on("history_changed", self._on_history_changed, coalesce=lambda *_a: "history")
        self.events.on("login_state_changed", self._on_login_changed)
        self.events.on("shortcuts_changed", self.shortcuts.refresh)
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
        self.page.run_task(self._watch_remote)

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
        await self.search.refresh_statuses()
        await self.likes.refresh_statuses()
        if self.state.hanime:
            await self.hanime_home.refresh_statuses()
            await self.hanime_collection.refresh_statuses()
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
        self.likes.clear()
        self.hanime_account.close()
        self.details.close()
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

    def _on_rating_changed(self, _rating: str) -> None:
        self.state.rating = preferences.current_rating()
        if self.state.rating == "general":
            self.disable_hanime()
        self.page.run_task(self.search.rerun)
        self.home.set_rating(self.state.rating)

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

    def _on_site_changed(self, _key: str) -> None:
        self.state.site = preferences.current_site()
        self.page.run_task(self.search.rerun)
        self.page.run_task(self.home.reload_all)  # the rows' cache keys include the site
        self._reload_subscriptions()

    def _on_history_changed(self, *_args) -> None:
        self.page.run_task(self.search.refresh_statuses)
        if self.state.hanime:
            self.page.run_task(self.hanime_home.refresh_statuses)
            self.page.run_task(self.hanime_collection.refresh_statuses)
        else:
            self.page.run_task(self.likes.refresh_statuses)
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

    def _on_language(self, _code: str) -> None:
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
        """Phones, back in the foreground: offer a newly copied Iwara link (no share intents in Flet)."""
        if not self.caps.mobile:
            return
        try:
            text = str(await ft.Clipboard().get() or "")
        except Exception:
            logger.debug("Clipboard unavailable", exc_info=True)
            return
        if not text or text == self._offered_clipboard:
            return
        self._offered_clipboard = text  # offer each copy once
        link = clipboard_links.copied_link(text)
        if link is None:
            return
        target = (routes.route(routes.AUTHOR, link.key) if link.kind == "profile"
                  else routes.route(routes.DETAIL, link.kind, link.key))
        from .services.notify import notice

        notice(self.page, "info", clipboard_links.offer_title(link), link.url,
               action=clipboard_links.open_label(), on_action=lambda: self.open(target), duration_ms=8000)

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
        try:
            await asyncio.to_thread(account.restore_login, download_manager)
        except Exception:
            logger.exception("Signing in at start-up failed")

    # ── keyboard ─────────────────────────────────────────────────────────────

    async def on_keyboard(self, event: ft.KeyboardEvent) -> None:
        if not self.state.layout.is_desktop:
            return
        chord = event_chord(event.key, shift=event.shift, ctrl=event.ctrl, alt=event.alt, meta=event.meta)
        # Flutter's player also receives Escape. Its exit event can arrive before the key event.
        if chord == "Esc" and (self._video_fullscreen
                               or self.loop.time() - self._video_fullscreen_ended < FULLSCREEN_EXIT_SETTLE):
            return
        if self.key_capture is not None:
            self.key_capture(chord, str(event.key or ""))
            return
        if self.state.destination == routes.TOOLS and self.tools.handle_key(chord):
            return
        action = self.shortcuts.action_for(chord)
        if chord == "Alt+Left":
            action = action or "nav_back"
        if action:
            await self.run_action(action)

    async def run_action(self, action: str) -> bool:
        """Global shortcut actions; page actions are handled by the pages (later phases)."""

        if action in _NAV_SHORTCUTS:
            destination = _NAV_SHORTCUTS[action]
            if destination == routes.SUBSCRIPTIONS and self.state.hanime:
                destination = routes.CATEGORIES
            if destination in self.visible_destinations():
                self.navigator.switch(destination)
            return True
        if action == "nav_back":
            self.back()
        elif action == "nav_next":
            self.cycle_destination(1)
        elif action == "nav_prev":
            self.cycle_destination(-1)
        elif action == "rating_cycle":
            self.cycle_rating()
        elif action in ("card_size_up", "card_size_down"):
            self.set_cover_size(card_size.stepped_card_width(self.state.cover_size, 1 if action == "card_size_up" else -1))
        elif action == "card_size_reset":
            self.set_cover_size(card_size.CARD_WIDTH_DEFAULT)
        elif action == "toggle_site":
            self.toggle_site()
        elif action == "toggle_theme":
            self.toggle_theme()
        elif action == "toggle_fullscreen":
            self.page.window.full_screen = not self.page.window.full_screen
            self.page.update()
        elif action == "minimize_window":
            from .lifecycle import hiding_window, pause_unless_background

            hiding_window()
            self.page.run_task(pause_unless_background)  # macOS reports no MINIMIZE for the app's own request
            self.page.window.minimized = True
            self.page.update()
        elif action in ("close_window", "quit_app"):
            from .lifecycle import desktop_window, shutdown

            if not desktop_window(self.page):
                return False  # a browser tab: the server's services serve every tab and paired device
            await shutdown(self.page)
        else:
            return False
        return True
