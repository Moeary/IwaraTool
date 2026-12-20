"""Tell a Jellyfin / Emby server how far the built-in player got (its "continue watching" and
watched state follow), and change an item's favorite and watched marks."""
from __future__ import annotations

import asyncio
import time

from ...core import mediaserver
from ...core.mediaserver import client, playback
from ...core.mediaserver.models import TICKS, Item
from ...logging_setup import get_logger

logger = get_logger(__name__)

PROGRESS_SECONDS = 10
_NOW = object()  # "the account signed in now" (None is a play begun signed out: never reported)


class PlaybackReporter:
    """One play of one item: started on the first position, progress every few seconds, stopped once."""

    def __init__(self, shell, item: Item, account=_NOW):
        """``account``: the one signed in when the play began (default: the one now)."""
        self.shell = shell
        self.item = item
        self.position_ms = 0
        self.started = False
        self.stopped = False
        self.paused = False
        self._sent_at = 0.0
        # The account it plays under: once that changes (signed out, another account, in any window),
        # nothing more is reported, so another account's watched state is never written.
        self.epoch = self.session.state.epoch
        self.account = client.account(item.kind) if account is _NOW else account

    @property
    def session(self):
        return self.shell.media_accounts[self.item.kind]

    @property
    def current(self) -> bool:
        return (self.account is not None and self.session.state.epoch == self.epoch
                and client.account(self.item.kind) is self.account)

    async def _send(self, function, *args) -> None:
        if not self.current:
            self.stopped = True
            return
        try:
            # (bound to the account: the core sends nothing once another one is in use)
            await asyncio.to_thread(function, self.item, *args, signed=self.account)
        except mediaserver.SignInRequired:
            self.session.expired()
        except Exception:
            logger.debug("A %s playback report failed", self.item.kind, exc_info=True)

    def position(self, position_ms: int, playing: bool = True) -> None:
        """The player's position (about once a second) and whether it is playing or paused."""
        if self.stopped:
            return
        if not self.current:
            self.stopped = True
            return
        self.position_ms = max(0, int(position_ms or 0))
        now = time.monotonic()
        if not self.started:
            if not playing:
                return  # starts with the play itself
            self.started, self._sent_at = True, now
            self.shell.page.run_task(self._send, playback.report_start, self.position_ms)
        elif now - self._sent_at >= PROGRESS_SECONDS or self.paused == playing:
            self._sent_at, self.paused = now, not playing
            self.shell.page.run_task(self._send, playback.report_progress, self.position_ms, not playing)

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
        self._loading: dict[str, object] = {}  # key → the account its play began under, while looked up
        self._lookups: dict[str, int] = {}  # key → the lookup still wanted (a stop drops it)
        self._items: dict[str, tuple[Item, object]] = {}  # key → (item, the account its play began under)

    def register(self, item: Item) -> None:
        """The item a page is about to play (saves looking it up on the first position), under the
        account signed in now."""
        self._items[item.key] = (item, client.account(item.kind))

    def position(self, key: str, position_ms: int, playing: bool = True) -> None:
        if not mediaserver.kind_of(key):
            return
        reporter = self._reporters.get(key)
        if reporter is None:
            if not playing:
                return  # paused or played to its end: no new play until it plays again
            known = self._items.get(key)
            if known is None:
                if self._lookups.get(key, 0) <= 0:
                    # The play began now: its account is kept for a retried lookup too, until it stops.
                    account = self._loading.setdefault(key, client.account(mediaserver.kind_of(key)))
                    serial = self._lookups[key] = abs(self._lookups.get(key, 0)) + 1
                    self.shell.page.run_task(self._load, key, account, serial)
                return
            reporter = self._reporters[key] = PlaybackReporter(self.shell, *known)
        reporter.position(position_ms, playing)

    async def _load(self, key: str, account, serial: int) -> None:
        from ...core.mediaserver import browse

        kind, ident = mediaserver.parse_key(key)
        try:
            found = await asyncio.to_thread(browse.item, kind, ident)
        except Exception:
            found = None
            logger.debug("No item to report playback of %s", key, exc_info=True)
        if self._lookups.get(key) != serial:
            return  # the play stopped meanwhile
        self._lookups[key] = -serial  # done: the next position uses it, or looks it up again
        if found is not None:
            self._items[key] = (found, account)

    def stop(self, key: str, *, ended: bool = False) -> None:
        reporter = self._reporters.pop(key, None)
        # A later play is registered (or looked up) again, under the account signed in then.
        self._items.pop(key, None)
        self._loading.pop(key, None)
        self._lookups[key] = -abs(self._lookups.get(key, 0)) - 1  # a lookup still running is dropped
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
