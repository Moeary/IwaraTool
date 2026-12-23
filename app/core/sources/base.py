"""What a source answers for (every method has the plain answer; a source overrides what differs)."""
from __future__ import annotations

from typing import Any, Callable

from ...i18n import tr
from ..source_error import SourceError


class MediaSource:
    """A source's answers for the shared queue, history, player and file tools."""

    key = ""
    label = ""
    # Signed or short-lived links: never persisted, resolved again after a restart.
    transient_links = True
    stable_covers = False  # cover addresses that outlive the session (kept with saved tasks)
    keeps_cover = False  # save the cover even when the rule leaves covers off (one per work folder)
    always_recorded = False  # a rule that keeps downloads out of history still records these
    native_only = False  # never handed to aria2 on this machine (a remote download still uses the host's)
    local_only = False  # always downloaded here, also with a remote aria2 (it could not sign in)
    # Iwara-style NFO next to each file; filename-template paths; quality upgrades.
    writes_nfo = True
    upgradeable = True
    # Rule filters (likes, tags, …) apply; sources whose files are parts of a work skip them.
    rule_filters = True

    def owns(self, key: object) -> bool:
        raise NotImplementedError

    def enabled(self) -> bool:
        raise NotImplementedError

    def disabled_message(self) -> str:
        raise NotImplementedError

    def refusal(self) -> str:
        """Why nothing of this source can be downloaded now; ``""`` when it can."""
        return "" if self.enabled() else self.disabled_message()

    # Links ----------------------------------------------------------------
    def is_link(self, url: str) -> bool:
        return False

    def key_from_link(self, url: str) -> str:
        return ""

    def invalid_link(self) -> str:
        return ""

    def canonical_url(self, key: str) -> str:
        return ""

    def referer(self, key: str) -> str:
        return ""

    # Download -------------------------------------------------------------
    def download_quality(self) -> str:
        return "Source"

    def stream_quality(self) -> str:
        return "Source"

    def metadata(self, key: str) -> dict[str, Any]:
        """Stable, Iwara-shaped fields for rules, history, repair and NFO (raises ``SourceError``)."""
        raise NotImplementedError

    def task_info(self, task) -> dict[str, Any]:
        """Metadata for a queued task; may refresh ``task.url`` and ``task.thumbnail_url``."""
        return self.metadata(task.video_id)

    def resolve(self, task, preferred: str) -> tuple[str, str]:
        """``(file url, quality)`` for a task; may set ``task.file_id`` (raises ``SourceError``)."""
        raise NotImplementedError

    def check_available(self, key: str) -> None:
        """Raise ``SourceError`` when no file could be downloaded now (diagnosis)."""

    def expand(self, item: dict[str, Any]) -> list[dict[str, Any]] | None:
        """The items a queued key stands for (a whole work → its files), or None to queue it as it is.
        Blocking; raises ``SourceError``."""
        return None

    def output_path(self, task, meta: dict[str, Any], quality: str) -> str:
        """A path relative to the download folder, or ``""`` to follow the rule's filename template."""
        return ""

    def preview_path(self, video: dict[str, Any]) -> str:
        """Where an item of the waiting list would land, from its own fields; ``""`` for the template."""
        return ""

    def file_headers(self, key: str) -> dict[str, str]:
        return {}

    def open_file(self, task, headers: dict[str, str], proxies):
        raise NotImplementedError

    def open_cover(self, key: str, url: str, proxies):
        raise NotImplementedError

    def cover_url(self, task) -> str:
        """A trusted cover address for a finished task, or ``""``."""
        return ""

    def cover_path(self, task) -> str:
        """Where a finished file's cover goes; ``""`` for beside the file with ``.jpg``."""
        return ""

    def preview_cover(self, raw: Any) -> str:
        """A trusted cover address from a waiting-list item's stored fields, or ``""``."""
        return ""

    def after_download(self, task) -> None:
        """Write the source's own sidecar files once a local file is complete."""

    def handoff_url(self, url: str) -> str:
        """The address to give an aria2 on another host (it fetches on its own)."""
        return url

    def cover_session(self, key: str):
        """An object with ``get(url, timeout=…)`` for the shared image cache."""
        return None

    def trusted_media_url(self, url: str) -> str:
        """``url`` when it points at this source's own media host, else ``""``."""
        return ""

    # Playback -------------------------------------------------------------
    def stream(self, key: str, quality: str) -> tuple[str, str, str, tuple[str, ...]]:
        """``(url, quality, title, offered qualities)`` for the player (raises ``SourceError``)."""
        raise NotImplementedError

    def stream_fetch(self, key: str) -> Callable | None:
        """A ``fetch(url, headers=…, proxies=…)`` for the loopback proxy, or None for a plain GET."""
        return None

    def subtitles(self, key: str) -> list[tuple[str, str]]:
        """``(id, label)`` of the subtitles the player may load for ``key`` (blocking; none by default)."""
        return []

    def stream_closed(self, key: str, url: str) -> None:
        """The player let go of a stream ``stream`` gave (blocking, on a worker thread)."""

    def subtitle_text(self, key: str, ident: str) -> str:
        """One of ``subtitles``' as subtitle text (blocking; raises ``SourceError``)."""
        raise SourceError(tr("No subtitles", "没有字幕", "字幕はありません"))
