"""The sites whose items are works of many tracks (ASMR.one or a Kikoeru server, and DLsite Play).

The audio player, a work's page, its file previews and Home ask the same questions of each; a work's key
says which one answers.  Everything that reads the site is blocking.
"""
from __future__ import annotations

from . import asmr, dlsite
from .asmr.lyrics import Line
from .asmr.models import Node, Work


class WorkSite:
    """ASMR.one's answers; DLsite Play overrides what differs."""

    key = asmr.SOURCE
    downloads = True  # its files can be downloaded, so a copy may be here or on the paired NAS

    @property
    def label(self) -> str:
        return asmr.site_name()

    def enabled(self) -> bool:
        return asmr.enabled()

    def disabled_message(self) -> str:
        return asmr.disabled_message()

    def invalid_link(self) -> str:
        return asmr.invalid_link()

    def parse(self, key: str) -> tuple:
        """``(work id, file id)`` of one of its keys; both empty for any other."""
        return asmr.parse_key(key) if asmr.native_id(key) else ("", "")

    def work_key(self, work_id) -> str:
        return asmr.work_key(work_id)

    def page_url(self, key: str) -> str:
        return asmr.watch_url(key)

    def store_url(self, work: Work) -> str:
        """The product's page in DLsite's store."""
        return asmr.dlsite_url(work.work_id)

    def work(self, work_id) -> Work:
        from .asmr import client

        return client.work(work_id)

    def tracks(self, work_id) -> tuple[Node, ...]:
        from .asmr import client

        return client.tracks(work_id)

    def similar(self, work_id) -> list[Work]:
        from .asmr import client

        return client.similar(work_id).works

    def file_bytes(self, work_id, node: Node, manager, limit: int) -> bytes:
        """A small file (a script, a picture): its downloaded copy when there is one; empty when over ``limit``."""
        from .asmr import playback

        copy, remote = self._copy(work_id, node, manager)
        if remote is not None:
            return playback.file_bytes_at(remote.client.session, copy, limit)
        return playback.file_bytes(node, copy, limit)

    def file_head(self, work_id, node: Node, manager, size: int) -> bytes:
        """The first ``size`` bytes of a file: enough to tell how large a picture is."""
        from .asmr import playback

        copy, remote = self._copy(work_id, node, manager)
        if remote is not None:
            return playback.file_head_at(remote.client.session, copy, size)
        return playback.file_head(node, copy, size)

    def local_copy(self, work_id, node: Node, manager) -> str:
        """The file's downloaded copy on this device; ``""`` without one (or with it on the paired NAS)."""
        copy, remote = self._copy(work_id, node, manager)
        return copy if remote is None else ""

    def subtitle_lines(self, work_id, node: Node, manager) -> list[Line]:
        from .asmr import playback

        copy, remote = self._copy(work_id, node, manager)
        if remote is not None:
            return playback.subtitle_lines_at(remote.client.session, copy, node.ext)
        return playback.subtitle_lines(work_id, node, copy)

    @staticmethod
    def _copy(work_id, node: Node, manager) -> tuple[str, object]:
        """The copy the track itself would play from: ``(address, NAS)`` on the paired NAS, else ``(path, None)``."""
        from .playback import video_player
        from .remote import connection

        copy = video_player.downloaded_target(node.key(work_id), manager)
        if copy and video_player.is_url(copy):
            remote = connection.active()
            return (copy, remote) if remote is not None else ("", None)
        return copy or "", None


class PlaySite(WorkSite):
    key = dlsite.SOURCE
    downloads = False
    label = dlsite.LABEL

    def enabled(self) -> bool:
        return dlsite.enabled()

    def disabled_message(self) -> str:
        return dlsite.disabled_message()

    def invalid_link(self) -> str:
        return dlsite.invalid_link()

    def parse(self, key: str) -> tuple:
        return dlsite.parse_key(key)

    def work_key(self, work_id) -> str:
        return dlsite.work_key(work_id)

    def page_url(self, key: str) -> str:
        return dlsite.watch_url(key)

    def store_url(self, work: Work) -> str:
        return dlsite.store_url(work.code, getattr(work, "floor", ""))

    def work(self, work_id) -> Work:
        from .dlsite import purchases

        return purchases.work(work_id)

    def tracks(self, work_id) -> tuple[Node, ...]:
        from .dlsite import media

        return media.tracks(work_id)

    def similar(self, work_id) -> list[Work]:
        from .dlsite import search

        return search.related(work_id)

    def file_bytes(self, work_id, node: Node, manager, limit: int) -> bytes:
        from .dlsite import media

        return media.file_bytes(node, limit)

    def file_head(self, work_id, node: Node, manager, size: int) -> bytes:
        return b""  # its pictures are left to its own viewer

    def local_copy(self, work_id, node: Node, manager) -> str:
        return ""

    def subtitle_lines(self, work_id, node: Node, manager) -> list[Line]:
        from .dlsite import media

        return media.subtitle_lines(node)


SITES: tuple[WorkSite, ...] = (WorkSite(), PlaySite())


def site_of(key: object) -> WorkSite | None:
    """The works site a work's or a file's key belongs to; None for a video's key."""
    text = str(key or "")
    return next((site for site in SITES if site.parse(text)[0]), None)


def may_be_downloaded(key: object) -> bool:
    """Whether a copy can be here or on the paired NAS: never of DLsite Play's, so nobody is asked for one."""
    site = site_of(key)
    return site is None or site.downloads


def site_named(key: str) -> WorkSite:
    """The site called ``key`` (one of ``providers.AUDIO_WORKS``)."""
    return next(site for site in SITES if site.key == key)


def is_file_key(key: object) -> bool:
    site = site_of(key)
    return site is not None and bool(site.parse(str(key))[1])


def is_work_key(key: object) -> bool:
    site = site_of(key)
    return site is not None and not site.parse(str(key))[1]


def work_of(key: object) -> str:
    """The key of the work a file belongs to (a work's own key returns itself, any other ``""``)."""
    site = site_of(key)
    return site.work_key(site.parse(str(key))[0]) if site is not None else ""
