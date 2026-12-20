"""Download and playback hooks for media that does not come from Iwara.

Iwara is the default path through the download pipeline. Every other source
owns a prefixed media key (``hanime1-123``, ``asmr-…``) and answers here for
what differs: how a key is resolved, which file host is trusted, which headers
a request carries and where the file lands. A key no source owns is Iwara's,
so a check such as ``source_for(key)`` must come before any Iwara-only step.
"""
from __future__ import annotations

import os
from typing import Any, Callable

from ..i18n import tr
from . import hanime1
from .source_error import SourceError

__all__ = ["SourceError", "MediaSource", "SOURCES", "expand_items", "source_for", "source_for_link", "source_for_media_url",
           "disabled_reason", "is_foreign"]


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


class HanimeSource(MediaSource):
    key = hanime1.SOURCE
    label = "Hanime1"

    def owns(self, key: object) -> bool:
        return bool(hanime1.native_id(str(key or "")))

    def enabled(self) -> bool:
        return hanime1.enabled()

    def disabled_message(self) -> str:
        return hanime1.disabled_message()

    def is_link(self, url: str) -> bool:
        return hanime1.is_site_url(url)

    def key_from_link(self, url: str) -> str:
        return hanime1.key_from_url(url)

    def invalid_link(self) -> str:
        return hanime1.invalid_link()

    def canonical_url(self, key: str) -> str:
        return hanime1.watch_url(key)

    def referer(self, key: str) -> str:
        return hanime1.watch_url(key)

    def download_quality(self) -> str:
        return hanime1.preferred_quality()

    def stream_quality(self) -> str:
        return hanime1.preferred_quality(streaming=True)

    def metadata(self, key: str) -> dict[str, Any]:
        from .hanime1.client import detail

        return detail(key).metadata()

    def task_info(self, task) -> dict[str, Any]:
        from .hanime1.client import detail

        result = detail(task.video_id)
        task.url = result.video.source_url
        task.thumbnail_url = result.video.thumbnail_url
        return result.metadata()

    def resolve(self, task, preferred: str) -> tuple[str, str]:
        from hashlib import sha256
        from urllib.parse import urlsplit

        from .hanime1.client import download

        url, quality = download(task.video_id, preferred)
        # Do not attach a partial file to a different rendition after a URL refresh.
        task.file_id = task.video_id + "-" + sha256(urlsplit(url).path.encode()).hexdigest()[:16]
        return url, quality

    def check_available(self, key: str) -> None:
        from .hanime1.client import download

        download(key, hanime1.preferred_quality())

    def file_headers(self, key: str) -> dict[str, str]:
        from .hanime1.client import file_headers

        return file_headers(key)

    def open_file(self, task, headers: dict[str, str], proxies):
        from .hanime1.client import fetch_media

        return fetch_media(task.video_id, task.download_url, video=True, headers=headers, proxies=proxies)

    def open_cover(self, key: str, url: str, proxies):
        from .hanime1.client import fetch_media

        return fetch_media(key, url, video=False, proxies=proxies)

    def cover_url(self, task) -> str:
        url = hanime1.media_url(task.thumbnail_url)
        if not url and hanime1.enabled() and not task.file_id:
            # Repair and metadata-only tasks restore stable fields, never a signed address.
            from .hanime1.client import detail

            try:
                url = detail(task.video_id).video.thumbnail_url
            except hanime1.HanimeError:
                return ""
        return url

    def cover_session(self, key: str):
        from .hanime1.client import CoverSession

        return CoverSession(key)

    def trusted_media_url(self, url: str) -> str:
        return hanime1.media_url(url)

    def stream(self, key: str, quality: str) -> tuple[str, str, str, tuple[str, ...]]:
        from .hanime1.client import stream

        return stream(key, quality)

    def stream_fetch(self, key: str) -> Callable | None:
        from functools import partial

        from .hanime1.client import fetch_media

        return partial(fetch_media, key, video=True)


class AsmrSource(MediaSource):
    """ASMR.one: one queue task per file of a work, saved in the work's own folder tree."""

    key = "asmr"
    label = "ASMR.one"
    writes_nfo = False
    upgradeable = False
    rule_filters = False
    stable_covers = True
    keeps_cover = True  # one cover per work: the library and the player show it
    always_recorded = True  # files land in the work folder, never as temporary copies
    # Here, the built-in downloader only: it keeps every connection on public hosts, while aria2
    # resolves names and follows redirects on its own.  A remote download (aria2 on the NAS) gets
    # an address whose every hop was checked first (handoff_url).
    native_only = True

    def owns(self, key: object) -> bool:
        from . import asmr

        return bool(asmr.native_id(key))

    def enabled(self) -> bool:
        from . import asmr

        return asmr.enabled()

    def disabled_message(self) -> str:
        from . import asmr

        return asmr.disabled_message()

    def is_link(self, url: str) -> bool:
        from . import asmr

        return asmr.is_site_url(url)

    def key_from_link(self, url: str) -> str:
        from . import asmr

        return asmr.key_from_url(url)

    def invalid_link(self) -> str:
        from . import asmr

        return asmr.invalid_link()

    def canonical_url(self, key: str) -> str:
        from . import asmr

        return asmr.watch_url(key)

    def referer(self, key: str) -> str:
        from . import asmr

        return (asmr.custom_server() or "https://asmr.one") + "/"

    def download_quality(self) -> str:
        return ""

    def stream_quality(self) -> str:
        return ""

    def metadata(self, key: str) -> dict[str, Any]:
        from . import asmr
        from .asmr import client, files

        if asmr.is_work_key(key):
            return client.work(asmr.parse_key(key)[0]).metadata()
        work, node = files.locate(key)
        return files.metadata(work, node)

    def task_info(self, task) -> dict[str, Any]:
        from .asmr import files

        work, node = files.locate(task.video_id)
        task.url = files.task_url(task.video_id)
        task.thumbnail_url = work.cover
        return files.metadata(work, node)

    def resolve(self, task, preferred: str) -> tuple[str, str]:
        from . import asmr
        from .asmr import files

        from .asmr import targets

        _work, node = files.locate(task.video_id)
        # The address must point at a public host; the built-in downloader checks every hop and
        # connection again, and a remote download gets the checked final address (handoff_url).
        url = node.download_url
        if not url or not targets.allowed(url, proxied=True):
            raise asmr.AsmrError(asmr.invalid_link())
        task.file_id = task.video_id  # the same file across mirrors and restarts
        return url, node.ext.upper()

    def check_available(self, key: str) -> None:
        from . import asmr
        from .asmr import client, files, tree

        if asmr.is_work_key(key):
            # A work stands for its recommended files, as on the waiting list.
            work_id = asmr.parse_key(key)[0]
            client.work(work_id)
            if not [node for node in tree.recommended(client.tracks(work_id)) if node.download_url]:
                raise asmr.AsmrError(tr("This work has no files to download.", "这部作品没有可下载的文件。",
                                        "この作品にはダウンロードできるファイルがありません。"))
            return
        files.locate(key)

    def output_path(self, task, meta: dict[str, Any], quality: str) -> str:
        from .asmr import files

        path = files.path_from_info(meta.get("asmr"))
        if path:
            return path
        work, node = files.locate(task.video_id)
        return files.relative_path(work, node)

    def preview_path(self, video: dict[str, Any]) -> str:
        from .asmr import files

        return files.path_from_info(video.get("asmr"))

    def open_file(self, task, headers: dict[str, str], proxies):
        from .asmr import client

        return client.open_file(task.download_url, headers=headers, proxies=proxies)

    def open_cover(self, key: str, url: str, proxies):
        from .asmr import client

        return client.open_file(url, proxies=proxies, timeout=30)

    def cover_url(self, task) -> str:
        from . import asmr

        return asmr.media_url(task.thumbnail_url)

    def preview_cover(self, raw: Any) -> str:
        from . import asmr

        info = raw.get("asmr") if isinstance(raw, dict) else None
        return asmr.cover_url(info.get("cover")) if isinstance(info, dict) else ""

    def cover_path(self, task) -> str:
        from .asmr.files import COVER_NAME, work_folder_of

        folder = work_folder_of(task.file_path, task.raw_json)
        return os.path.join(folder, COVER_NAME) if folder else ""

    def handoff_url(self, url: str) -> str:
        """The address after the site's redirects, each hop checked as the built-in downloader
        does: the NAS's aria2 gets the file's own public address, not one that may redirect."""
        from .asmr.client import open_file
        from .playback.preview_stream import _download_proxies

        # No account token: it would go to the other machine in the address.
        response = open_file(url, headers={"Range": "bytes=0-0"}, timeout=30, proxies=_download_proxies(),
                             account=False)
        try:
            if response.status_code in (401, 403):
                raise OSError(tr(
                    "the server lets signed-in accounts only download, and an account is not handed to another machine",
                    "服务器只允许已登录的账号下载，而账号不会交给另一台机器",
                    "サーバーはログインしたアカウントにのみダウンロードを許可しており、アカウントは別のマシンに渡しません"))
            if response.status_code >= 400:
                raise OSError(f"HTTP {response.status_code}")
            return str(response.url or url)
        finally:
            response.close()

    def after_download(self, task) -> None:
        from .asmr.files import write_work_info

        write_work_info(task.file_path, task.raw_json)

    def cover_session(self, key: str):
        from .asmr.client import CoverSession

        return CoverSession()

    def trusted_media_url(self, url: str) -> str:
        from . import asmr

        url = asmr.media_url(url)
        return url if url and asmr.is_site_url(url) else ""

    def stream(self, key: str, quality: str) -> tuple[str, str, str, tuple[str, ...]]:
        from . import asmr
        from .asmr import files

        _work, node = files.locate(key)
        url = node.low_url if quality == "low" and node.low_url else node.stream_url or node.download_url
        if not url:
            raise asmr.AsmrError(asmr.invalid_link())
        return url, quality or "", node.title, ("low",) if node.low_url else ()

    def expand(self, item: dict[str, Any]) -> list[dict[str, Any]] | None:
        from . import asmr
        from .asmr import client, files, tree

        key = str(item.get("id") or "")
        if not asmr.is_work_key(key):
            return None
        work_id, _file = asmr.parse_key(key)
        work = client.work(work_id)
        nodes = client.tracks(work_id)
        return files.payloads(work, tree.recommended(nodes))

    def stream_fetch(self, key: str) -> Callable | None:
        from .asmr import client

        def fetch(url, headers=None, proxies=None, **_kwargs):
            from . import asmr

            if not asmr.enabled():  # turned off (in any window): queued streams stop here
                raise asmr.AsmrError(asmr.disabled_message())
            return client.open_file(url, headers=headers, proxies=proxies)

        return fetch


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
        from . import mediaserver

        self.key = kind
        self.label = mediaserver.label(kind)

    def owns(self, key: object) -> bool:
        from . import mediaserver

        return mediaserver.owns(self.key, key)

    def enabled(self) -> bool:
        from . import mediaserver

        return mediaserver.enabled(self.key)

    def disabled_message(self) -> str:
        from . import mediaserver

        return mediaserver.disabled_message(self.key)

    def is_link(self, url: str) -> bool:
        from . import mediaserver

        return bool(mediaserver.key_from_url(self.key, url))

    def key_from_link(self, url: str) -> str:
        from . import mediaserver

        return mediaserver.key_from_url(self.key, url)

    def invalid_link(self) -> str:
        return tr(f"Enter a link to an item on your {self.label} server.", f"请输入你的 {self.label} 服务器上的条目链接。",
                  f"{self.label} サーバーの項目のリンクを入力してください。")

    def canonical_url(self, key: str) -> str:
        from . import mediaserver
        from .mediaserver import client

        signed = client.account(self.key)
        return mediaserver.watch_url(key, signed.server_id if signed else "")

    def _item(self, key: str):
        from . import mediaserver
        from .mediaserver import browse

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
        from . import mediaserver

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
        from .mediaserver import playback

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
        from .download.paths import DownloadPathMixin, site_folder_name

        parts = [*site_folder_name(self.key).split("/"), *[part for part in folder.split("/") if part.strip()], file_name]
        parts = [DownloadPathMixin._sanitize_path_segment(part) for part in parts]
        return os.path.join(*DownloadPathMixin._fit_output_path_to_windows_limit(parts))

    def open_file(self, task, headers: dict[str, str], proxies):
        from .mediaserver import playback

        return playback.open_file(self.key, task.download_url, headers=headers, proxies=proxies)

    def open_cover(self, key: str, url: str, proxies):
        from .mediaserver import playback

        return playback.open_file(self.key, url, proxies=proxies)

    def cover_url(self, task) -> str:
        from . import mediaserver

        return mediaserver.media_url(self.key, task.thumbnail_url)

    def stream(self, key: str, quality: str) -> tuple[str, str, str, tuple[str, ...]]:
        """The original file (the server's direct stream); no other qualities are offered."""
        from . import mediaserver
        from .mediaserver import browse, playback

        kind, ident = mediaserver.parse_key(key)
        if kind != self.key:
            raise SourceError(self.invalid_link())
        item = browse.item(kind, ident)
        url, chosen = playback.stream_for(item, quality)
        return url, chosen, item.name, playback.qualities(item)

    def stream_fetch(self, key: str) -> Callable | None:
        from .mediaserver import playback

        return playback.stream_fetch(self.key)

    def subtitles(self, key: str) -> list[tuple[str, str]]:
        from .mediaserver import playback

        return playback.subtitles(self._item(key))

    def stream_closed(self, key: str, url: str) -> None:
        from .mediaserver import playback

        playback.stop_transcode(self.key, url)

    def subtitle_text(self, key: str, ident: str) -> str:
        from .mediaserver import playback

        return playback.subtitle_text(self._item(key), ident)

    def cover_session(self, key: str):
        from .mediaserver.client import CoverSession

        return CoverSession(self.key)

    def trusted_media_url(self, url: str) -> str:
        from . import mediaserver

        return mediaserver.media_url(self.key, url) if mediaserver.enabled(self.key) else ""


SOURCES: tuple[MediaSource, ...] = (HanimeSource(), AsmrSource(), MediaServerSource("jellyfin"), MediaServerSource("emby"))


def source_for(key: object) -> MediaSource | None:
    """The source that owns a media key; None for Iwara (whose IDs carry no prefix)."""
    text = str(key or "")
    return next((source for source in SOURCES if source.owns(text)), None)


def source_for_link(url: str) -> MediaSource | None:
    return next((source for source in SOURCES if source.is_link(url)), None)


def source_for_media_url(url: str) -> MediaSource | None:
    """The source whose media host serves ``url`` (images handed over without a key)."""
    return next((source for source in SOURCES if source.trusted_media_url(url)), None)


def disabled_reason(keys) -> str:
    """The first disabled source's message among ``keys``; ``""`` when every one may be fetched."""
    for key in keys:
        source = source_for(key)
        if source and not source.enabled():
            return source.disabled_message()
    return ""


def is_foreign(key: object) -> bool:
    return source_for(key) is not None


def expand_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Queued items with whole works replaced by their files (blocking; raises ``SourceError``)."""
    found: list[dict[str, Any]] = []
    for item in items:
        source = source_for(item.get("id"))
        expanded = source.expand(item) if source else None
        if expanded is None:
            found.append(item)
        else:
            found.extend(expanded)
    return found
