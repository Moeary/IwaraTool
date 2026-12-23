"""Jellyfin and Emby."""
from __future__ import annotations

import os
from typing import Any, Callable

from ...i18n import tr
from ..source_error import SourceError
from .base import MediaSource


class MediaServerSource(MediaSource):
    """A Jellyfin or Emby server: one task per playable item, saved under its own file name; the built-in
    downloader only (the account's token goes in headers, never to aria2)."""

    writes_nfo = True  # the rule's "NFO" switch: a Kodi-style record naming the server's item
    upgradeable = False
    rule_filters = False
    stable_covers = True
    native_only = True
    local_only = True  # the account's token never leaves this machine, so a remote aria2 cannot fetch it
    always_recorded = True  # saved under the server's own folder, never as a temporary copy

    def __init__(self, kind: str):
        from .. import mediaserver

        self.key = kind
        self.label = mediaserver.label(kind)

    def owns(self, key: object) -> bool:
        from .. import mediaserver

        return mediaserver.owns(self.key, key)

    def enabled(self) -> bool:
        from .. import mediaserver

        return mediaserver.enabled(self.key)

    def disabled_message(self) -> str:
        from .. import mediaserver

        return mediaserver.disabled_message(self.key)

    def is_link(self, url: str) -> bool:
        from .. import mediaserver

        return bool(mediaserver.key_from_url(self.key, url))

    def key_from_link(self, url: str) -> str:
        from .. import mediaserver

        return mediaserver.key_from_url(self.key, url)

    def invalid_link(self) -> str:
        return tr(f"Enter a link to an item on your {self.label} server.", f"请输入你的 {self.label} 服务器上的条目链接。",
                  f"{self.label} サーバーの項目のリンクを入力してください。")

    def canonical_url(self, key: str) -> str:
        from .. import mediaserver
        from ..mediaserver import client

        signed = client.account(self.key)
        return mediaserver.watch_url(key, signed.server_id if signed else "")

    def _item(self, key: str):
        from .. import mediaserver
        from ..mediaserver import browse

        kind, ident = mediaserver.parse_key(key)
        if kind != self.key:
            raise SourceError(self.invalid_link())
        found = browse.item(kind, ident)
        if not found.playable:
            raise SourceError(tr("Only a playable item can be downloaded.", "只能下载可播放的条目。",
                                 "ダウンロードできるのは再生できる項目だけです。"))
        return found

    def _downloadable(self, key: str):
        """The item, when this account may download it (playing and its subtitles need no permission)."""
        from .. import mediaserver

        found = self._item(key)
        if not found.can_download:
            label = mediaserver.label(found.kind)
            raise SourceError(tr(f"This {label} account may play this item but not download it.",
                                 f"此 {label} 账号可以播放该条目，但没有下载权限。",
                                 f"この {label} アカウントは再生できますが、ダウンロードは許可されていません。"))
        return found

    def metadata(self, key: str) -> dict[str, Any]:
        return self._item(key).metadata()

    def task_info(self, task) -> dict[str, Any]:
        item = self._downloadable(task.video_id)
        task.url = item.metadata()["source_url"]
        task.thumbnail_url = item.picture(width=1280)  # the rule's cover beside the file
        return item.metadata()

    def resolve(self, task, preferred: str) -> tuple[str, str]:
        """The original file (the direct stream works where a proxy turned ``/Download`` off)."""
        from ..mediaserver import playback

        item = self._downloadable(task.video_id)
        task.file_id = task.video_id  # the same file across restarts
        return playback.stream_url(item), "Source"

    def check_available(self, key: str) -> None:
        self._downloadable(key)

    def output_path(self, task, meta: dict[str, Any], quality: str) -> str:
        """``Jellyfin/<series, album or folder>/<the file's own name>`` (the site's folder as set on its
        settings page), every part made safe."""
        item = self._downloadable(task.video_id)
        return self._path(item.folder_name(), item.file_name())

    def preview_path(self, video: dict[str, Any]) -> str:
        info = video.get("mediaserver") if isinstance(video, dict) else None
        if not isinstance(info, dict) or not str(info.get("file") or ""):
            return ""
        return self._path(str(info.get("folder") or ""), str(info["file"]))

    def _path(self, folder: str, file_name: str) -> str:
        from ..download.paths import DownloadPathMixin, site_folder_name

        parts = [*site_folder_name(self.key).split("/"), *[part for part in folder.split("/") if part.strip()], file_name]
        parts = [DownloadPathMixin._sanitize_path_segment(part) for part in parts]
        return os.path.join(*DownloadPathMixin._fit_output_path_to_windows_limit(parts))

    def open_file(self, task, headers: dict[str, str], proxies):
        from ..mediaserver import playback

        return playback.open_file(self.key, task.download_url, headers=headers, proxies=proxies)

    def open_cover(self, key: str, url: str, proxies):
        from ..mediaserver import playback

        return playback.open_file(self.key, url, proxies=proxies)

    def cover_url(self, task) -> str:
        from .. import mediaserver

        return mediaserver.media_url(self.key, task.thumbnail_url)

    def stream(self, key: str, quality: str) -> tuple[str, str, str, tuple[str, ...]]:
        """The original file (the server's direct stream); no other qualities are offered."""
        from .. import mediaserver
        from ..mediaserver import browse, playback

        kind, ident = mediaserver.parse_key(key)
        if kind != self.key:
            raise SourceError(self.invalid_link())
        item = browse.item(kind, ident)
        url, chosen = playback.stream_for(item, quality)
        return url, chosen, item.name, playback.qualities(item)

    def stream_fetch(self, key: str) -> Callable | None:
        from ..mediaserver import playback

        return playback.stream_fetch(self.key)

    def subtitles(self, key: str) -> list[tuple[str, str]]:
        from ..mediaserver import playback

        return playback.subtitles(self._item(key))

    def stream_closed(self, key: str, url: str) -> None:
        from ..mediaserver import playback

        playback.stop_transcode(self.key, url)

    def subtitle_text(self, key: str, ident: str) -> str:
        from ..mediaserver import playback

        return playback.subtitle_text(self._item(key), ident)

    def cover_session(self, key: str):
        from ..mediaserver.client import CoverSession

        return CoverSession(self.key)

    def trusted_media_url(self, url: str) -> str:
        from .. import mediaserver

        return mediaserver.media_url(self.key, url) if mediaserver.enabled(self.key) else ""
