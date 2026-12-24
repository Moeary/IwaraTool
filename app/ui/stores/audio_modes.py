"""The audio session's modes: what its full view shows, how the queue repeats and how fast, and the player's keys."""
from __future__ import annotations

PANELS = ("cover", "lyrics", "queue", "marks")
PLAYBACK_RATES = (0.5, 0.75, 1, 1.25, 1.5, 2)  # the video player's too


class Modes:
    def key_action(self, action: str) -> bool:
        """A player shortcut while the full view is open."""
        page = self.shell.page
        if not self.state.expanded or not self.active:
            return False
        if action == "player_play_pause":
            page.run_task(self.toggle)
        elif action in ("player_seek_back", "player_seek_forward"):
            page.run_task(self.seek_by, -5000 if action == "player_seek_back" else 5000)
        elif action in ("player_volume_up", "player_volume_down"):
            self.set_volume(min(100, max(0, self.state.volume + (5 if action == "player_volume_up" else -5))))
        elif action == "player_mute":
            self.toggle_mute()
        elif action in ("player_speed_up", "player_speed_down"):
            at = PLAYBACK_RATES.index(self.state.rate) + (1 if action == "player_speed_up" else -1)
            self.set_rate(PLAYBACK_RATES[min(len(PLAYBACK_RATES) - 1, max(0, at))])
        elif action == "player_exit_fullscreen":
            self.set_expanded(False)
        else:
            return False
        return True

    def set_loop(self, mode: str) -> None:
        self.state.loop = mode if mode in ("off", "one", "all") else "off"

    def set_rate(self, rate: float) -> None:
        self.state.rate = rate if rate in PLAYBACK_RATES else 1
        self._sampled = None  # the next poll says where it is; until then the line holds

    def set_panel(self, panel: str) -> None:
        self.state.panel = panel if panel in PANELS else ""

    def show_lines(self) -> None:
        """Subtitles were chosen: the queue and the bookmarks make way for them (the cover has them under it)."""
        if self.state.panel in ("queue", "marks"):
            self.set_panel("lyrics")

    def set_expanded(self, expanded: bool) -> None:
        self.state.expanded = bool(expanded) and self.active
