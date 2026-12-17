"""Tell a Jellyfin / Emby server how far the built-in player got (its "continue watching" and
watched state follow), and change an item's favorite and watched marks."""
from __future__ import annotations

import asyncio
import time

from ...core import mediaserver
from ...core.mediaserver import playback
from ...core.mediaserver.models import TICKS, Item
from ...logging_setup import get_logger

logger = get_logger(__name__)

PROGRESS_SECONDS = 10


class PlaybackReporter:
    """One play of one item: started on the first position, progress every few seconds, stopped once."""

    def __init__(self, shell, item: Item):
        self.shell = shell
        self.item = item
        self.position_ms = 0
        self.started = False
        self.stopped = False
        self._sent_at = 0.0

    @property
    def session(self):
        return self.shell.media_accounts[self.item.kind]

    async def _send(self, function, *args) -> None:
        try:
            await asyncio.to_thread(function, self.item, *args)
        except mediaserver.SignInRequired:
            self.session.expired()
        except Exception:
            logger.debug("A %s playback report failed", self.item.kind, exc_info=True)

    def position(self, position_ms: int) -> None:
        """The player's position (about once a second)."""
        if self.stopped:
            return
        self.position_ms = max(0, int(position_ms or 0))
        now = time.monotonic()
        if not self.started:
            self.started, self._sent_at = True, now
            self.shell.page.run_task(self._send, playback.report_start, self.position_ms)
        elif now - self._sent_at >= PROGRESS_SECONDS:
            self._sent_at = now
            self.shell.page.run_task(self._send, playback.report_progress, self.position_ms)

    def stop(self, *, ended: bool = False) -> None:
        """The player closed, the page was left, or the item played to its end (marked watched)."""
        if self.stopped or not self.started:
            return
        self.stopped = True
        position = self.item.runtime_ticks // (TICKS // 1000) if ended and self.item.runtime_ticks else self.position_ms
        self.shell.page.run_task(self._send, playback.report_stop, position)
        home = getattr(self.shell, "media_homes", {}).get(self.item.kind)
        if home is not None:
            home.stale()


class MediaReports:
    """The window's reports, one per media server item playing, whichever player plays it (the video
    page's, then the corner one): started on its first position, stopped when the last player lets go."""

    def __init__(self, shell):
        self.shell = shell
        self._reporters: dict[str, PlaybackReporter] = {}
        self._loading: set[str] = set()
        self._items: dict[str, Item] = {}

    def register(self, item: Item) -> None:
        """The item a page is about to play (saves looking it up on the first position)."""
        self._items[item.key] = item

    def position(self, key: str, position_ms: int) -> None:
        if not mediaserver.kind_of(key):
            return
        reporter = self._reporters.get(key)
        if reporter is None:
            item = self._items.get(key)
            if item is None:
                if key not in self._loading:
                    self._loading.add(key)
                    self.shell.page.run_task(self._load, key)
                return
            reporter = self._reporters[key] = PlaybackReporter(self.shell, item)
        reporter.position(position_ms)

    async def _load(self, key: str) -> None:
        from ...core.mediaserver import browse

        kind, ident = mediaserver.parse_key(key)
        try:
            self._items[key] = await asyncio.to_thread(browse.item, kind, ident)
        except Exception:
            logger.debug("No item to report playback of %s", key, exc_info=True)
        finally:
            self._loading.discard(key)

    def stop(self, key: str, *, ended: bool = False) -> None:
        reporter = self._reporters.pop(key, None)
        if reporter is not None:
            reporter.stop(ended=ended)

    def close(self) -> None:
        for key in list(self._reporters):
            self.stop(key)


async def set_mark(shell, item: Item, what: str, on: bool) -> bool:
    """Favorite (``what="favorite"``) or watched (``"played"``) on the server; False when it failed."""
    function = playback.set_favorite if what == "favorite" else playback.set_played
    try:
        await shell.media_accounts[item.kind].call(function, item.key, on)
    except Exception as exc:
        from ...i18n import tr
        from ..services.notify import notice

        if not isinstance(exc, mediaserver.MediaServerError):
            logger.warning("Marking a %s item failed (%s)", item.kind, type(exc).__name__)
        notice(shell.page, "error", tr("Could not change the mark", "标记未能更改", "マークを変更できません"),
               str(exc) if isinstance(exc, mediaserver.MediaServerError) else "")
        return False
    home = getattr(shell, "media_homes", {}).get(item.kind)
    if home is not None:
        home.stale()
    return True
