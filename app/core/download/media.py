"""Select the transfer session by media identity, including retries and ranges."""
from __future__ import annotations

from ...config import app_config
from ..media_sources import SourceError, source_for


def download_quality(video_id: str) -> str:
    source = source_for(video_id)
    return source.download_quality() if source else app_config.preferred_quality


def video_metadata(video_id: str, api_call) -> tuple[dict | None, str]:
    """Look up stable fields for repair or diagnosis without persisting media links."""
    source = source_for(video_id)
    if source is None:
        return api_call("get_video_info", video_id)
    try:
        return source.metadata(video_id), ""
    except SourceError as exc:
        return None, str(exc)


def file_headers(manager, video_id: str) -> dict[str, str]:
    source = source_for(video_id)
    if source:
        return source.file_headers(video_id)
    token = manager._current_token()
    return {"Authorization": f"Bearer {token}"} if token else {}


def open_video(manager, task, headers: dict[str, str]):
    proxies = manager._download_request_proxies()
    source = source_for(task.video_id)
    if source:
        return source.open_file(task, headers, proxies)
    return manager.api.scraper.get(task.download_url, headers={**file_headers(manager, task.video_id), **headers},
                                   stream=True, timeout=60, proxies=proxies)


def open_cover(manager, video_id: str, url: str):
    source = source_for(video_id)
    if source:
        return source.open_cover(video_id, url, manager._download_request_proxies())
    return manager.api.scraper.get(url, stream=True, timeout=60)
