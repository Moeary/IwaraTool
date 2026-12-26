"""Turn submitted URLs into tasks (or download-history marks)."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlparse

from ...config import app_config
from ...i18n import tr
from ...signal_bus import signal_bus
from .. import site as sites
from ..hanime1 import ADDRESSES
from ..media_sources import SourceError, source_for, source_for_link


def normalized_link(raw: str) -> str:
    """Keep Iwara's bare IDs, but never submit a foreign link as an Iwara ID."""
    url = raw.strip()
    if url.lower().removeprefix("www.").startswith(tuple(host + "/" for host in ADDRESSES)):
        url = "https://" + url
    source = source_for_link(url) or source_for(url)
    if source:
        key = source.key_from_link(url) or url
        if not source.owns(key):
            raise ValueError(source.invalid_link())
        if refusal := source.refusal():
            raise ValueError(refusal)
        return source.canonical_url(key)
    if ("://" in url or url.startswith("//")) and not sites.is_iwara_url(url):
        raise ValueError(tr("Unsupported video link.", "暂不支持此视频链接。", "未対応の動画リンクです。"))
    return url


def _checked_link(raw: str) -> str:
    try:
        return normalized_link(raw)
    except ValueError as exc:
        signal_bus.log_message.emit(str(exc))
        return ""


class UrlIntakeMixin:
    """Turn submitted URLs into tasks (or download-history marks)."""

    def add_url(self, url: str, *, rule_id: str = ""):
        """Parse URL and enqueue tasks (runs in background thread)."""
        self._parse_executor.submit(self._parse_and_enqueue, url, str(rule_id or ""))

    def add_url_mark_downloaded(self, url: str, *, rule_id: str = ""):
        """Parse URL and mark resolved videos as already downloaded in history."""
        self._parse_executor.submit(self._parse_and_mark_downloaded, url, str(rule_id or ""))

    @sites.scoped_to_link
    def _parse_and_enqueue(self, raw: str, rule_id: str = ""):
        url = _checked_link(raw)
        if not url:
            return
        source = source_for_link(url)
        key = source.key_from_link(url) if source else ""
        if key:
            self._enqueue_video_id(key, url, rule_id=rule_id)
            return
        signal_bus.log_message.emit(
            tr(f"Parsing input: {url}", f"解析输入：{url}", f"入力を解析中: {url}")
        )

        parsed = self._parse_iwara_url(url)
        if parsed:
            kind, value = parsed
            if kind == "video":
                signal_bus.log_message.emit(
                    tr(
                        f"[Detected] Video URL -> video_id={value}",
                        f"[识别] 视频链接 → video_id={value}",
                        f"[検出] 動画URL -> video_id={value}",
                    )
                )
            elif kind == "user":
                signal_bus.log_message.emit(
                    tr(
                        f"[Detected] User URL -> username={value}",
                        f"[识别] 用户链接 → username={value}",
                        f"[検出] ユーザーURL -> username={value}",
                    )
                )
            elif kind == "playlist":
                signal_bus.log_message.emit(
                    tr(
                        f"[Detected] Playlist URL -> playlist_id={value}",
                        f"[识别] 播放列表链接 → playlist_id={value}",
                        f"[検出] プレイリストURL -> playlist_id={value}",
                    )
                )
            elif kind == "search":
                signal_bus.log_message.emit(
                    tr(
                        "[Detected] API search URL",
                        "[识别] API 搜索链接",
                        "[検出] API 検索URL",
                    )
                )
            if kind == "video":
                self._enqueue_video_id(value, url, rule_id=rule_id)
                return
            if kind == "user":
                self._enqueue_user(value, rule_id=rule_id)
                return
            if kind == "playlist":
                self._enqueue_playlist(value, rule_id=rule_id)
                return
            if kind == "search":
                self._enqueue_search_query(value, rule_id=rule_id)
                return

        # Treat as raw video ID
        signal_bus.log_message.emit(
            tr(
                f"[Detected] Treat as raw video ID -> {url}",
                f"[识别] 按视频ID处理 → {url}",
                f"[検出] 生の動画IDとして処理 -> {url}",
            )
        )
        self._enqueue_video_id(url, url, rule_id=rule_id)

    @sites.scoped_to_link
    def _parse_and_mark_downloaded(self, raw: str, rule_id: str = ""):
        url = _checked_link(raw)
        if not url:
            return
        signal_bus.log_message.emit(
            tr(
                f"[Mark downloaded] parsing input: {url}",
                f"[标记已下载] 解析输入：{url}",
                f"[保存済みマーク] 入力を解析中: {url}",
            )
        )

        items = self._items_to_mark(url)
        if items is None:
            return

        marked = self.mark_video_items_downloaded(items)
        signal_bus.log_message.emit(
            tr(
                f"[Mark downloaded] done: {marked} videos",
                f"[标记已下载] 完成：{marked} 个视频",
                f"[保存済みマーク] 完了: {marked} 件",
            )
        )

    def _items_to_mark(self, url: str) -> list[dict[str, Any]] | None:
        """Video records behind ``url``; None when the input cannot be resolved."""

        url = _checked_link(url)
        if not url:
            return None
        source = source_for_link(url)
        key = source.key_from_link(url) if source else ""
        if key:
            try:
                return [source.metadata(key)]
            except SourceError as exc:
                signal_bus.log_message.emit(str(exc))
                return None
        parsed = self._parse_iwara_url(url)
        items: list[dict[str, Any]] = []
        if parsed:
            kind, value = parsed
            if kind == "video":
                video_info, err = self._api_call("get_video_info", str(value))
                if video_info:
                    items = [video_info]
                else:
                    signal_bus.log_message.emit(
                        tr(
                            f"[Mark downloaded] video info failed, fallback to id only: {err}",
                            f"[标记已下载] 获取视频信息失败，退回为仅按 ID 标记：{err}",
                            f"[保存済みマーク] 動画情報取得失敗、IDのみで記録: {err}",
                        )
                    )
                    items = [{"video_id": str(value), "source_url": url}]
            elif kind == "user":
                user_id, err = self._api_call("get_user_id", str(value))
                if not user_id:
                    signal_bus.log_message.emit(
                        tr(
                            f"[Mark downloaded] failed to get user id: {err}",
                            f"[标记已下载] 无法获取用户 ID：{err}",
                            f"[保存済みマーク] ユーザーID取得失敗: {err}",
                        )
                    )
                    return
                items, err = self._api_call("get_user_videos", user_id)
                self._log_broken_off(err)
            elif kind == "playlist":
                items, err = self._api_call("get_playlist_videos", str(value))
                self._log_broken_off(err)
            elif kind == "search":
                configured_cap = (
                    max(0, int(app_config.search_limit_count))
                    if app_config.search_limit_enabled
                    else 0
                )
                items, err = self._api_call(
                    "get_videos_by_query",
                    value,
                    max_results=configured_cap,
                )
                self._log_broken_off(err)
        else:
            video_info, err = self._api_call("get_video_info", url)
            items = [video_info] if video_info else [{"video_id": url, "source_url": url}]
            if err and not video_info:
                signal_bus.log_message.emit(
                    tr(
                        f"[Mark downloaded] video info failed, fallback to id only: {err}",
                        f"[标记已下载] 获取视频信息失败，退回为仅按 ID 标记：{err}",
                        f"[保存済みマーク] 動画情報取得失敗、IDのみで記録: {err}",
                    )
                )
        return items

    @staticmethod
    def _log_broken_off(error: str) -> None:
        """The videos of a link are used as far as they were read."""
        if error:
            signal_bus.log_message.emit(tr(f"[Warning] The list broke off, there may be more: {error}",
                                           f"[警告] 列表没有读完，可能还有更多：{error}",
                                           f"[警告] 一覧を最後まで読み込めませんでした。続きがあるかもしれません: {error}"))

    def _parse_iwara_url(
        self, raw_url: str
    ) -> tuple[str, str | dict[str, str]] | None:
        """Parse iwara.tv / iwara.ai URLs into ('video'|'user'|'playlist'|'search', value).

        Which site the link is on comes from ``site.site_of_url``.
        """
        normalized = raw_url.strip()
        if ("iwara.tv" in normalized or "iwara.ai" in normalized) and "://" not in normalized:
            normalized = f"https://{normalized.lstrip('/')}"

        try:
            parsed = urlparse(normalized)
        except Exception:
            return None

        host = (parsed.netloc or "").lower()
        if host and not sites.site_of_host(host):
            return None

        parts = [p for p in parsed.path.split("/") if p]
        if not parts:
            return None
        lower_parts = [p.lower() for p in parts]

        # Search endpoint, e.g.
        # - https://api.iwara.tv/videos?tags=2d&sort=date
        # - https://www.iwara.tv/videos?tags=2d&sort=date
        if lower_parts[0] == "videos":
            query_raw = parse_qs(parsed.query, keep_blank_values=False)
            query_params = {
                key: values[-1].strip()
                for key, values in query_raw.items()
                if values and values[-1].strip()
            }
            # Keep behavior sane for bare /videos links.
            if not query_params:
                query_params["sort"] = "date"
            return "search", query_params

        def _next_after(key: str) -> str | None:
            try:
                idx = lower_parts.index(key)
            except ValueError:
                return None
            if idx + 1 >= len(parts):
                return None
            return parts[idx + 1]

        video_id = _next_after("video")
        if video_id:
            return "video", video_id

        playlist_id = _next_after("playlist")
        if playlist_id:
            return "playlist", playlist_id

        username = _next_after("user") or _next_after("profile")
        if username:
            return "user", username

        return None
