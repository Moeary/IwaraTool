"""DLsite Play: the account's bought audio works, streamed; nothing is downloaded."""
from __future__ import annotations

from typing import Any, Callable

from .. import dlsite
from .base import MediaSource


class DlsiteSource(MediaSource):
    key = dlsite.SOURCE
    label = dlsite.LABEL
    writes_nfo = False
    upgradeable = False
    rule_filters = False
    stable_covers = True
    native_only = True
    local_only = True

    def owns(self, key: object) -> bool:
        return bool(dlsite.parse_key(key)[0])

    def enabled(self) -> bool:
        return dlsite.enabled()

    def disabled_message(self) -> str:
        return dlsite.disabled_message()

    def refusal(self) -> str:
        return dlsite.online_only() if self.enabled() else self.disabled_message()

    def is_link(self, url: str) -> bool:
        return dlsite.is_site_url(url)

    def key_from_link(self, url: str) -> str:
        return dlsite.key_from_url(url)

    def invalid_link(self) -> str:
        return dlsite.invalid_link()

    def canonical_url(self, key: str) -> str:
        return dlsite.watch_url(key)

    def referer(self, key: str) -> str:
        return dlsite.PLAY + "/"

    def metadata(self, key: str) -> dict[str, Any]:
        from ..dlsite import purchases

        return purchases.work(dlsite.parse_key(key)[0]).metadata()

    def resolve(self, task, preferred: str) -> tuple[str, str]:
        raise dlsite.DlsiteError(self.refusal())

    def check_available(self, key: str) -> None:
        raise dlsite.DlsiteError(self.refusal())

    def expand(self, item: dict[str, Any]) -> list[dict[str, Any]] | None:
        raise dlsite.DlsiteError(self.refusal())

    def open_file(self, task, headers: dict[str, str], proxies):
        raise dlsite.DlsiteError(self.refusal())

    def open_cover(self, key: str, url: str, proxies):
        raise dlsite.DlsiteError(self.refusal())

    def cover_session(self, key: str):
        from ..dlsite.media import CoverSession

        return CoverSession()

    def trusted_media_url(self, url: str) -> str:
        return dlsite.cover_url(url)

    def stream(self, key: str, quality: str) -> tuple[str, str, str, tuple[str, ...]]:
        """The site's own MP3 of a track, at an address that is good for some hours."""
        from ..asmr.models import files
        from ..dlsite import media

        code, file_id = dlsite.parse_key(key)
        node = next((node for node in files(media.tracks(code)) if node.file_id == file_id and node.is_audio), None)
        if node is None:
            raise dlsite.DlsiteError(dlsite.invalid_link())
        return media.signed(node.stream_url), "", node.title, ()

    def stream_fetch(self, key: str) -> Callable | None:
        from ..dlsite import media

        return media.open_media
