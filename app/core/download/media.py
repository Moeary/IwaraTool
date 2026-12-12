"""Select the transfer session by media identity, including retries and ranges."""
from __future__ import annotations

from ...config import app_config
from .. import hanime1


def download_quality(video_id: str) -> str:
    return hanime1.preferred_quality() if hanime1.native_id(video_id) else app_config.preferred_quality


def video_metadata(video_id: str, api_call) -> tuple[dict | None, str]:
    """Look up stable fields for repair or diagnosis without persisting media links."""
    if not hanime1.native_id(video_id):
        return api_call("get_video_info", video_id)
    from ..hanime1.client import detail

    try:
        return detail(video_id).metadata(), ""
    except hanime1.HanimeError as exc:
        return None, str(exc)


def file_headers(manager, video_id: str) -> dict[str, str]:
    if hanime1.native_id(video_id):
        from ..hanime1.client import file_headers as public_headers

        return public_headers(video_id)
    token = manager._current_token()
    return {"Authorization": f"Bearer {token}"} if token else {}


def open_video(manager, task, headers: dict[str, str]):
    proxies = manager._download_request_proxies()
    if hanime1.native_id(task.video_id):
        from ..hanime1.client import fetch_media

        return fetch_media(task.video_id, task.download_url, video=True, headers=headers, proxies=proxies)
    return manager.api.scraper.get(task.download_url, headers={**file_headers(manager, task.video_id), **headers},
                                   stream=True, timeout=60, proxies=proxies)


def open_cover(manager, video_id: str, url: str):
    if hanime1.native_id(video_id):
        from ..hanime1.client import fetch_media

        return fetch_media(video_id, url, video=False, proxies=manager._download_request_proxies())
    return manager.api.scraper.get(url, stream=True, timeout=60)
