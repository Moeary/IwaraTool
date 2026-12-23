"""The audio session's volume, shared with the video players."""
from __future__ import annotations

import time

VOLUME_SETTLE = 1.0  # seconds after a change here in which the player still reports the steps before it


class VolumeControls:
    def set_volume(self, level: float, *, keep: bool = True) -> None:
        """The queue's volume (0–100); the next video starts at it too.  ``keep``: remember it (not each
        step of a drag)."""
        from ..components.player import _keep_volume, _volume_changed

        self._volume_set = time.monotonic()
        _volume_changed(self.shell.page, level)
        self._sync_volume()
        if keep:
            _keep_volume(self.shell.page)

    def toggle_mute(self) -> None:
        if self.state.volume > 0:
            self._loud = self.state.volume
            self.set_volume(0)
        else:
            self.set_volume(self._loud or 100)

    def volume_reported(self, level) -> None:
        """The player's own report: right after a change here it still names the steps of the drag."""
        from ..components.player import _volume_changed

        if time.monotonic() - self._volume_set > VOLUME_SETTLE:
            _volume_changed(self.shell.page, level)
            self._sync_volume()

    def _sync_volume(self) -> None:
        """A video changed the volume meanwhile: they share it."""
        from ..components.player import _start_volume

        level = round(_start_volume(self.shell.page), 1)
        if level != self.state.volume:
            self.state.volume = level
