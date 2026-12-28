"""Cache subscription item thumbnails on disk."""

from __future__ import annotations

import os

from ..api.client import IwaraAPI
from ..download.task_metadata import _subscription_thumbnail_url
from .. import site as sites
from ..media_sources import source_for, source_for_media_url


class SubscriptionMediaCacheMixin:
    """Cache subscription item thumbnails on disk."""

    def cache_subscription_thumbnail(
        self,
        video_id: str,
        thumbnail_url: str,
        *,
        force: bool = False,
        api_client: IwaraAPI | None = None,
    ) -> str:
        """Cache a subscription cover and return its local path on success."""
        video_id = str(video_id or "").strip()
        thumbnail_url = str(thumbnail_url or "").strip()
        if not video_id:
            return ""

        history = self.history.get_record(video_id)
        history_path = str(history.get("thumbnail_path", "") or "") if history else ""
        if not force:
            reused = self._ensure_subscription_thumbnail_cache(video_id, thumbnail_url, history_path)
            if reused:
                return reused
            # Only cache files are handed out, never the cover next to a download.
            reused = (self._cached_video_cover(video_id) if not thumbnail_url else "") or (
                self._seed_cover_from_download(video_id, history_path)
            )
            if reused:
                return reused

        source = source_for(video_id) or source_for_media_url(thumbnail_url)
        if source:
            if not (source.enabled() and source.owns(video_id) and source.trusted_media_url(thumbnail_url)):
                return ""
            return self.subscription_image_cache.get_or_fetch(
                "video", video_id, thumbnail_url, session=source.cover_session(video_id), force=force,
            ) or ""

        # Author/feed list endpoints frequently return only a video stub.  In
        # that case there is no file ID yet, so derive the Iwara image URL from
        # the canonical video detail API instead of silently skipping the
        # cover.  Persist the resolved URL so subsequent refreshes do not need
        # another metadata request.
        if not thumbnail_url:
            if api_client is None:
                video_info, _error = self._api_call("get_video_info", video_id)
            else:
                video_info, _error = api_client.get_video_info(video_id)
            if isinstance(video_info, dict):
                thumbnail_url = _subscription_thumbnail_url(video_info)
                if thumbnail_url:
                    self.subscriptions.update_item_thumbnail_url(video_id, thumbnail_url)

        path = self._subscription_thumbnail_cache_path(video_id, thumbnail_url)
        if not path:
            return ""
        if not force and os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
        if not force:
            reused = self._ensure_subscription_thumbnail_cache(video_id, thumbnail_url, history_path)
            if reused:
                return reused
        if api_client is None:
            client = self.api
            token = self._current_token()
        else:
            client = api_client
            token = client.token or ""
        headers = {
            "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
            "Referer": sites.home_url(),
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        fetched = self.subscription_image_cache.get_or_fetch(
            "video",
            str(video_id or ""),
            thumbnail_url,
            session=client.scraper,
            headers=headers,
            force=force,
        )
        if fetched:
            return fetched
        return ""
