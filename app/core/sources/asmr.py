"""ASMR.one and self-hosted Kikoeru servers."""
from __future__ import annotations

import os
from typing import Any, Callable

from ...i18n import tr
from .base import MediaSource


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
        from .. import asmr

        return bool(asmr.native_id(key))

    def enabled(self) -> bool:
        from .. import asmr

        return asmr.enabled()

    def disabled_message(self) -> str:
        from .. import asmr

        return asmr.disabled_message()

    def is_link(self, url: str) -> bool:
        from .. import asmr

        return asmr.is_site_url(url)

    def key_from_link(self, url: str) -> str:
        from .. import asmr

        return asmr.key_from_url(url)

    def invalid_link(self) -> str:
        from .. import asmr

        return asmr.invalid_link()

    def canonical_url(self, key: str) -> str:
        from .. import asmr

        return asmr.watch_url(key)

    def referer(self, key: str) -> str:
        from .. import asmr

        return (asmr.custom_server() or "https://asmr.one") + "/"

    def download_quality(self) -> str:
        return ""

    def stream_quality(self) -> str:
        return ""

    def metadata(self, key: str) -> dict[str, Any]:
        from .. import asmr
        from ..asmr import client, files

        if asmr.is_work_key(key):
            return client.work(asmr.parse_key(key)[0]).metadata()
        work, node = files.locate(key)
        return files.metadata(work, node)

    def task_info(self, task) -> dict[str, Any]:
        from ..asmr import files

        work, node = files.locate(task.video_id)
        task.url = files.task_url(task.video_id)
        task.thumbnail_url = work.cover
        return files.metadata(work, node)

    def resolve(self, task, preferred: str) -> tuple[str, str]:
        from .. import asmr
        from ..asmr import files

        from ..asmr import targets

        _work, node = files.locate(task.video_id)
        # The address must point at a public host; the built-in downloader checks every hop and
        # connection again, and a remote download gets the checked final address (handoff_url).
        url = node.download_url
        if not url or not targets.allowed(url, proxied=True):
            raise asmr.AsmrError(asmr.invalid_link())
        task.file_id = task.video_id  # the same file across mirrors and restarts
        return url, node.ext.upper()

    def check_available(self, key: str) -> None:
        from .. import asmr
        from ..asmr import client, files, tree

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
        from ..asmr import files

        path = files.path_from_info(meta.get("asmr"))
        if path:
            return path
        work, node = files.locate(task.video_id)
        return files.relative_path(work, node)

    def preview_path(self, video: dict[str, Any]) -> str:
        from ..asmr import files

        return files.path_from_info(video.get("asmr"))

    def open_file(self, task, headers: dict[str, str], proxies):
        from ..asmr import client

        return client.open_file(task.download_url, headers=headers, proxies=proxies)

    def open_cover(self, key: str, url: str, proxies):
        from ..asmr import client

        return client.open_file(url, proxies=proxies, timeout=30)

    def cover_url(self, task) -> str:
        from .. import asmr

        return asmr.media_url(task.thumbnail_url)

    def preview_cover(self, raw: Any) -> str:
        from .. import asmr

        info = raw.get("asmr") if isinstance(raw, dict) else None
        return asmr.cover_url(info.get("cover")) if isinstance(info, dict) else ""

    def cover_path(self, task) -> str:
        from ..asmr.files import COVER_NAME, work_folder_of

        folder = work_folder_of(task.file_path, task.raw_json)
        return os.path.join(folder, COVER_NAME) if folder else ""

    def handoff_url(self, url: str) -> str:
        """The address after the site's redirects, each hop checked as the built-in downloader
        does: the NAS's aria2 gets the file's own public address, not one that may redirect."""
        from ..asmr.client import open_file
        from ..playback.preview_stream import _download_proxies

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
        from ..asmr.files import write_work_info

        write_work_info(task.file_path, task.raw_json)

    def cover_session(self, key: str):
        from ..asmr.client import CoverSession

        return CoverSession()

    def trusted_media_url(self, url: str) -> str:
        from .. import asmr

        url = asmr.media_url(url)
        return url if url and asmr.is_site_url(url) else ""

    def stream(self, key: str, quality: str) -> tuple[str, str, str, tuple[str, ...]]:
        from .. import asmr
        from ..asmr import files

        _work, node = files.locate(key)
        url = node.low_url if quality == "low" and node.low_url else node.stream_url or node.download_url
        if not url:
            raise asmr.AsmrError(asmr.invalid_link())
        return url, quality or "", node.title, ("low",) if node.low_url else ()

    def expand(self, item: dict[str, Any]) -> list[dict[str, Any]] | None:
        from .. import asmr
        from ..asmr import client, files, tree

        key = str(item.get("id") or "")
        if not asmr.is_work_key(key):
            return None
        work_id, _file = asmr.parse_key(key)
        work = client.work(work_id)
        nodes = client.tracks(work_id)
        return files.payloads(work, tree.recommended(nodes))

    def stream_fetch(self, key: str) -> Callable | None:
        from ..asmr import client

        def fetch(url, headers=None, proxies=None, **_kwargs):
            from .. import asmr

            if not asmr.enabled():  # turned off (in any window): queued streams stop here
                raise asmr.AsmrError(asmr.disabled_message())
            return client.open_file(url, headers=headers, proxies=proxies)

        return fetch
