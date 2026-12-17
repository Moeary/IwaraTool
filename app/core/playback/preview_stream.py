"""Turn an Iwara video id into a URL the built-in player can stream."""
from __future__ import annotations

import threading
from dataclasses import dataclass

import cloudscraper

from ...config import app_config
from ...i18n import tr
from ...logging_setup import get_logger
from ..media_sources import SourceError, source_for
from .stream_proxy import StreamProxy, StreamSource

logger = get_logger(__name__)

PREVIEW_QUALITIES = ("Source", "540", "360")
# "auto": the original file when signed in, else 540p (Iwara serves the
# original only to accounts; anonymous requests get 540p at most).
QUALITY_AUTO = "auto"
QUALITY_SETTINGS = (QUALITY_AUTO, *PREVIEW_QUALITIES)


class PreviewError(RuntimeError):
    pass


@dataclass(frozen=True)
class PreviewStream:
    url: str  # loopback URL for the built-in player
    title: str
    quality: str
    qualities: tuple[str, ...] = ()  # what the server offers this viewer, best first


_local = threading.local()
_proxy: StreamProxy | None = None
_proxy_lock = threading.Lock()


def _session():
    """One cloudscraper session per proxy worker thread (sessions are not thread-safe)."""
    session = getattr(_local, "session", None)
    if session is None:
        session = _local.session = cloudscraper.create_scraper()
    return session


def get_proxy() -> StreamProxy:
    global _proxy
    with _proxy_lock:
        if _proxy is None:
            _proxy = StreamProxy(_session)
        return _proxy


def shutdown_proxy() -> None:
    global _proxy
    with _proxy_lock:
        proxy, _proxy = _proxy, None
    if proxy is not None:
        proxy.stop()


def _download_proxies() -> dict[str, str] | None:
    if app_config.download_proxy_enabled and app_config.download_proxy_url:
        url = app_config.download_proxy_url
        return {"http": url, "https": url}
    return None


def preview_quality() -> str:
    """The streaming quality setting: ``auto`` or one of ``PREVIEW_QUALITIES``."""
    value = str(app_config.preview_quality or QUALITY_AUTO)
    return value if value in QUALITY_SETTINGS else QUALITY_AUTO


def logged_in(api) -> bool:
    return bool(getattr(api, "token", None))


def allowed_qualities(signed_in: bool) -> tuple[str, ...]:
    """The qualities a viewer may stream: the original file needs an account."""
    return PREVIEW_QUALITIES if signed_in else PREVIEW_QUALITIES[1:]


def effective_quality(requested: str | None, signed_in: bool) -> str:
    """``requested`` (a setting or a pick in the player) as the quality to ask for."""
    requested = str(requested or QUALITY_AUTO)
    if requested not in PREVIEW_QUALITIES:
        return PREVIEW_QUALITIES[0] if signed_in else "540"
    if requested not in allowed_qualities(signed_in):
        return "540"
    return requested


def pick_quality(offered: list[tuple[str, str]], wanted: str, signed_in: bool) -> tuple[str, str] | None:
    """``(name, url)`` of ``wanted`` from ``offered``, else the next lower quality, else the best allowed one."""
    by_name = {name.lower(): (name, url) for name, url in offered}
    allowed = allowed_qualities(signed_in)
    order = list(PREVIEW_QUALITIES[PREVIEW_QUALITIES.index(wanted):]) if wanted in PREVIEW_QUALITIES else list(allowed)
    order += [q for q in allowed if q not in order]
    for quality in order:
        if quality in allowed and quality.lower() in by_name:
            return by_name[quality.lower()]
    return None


def offered_qualities(offered: list[tuple[str, str]], signed_in: bool) -> tuple[str, ...]:
    names = {name.lower() for name, _url in offered}
    return tuple(q for q in allowed_qualities(signed_in) if q.lower() in names)


def resolve_file_url(api, video_id: str, quality: str) -> tuple[str, str, str, tuple[str, ...]]:
    """``(signed file url, resolved quality, title, offered qualities)`` or raise ``PreviewError``."""
    source = source_for(video_id)
    if source:
        try:
            return source.stream(video_id, quality)
        except SourceError as exc:
            raise PreviewError(str(exc)) from exc
    info, error = api.get_video_info(video_id)
    if not info:
        raise PreviewError(error or tr("Video info is unavailable", "无法获取视频信息", "動画情報を取得できません"))
    title = str(info.get("title", "") or "")
    signed_in = logged_in(api)
    offered, error = api.get_stream_sources(info)
    chosen = pick_quality(offered, effective_quality(quality, signed_in), signed_in) if offered else None
    if not chosen:
        raise PreviewError(error or tr("No playable file was found", "没有找到可播放的文件", "再生可能なファイルが見つかりません"))
    name, url = chosen
    return url, name, title, offered_qualities(offered, signed_in)


def default_quality(video_id: str) -> str:
    source = source_for(video_id)
    return source.stream_quality() if source else preview_quality()


def open_stream(api, video_id: str, quality: str | None = None) -> PreviewStream:
    """Resolve ``video_id`` and expose it through the loopback proxy.

    ``quality`` is a pick from the player; ``None`` follows the setting.
    """
    if not quality:
        quality = default_quality(video_id)
    url, resolved, title, offered = resolve_file_url(api, video_id, quality)

    def refresh() -> str:
        try:
            return resolve_file_url(api, video_id, resolved)[0]
        except PreviewError:
            logger.warning("Could not refresh the stream URL for %s", video_id, exc_info=True)
            return ""

    def headers() -> dict[str, str]:
        return {"Authorization": f"Bearer {api.token}"} if getattr(api, "token", None) else {}

    owner = source_for(video_id)
    fetch = owner.stream_fetch(video_id) if owner else None
    if owner:
        source = StreamSource(url, refresh=refresh, proxies=_download_proxies, fetch=fetch,
                              headers=lambda: owner.file_headers(video_id) if fetch is None else {},
                              closed=lambda: owner.stream_closed(video_id, url))
    else:
        source = StreamSource(url, refresh=refresh, headers=headers, proxies=_download_proxies)
    return PreviewStream(url=get_proxy().register(source), title=title, quality=str(resolved), qualities=offered)
