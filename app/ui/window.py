"""Flet window actions for sizing, fullscreen playback, display preferences and keyboard input."""
from __future__ import annotations

from collections.abc import Callable  # noqa: F401 - annotations
from dataclasses import replace

import flet as ft

from ..config import app_config
from ..core import hanime1, providers
from ..logging_setup import get_logger
from ..presentation import preferences
from ..presentation.media import card_size
from . import layout, routes
from .platform.capabilities import platform_override
from .services.dialogs import dialog_open
from .shortcuts import NAVIGATION, event_chord
from .theme import apply_theme
from .tokens import Size

logger = get_logger(__name__)

RAIL_EXTENDED_KEY = "flet_rail_extended"
RAIL_WIDTH_KEY = "flet_rail_width"
RESIZE_SETTLE = 0.016  # one frame: dragging the window edge does not rebuild on every pixel
RESIZE_BURST_INTERVAL = 0.12  # during a stream of sizes (macOS fullscreen animation, edge drags) rebuild at most this often
FULLSCREEN_EXIT_SETTLE = 0.6  # leaving a fullscreen video: the turn back to portrait reports its size meanwhile

def platform_name(page: ft.Page) -> str:
    """The page's platform, or the one ``--platform`` asks a desktop run to behave as."""
    return platform_override() or str(page.platform.value if page.platform else "macos").lower()


class WindowActions:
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
        """The first size of a burst applies after a frame; later ones at most every ``RESIZE_BURST_INTERVAL``.

        Each layout rebuilds the whole page in Python and sends the diff, so following the
        30-odd sizes of a macOS fullscreen animation one by one made it stutter. The last
        size always applies: a later event finds the handle gone and schedules another.
        """
        if self._resize_handle is None:
            delay = max(RESIZE_SETTLE, getattr(self, "_last_layout", float("-inf")) + RESIZE_BURST_INTERVAL - self.loop.time())
            self._resize_handle = self.loop.call_later(delay, self._apply_size)

    def _apply_size(self) -> None:
        self._resize_handle = None
        if self._pending_size is None or self._video_fullscreen:
            return
        width, height = self._pending_size
        self._pending_size = None
        current = self.state.layout
        updated = self._layout(width, height)
        if current != updated:
            self._last_layout = self.loop.time()
            self.state.layout = updated
            self._sync_notice_frame()

    # ── the mini player (components/mini_player.py) ─────────────────────────

    def start_mini(self, video_id: str, title: str, site: str) -> None:
        """Keep a video playing in the corner after its page was left."""
        media = providers.media_site(video_id)
        shown = routes.parse(self.state.path)
        film = hanime1.film_key(video_id) if shown.destination == routes.DETAIL else ""
        turned = bool(film) and hanime1.film_key(shown.parts[-1]) == film  # to another version, which plays on there
        if turned or media and not self.search.source_allowed(media.provider):
            self.handoff_positions.pop(video_id, None)
            self.handoff_quality.pop(video_id, None)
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
        target = providers.media_site(video_id) or providers.for_provider(providers.IWARA, mini["site"])
        if not target.enabled() or not self.search.source_allowed(target.provider):
            self.stop_mini()
            return
        self.stop_mini(forget=False)  # its last reported position waits in handoff_positions
        if target.key != self.state.browse_site.key:
            self.set_site(target.key)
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
        if self.caps.mobile and (not on or app_config.playback_fullscreen_orientation != "auto"):
            # "auto" leaves entering to the player, which keeps a portrait video upright
            # (scripts/tools/player_android.dart); asking for landscape here undid that.
            self.page.run_task(self._allow_orientations, app_config.playback_fullscreen_orientation if on else "")

    def screen_portrait(self) -> bool:
        """The screen as it is now (the layout holds still during fullscreen, the latest size does not)."""
        width, height = self._pending_size or (self.state.layout.width, self.state.layout.height)
        return height > width

    def set_fullscreen_orientation(self, mode: str) -> None:
        """The player's rotate button or menu: remembered, and applied now when a video is fullscreen."""
        app_config.playback_fullscreen_orientation = mode
        if self.caps.mobile and self._video_fullscreen:
            self.page.run_task(self._allow_orientations, mode)  # back to "auto": the screen may turn freely

    async def _allow_orientations(self, mode: str) -> None:
        """``landscape`` / ``portrait`` lock the screen that way; anything else lets it turn freely."""
        orientations = {
            "landscape": [ft.DeviceOrientation.LANDSCAPE_LEFT, ft.DeviceOrientation.LANDSCAPE_RIGHT],
            "portrait": [ft.DeviceOrientation.PORTRAIT_UP],
        }.get(mode, [])
        try:
            await self.page.set_allowed_device_orientations(orientations)
        except Exception:
            logger.debug("Could not change the allowed orientations", exc_info=True)

    def _sync_notice_frame(self) -> None:
        from .services.notify import set_frame

        state = self.state.layout
        set_frame(self.page, width=state.usable_width, bottom_inset=Size.NAV_BAR if state.nav_mode == layout.NAV_BAR else 0)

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

    # ── global preferences (each also announced on signal_bus) ──────────────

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
        if self.typing:
            return  # the keys belong to the text
        if dialog_open(self.page):
            # Escape dismisses the dialog in Flutter. Do not also navigate the page behind it.
            return
        if self.state.destination == routes.TOOLS and self.tools.handle_key(chord):
            return
        if self.audio.key_action(self.player_keys.action_for(chord)):
            return
        action = self.shortcuts.action_for(chord)
        if chord == "Alt+Left":
            action = action or "nav_back"
        if action:
            await self.run_action(action)

    async def run_action(self, action: str) -> bool:
        """Global shortcut actions; page actions are handled by the pages (later phases)."""

        if action in NAVIGATION:
            destination = NAVIGATION[action]
            if destination in self.visible_destinations():
                self.leave_player()
                self.navigator.switch(destination)
            return True
        if action == "focus_search":
            from .components.quick_search import open_quick_search

            if not self._video_fullscreen:
                open_quick_search(self)
        elif action == "nav_back":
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
