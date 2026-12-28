"""What a result card shows, from any source.

One shape for search, home, subscriptions, author pages and the library's
cover view, so every card reads the same: cover with duration, title (two
lines), an author line and one meta line.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...core import dlsite, hanime1
from ...core.search.models import IWARA_IMAGE_SOURCE_KIND, SearchAuthor, SearchPlaylist, SearchVideo
from ...core.search.normalize import full_cover_url, small_cover_url
from ...i18n import tr
from ..formatting import _format_count, _format_duration, short_date
from ..search.download_status import iwara_history_id
from ..search.queueing import is_queueable
from .cover_quality import choose_cover

_MEDIA_SERVERS = ("jellyfin", "emby")
_NAMED = (hanime1.SOURCE, "asmr", dlsite.SOURCE, *_MEDIA_SERVERS)  # sites without Iwara's @user names
KIND_VIDEO = "video"
KIND_IMAGE = "image"
KIND_AUTHOR = "author"
KIND_PLAYLIST = "playlist"


@dataclass(frozen=True, slots=True)
class CardView:
    key: str  # unique within one result list: "video:<id>", "author:<id>"…
    kind: str
    title: str
    subtitle: str = ""  # the author line
    meta: str = ""  # views · likes · date
    duration: str = ""
    cover_kind: str = "video"  # image cache bucket
    cover_key: str = ""
    cover_url: str = ""
    cover_local: str = ""
    round_cover: bool = False  # avatars
    selectable: bool = True
    history_id: str = ""  # the Iwara video ID for download-status lookups ("" until known)
    tooltip: str = ""
    cover_full_url: str = ""  # higher-resolution URL when supplied by the source

    @property
    def display_cover(self) -> tuple[str, str]:
        """Current browsing preference, including for previously constructed cards."""
        return choose_cover(self.cover_url, self.cover_full_url)


def stats_text(views: int, likes: int, date: str = "") -> str:
    if not views and not likes:
        return short_date(date)  # records without counts (stored subscription items): "0 views" would mislead
    stats = tr(
        f"{_format_count(views)} views · {_format_count(likes)} likes",
        f"{_format_count(views)} 播放 · {_format_count(likes)} 点赞",
        f"{_format_count(views)} 再生 · {_format_count(likes)} いいね",
    )
    return f"{stats} · {short_date(date)}" if date else stats


def author_line(username: str, name: str = "") -> str:
    if name and username and name != username:
        return f"{name} @{username}"
    if username:
        return f"@{username}"
    return name or tr("Unknown author", "未知作者", "作者不明")


def _purchase(video: SearchVideo) -> dict:
    info = video.raw.get("dlsite") if isinstance(video.raw, dict) else None
    return info if isinstance(info, dict) else {}


def not_played_online(video: SearchVideo) -> bool:
    """DLsite says that this work cannot be listened to on DLsite Play."""
    return _purchase(video).get("playable") is False


def _purchase_stats(video: SearchVideo) -> str:
    """DLsite Play: music or not, when it was bought (a saved card: released) and the product code."""
    info = _purchase(video)
    bought = short_date(info.get("bought"))
    parts = []
    if info.get("kind") == "MUS":
        parts.append(tr("Music", "音乐", "音楽"))
    if not_played_online(video):
        parts.append(tr("Not playable online", "不支持在线收听", "オンライン再生不可"))
    parts.append(tr(f"Bought {bought}", f"{bought} 购入", f"{bought} 購入") if bought else short_date(video.published_at))
    parts.append(video.slug or dlsite.parse_key(video.video_id)[0])
    return " · ".join(part for part in parts if part)


def _work_stats(video: SearchVideo) -> str:
    """ASMR.one: RJ code, average rating and release date."""
    info = video.raw.get("asmr") if isinstance(video.raw, dict) else None
    info = info if isinstance(info, dict) else {}
    from ...core import asmr

    parts = [video.slug or asmr.rj_code(asmr.native_id(video.video_id))]
    if info.get("rating"):
        parts.append(f"★{float(info['rating']):.2f}")
    if info.get("has_subtitle"):
        parts.append(tr("Subtitles", "字幕", "字幕"))
    parts.append(short_date(video.published_at))
    return " · ".join(part for part in parts if part)


def _media_server_stats(video: SearchVideo) -> str:
    """Jellyfin / Emby: what it is, its year, how far it was watched or how much it holds."""
    from ...core.mediaserver.models import collection_label, type_label

    info = video.raw.get("mediaserver") if isinstance(video.raw, dict) else None
    info = info if isinstance(info, dict) else {}
    kind = str(info.get("type") or "")
    parts = [collection_label(str(info.get("collection") or "")) if kind == "CollectionFolder" else type_label(kind)]
    if info.get("year"):
        parts.append(str(info["year"]))
    elif video.published_at and kind not in ("Folder", "CollectionFolder", "Person", "Genre", "Studio"):
        parts.append(short_date(video.published_at))
    count = int(info.get("count") or 0)
    if info.get("folder") and count:
        parts.append(tr(f"{count} items", f"{count} 项", f"{count} 件"))
    progress = float(info.get("progress") or 0)
    if info.get("played"):
        parts.append(tr("Watched", "已看", "視聴済み"))
    elif 0 < progress < 100:
        parts.append(tr(f"{progress:.0f}% watched", f"已看 {progress:.0f}%", f"{progress:.0f}% 視聴"))
    elif info.get("unplayed"):
        unplayed = int(info["unplayed"])
        parts.append(tr(f"{unplayed} unwatched", f"{unplayed} 未看", f"未視聴 {unplayed}"))
    return " · ".join(part for part in parts if part)


def _video_stats(video: SearchVideo) -> str:
    if video.source_kind == "asmr":
        return _work_stats(video)
    if video.source_kind == dlsite.SOURCE:
        return _purchase_stats(video)
    if video.source_kind in _MEDIA_SERVERS:
        return _media_server_stats(video)
    if video.source_kind != hanime1.SOURCE:
        return stats_text(video.views, video.likes, video.published_at)
    parts = []
    if video.views:
        count = _format_count(video.views)
        parts.append(tr(f"{count} views", f"{count} 播放", f"{count} 再生"))
    if video.approval_percent is not None:
        ratio = f"{video.approval_percent}%"
        parts.append(tr(f"{ratio} positive", f"好评 {ratio}", f"高評価 {ratio}"))
    elif video.likes_known:
        likes = _format_count(video.likes)
        parts.append(tr(f"{likes} likes", f"{likes} 点赞", f"{likes} いいね"))
    when = short_date(video.published_at) or video.published_ago
    if when:
        parts.append(when)
    return " · ".join(parts)


def video_card(video: SearchVideo) -> CardView:
    image = video.source_kind == IWARA_IMAGE_SOURCE_KIND
    full = video.thumbnail_url
    if video.source_kind == "asmr" and isinstance(video.raw, dict):
        info = video.raw.get("asmr")
        if isinstance(info, dict) and isinstance(info.get("cover"), str) and info["cover"]:
            full = info["cover"]
    return CardView(
        key=f"video:{video.video_id}",
        kind=KIND_IMAGE if image else KIND_VIDEO,
        title=video.title or video.video_id,
        subtitle=((video.author_name or video.author_username) if video.source_kind in _NAMED
                  else author_line(video.author_username, video.author_name)),
        meta=_video_stats(video),
        duration=_format_duration(video.duration) if video.duration else "",
        cover_kind="video",
        cover_key=video.video_id,
        cover_url=small_cover_url(video.thumbnail_url),
        cover_full_url=full,
        selectable=is_queueable({"kind": "video", "data": video}),
        history_id=iwara_history_id(video),
        tooltip=video.title,
    )


def author_card(author: SearchAuthor) -> CardView:
    count = int(author.video_count or 0)
    return CardView(
        key=f"author:{author.author_id}",
        kind=KIND_AUTHOR,
        title=author.name or author.username,
        subtitle=f"@{author.username}" if author.username else str(author.raw.get("role") or ""),
        meta=tr(f"{count} videos", f"{count} 个视频", f"動画 {count} 件") if count else (author.joined_at or "")[:10],
        cover_kind="avatar",
        cover_key=author.author_id,
        cover_url=author.avatar_url,
        round_cover=True,
        selectable=False,
        tooltip=author.bio[:200] if author.bio else "",
    )


def playlist_card(playlist: SearchPlaylist) -> CardView:
    count = int(playlist.video_count or 0)
    return CardView(
        key=f"playlist:{playlist.playlist_id}",
        kind=KIND_PLAYLIST,
        title=playlist.title or playlist.playlist_id,
        subtitle=author_line(playlist.author_username, playlist.author_name),
        meta=tr(f"{count} videos", f"{count} 个视频", f"動画 {count} 件"),
        cover_kind="playlist",
        cover_key=playlist.playlist_id,
        cover_url=small_cover_url(playlist.thumbnail_url),
        cover_full_url=full_cover_url(playlist.thumbnail_url),  # (search rows carry the small one)
        selectable=True,
        tooltip=playlist.title,
    )


def card_for(item: Any) -> CardView | None:
    if isinstance(item, SearchVideo):
        return video_card(item)
    if isinstance(item, SearchAuthor):
        return author_card(item)
    if isinstance(item, SearchPlaylist):
        return playlist_card(item)
    return None
