"""Account lists use the normal video model but never enter the public search cache or history."""
from __future__ import annotations

from dataclasses import dataclass, field

from .. import net_errors, site as sites
from ..rating import matches_rating
from ...i18n import tr
from .models import SearchVideo
from .normalize import normalize_video


class CollectionError(RuntimeError):
    """A displayable error without account, request or response data."""


@dataclass
class CollectionPage:
    videos: list[SearchVideo] = field(default_factory=list)
    next_page: int | None = None
    creators: tuple[str, ...] = ()
    playlists: tuple[tuple[str, str], ...] = ()


def iwara_likes(manager, site: str, rating: str, page: int) -> CollectionPage:
    """The account may contain both Iwara sites. Count raw rows for paging before filtering."""
    found = {}
    with sites.site_scope(site):
        for _ in range(4):  # skip empty/deleted or filtered pages without an unbounded scan
            rows, _total, more, error = manager._api_call("get_liked_videos_page", page=page, limit=32)
            if error:
                raise CollectionError(error if net_errors.says_unreachable(error, "Iwara") else tr("Could not load likes. Check your Iwara sign-in and retry.",
                                         "未能读取点赞，请检查 Iwara 登录状态后重试。",
                                         "いいねを取得できません。Iwara のログイン状態を確認してください。"))
            for row in rows:
                if not isinstance(row, dict):
                    continue
                item = row.get("video", row)
                if not isinstance(item, dict) or not item.get("id") or sites.site_of_item(item, site) != site:
                    continue
                video = normalize_video({**item, "liked": True})
                if video and matches_rating(video.rating, rating):
                    found.setdefault(video.video_id, video)
            page += 1
            if found or not more or not rows:
                break
    return CollectionPage(list(found.values()), next_page=page if more and rows else None)
