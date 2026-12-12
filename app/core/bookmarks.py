"""Public video cards and creator names saved by the user, never an account or a download queue."""
from __future__ import annotations

import sqlite3
import threading
from collections.abc import Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from . import providers, site as sites
from .db.migrate import ensure_current
from .rating import api_rating
from .search.models import SearchVideo
from .search.personal import CollectionPage
from .sqlite_utils import connect


def _casefold(value: object) -> str:
    return str(value or "").casefold()


@dataclass(frozen=True)
class BookmarkIndex:
    videos: frozenset[str] = frozenset()
    creators: tuple[str, ...] = ()


class Bookmarks:
    """Native profiles use their own history.db even when connected to a NAS.

    A server UI gets one memory-only database per browser session. Never put
    a web visitor's choices in the server's shared library or preferences.
    """

    def __init__(self, site: str, db_path: str | None):
        self.site = providers.BROWSE_SITES[site]
        self._path = db_path
        self._memory: sqlite3.Connection | None = None
        self._lock = threading.Lock()

    @contextmanager
    def _db(self):
        with self._lock:
            if self._path is None:
                if self._memory is None:
                    self._memory = sqlite3.connect(":memory:", check_same_thread=False)
                ensure_current(self._memory, ":memory:")
                with self._memory as conn:
                    yield conn
            else:
                Path(self._path).parent.mkdir(parents=True, exist_ok=True)
                with closing(connect(self._path)) as conn:
                    ensure_current(conn, self._path)
                    with conn:
                        yield conn

    def close(self):
        if self._path is not None:
            return  # Native connections close in their worker. Don't wait for a disk write on the UI thread.
        with self._lock:
            if self._memory is not None:
                self._memory.close()
                self._memory = None

    def index(self) -> BookmarkIndex:
        params = (self.site.key,)
        with self._db() as conn:
            videos = conn.execute("SELECT video_id FROM video_bookmarks WHERE site=?", params)
            creators = conn.execute("SELECT creator FROM creator_bookmarks WHERE site=? ORDER BY sequence DESC", params)
            return BookmarkIndex(frozenset(row[0] for row in videos), tuple(row[0] for row in creators))

    def follow(self, name: str, wanted: bool) -> None:
        name = name.strip()
        if not name or not name.isprintable():
            raise ValueError("Invalid creator")
        with self._db() as conn:
            if wanted:
                conn.execute("INSERT OR IGNORE INTO creator_bookmarks(site, creator) VALUES (?, ?)", (self.site.key, name))
            else:
                conn.execute("DELETE FROM creator_bookmarks WHERE site=? AND creator=?", (self.site.key, name))

    def _cover(self, url: str) -> str:
        # Strip tracking and expiring query strings. A restored backup is untrusted too.
        if self.site.provider == providers.IWARA:
            try:
                parsed = urlsplit(url or "")
            except ValueError:
                return ""
            if (parsed.scheme != "https" or parsed.netloc.lower() not in {"i.iwara.tv", "files.iwara.tv", "filesq.iwara.tv"}
                    or not parsed.path.startswith("/image/") or ".." in parsed.path):
                return ""
            if not parsed.path.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".avif")):
                return ""
            return "https://i.iwara.tv" + parsed.path
        check = self.site.media_keys.cover_url if self.site.media_keys else None
        cover = check(url).partition("?")[0].partition("#")[0] if check else ""
        return "" if cover.lower().endswith((".mp4", ".m3u8")) else cover

    def _valid_key(self, key: str) -> bool:
        if self.site.provider == providers.IWARA:
            return sites.is_post_id(key)
        return bool(self.site.media_keys and self.site.media_keys.native_id(key))

    def accepts(self, video: SearchVideo) -> bool:
        if not self._valid_key(video.video_id):
            return False
        if self.site.provider == providers.IWARA:
            return (video.source_kind == providers.IWARA
                    and sites.site_of_item(video, self.site.key) == self.site.key
                    and not any(item.media_keys.is_site_url(video.source_url) for item in providers.MEDIA_SITES))
        return True

    def save(self, video: SearchVideo, wanted: bool) -> int:
        return self.save_many((video,), wanted)

    def save_many(self, videos: Sequence[SearchVideo], wanted: bool) -> int:
        """Change one selection atomically. Existing saves keep their position."""
        if not all(self.accepts(video) for video in videos):
            raise ValueError("The video belongs to a different site")
        with self._db() as conn:
            if not wanted:
                return conn.executemany(
                    "DELETE FROM video_bookmarks WHERE site=? AND video_id=?",
                    ((self.site.key, video.video_id) for video in videos),
                ).rowcount
            # The list reads newest first. Insert backwards to preserve visible grid order.
            # No raw metadata, HTML, playable files, account state or relative timestamps.
            return conn.executemany("""
                INSERT OR IGNORE INTO video_bookmarks
                (site, video_id, title, creator, cover, published_at, duration, views, likes, approval_percent,
                 downloadable, username, rating)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, ((self.site.key, video.video_id, video.title, video.author_name or video.author_username,
                   self._cover(video.thumbnail_url), video.published_at, video.duration, video.views,
                   video.like_count, video.approval_percent, video.downloadable, video.author_username,
                   self.site.fixed_rating or api_rating(video.rating)) for video in reversed(videos))).rowcount

    def saved(self, page: int, size: int = 60, *, rating: str = "", query: str = "") -> CollectionPage:
        # Fixed-rating sites have no per-video rating in version 4 profiles.
        selected = "" if self.site.fixed_rating else api_rating(rating)
        with self._db() as conn:
            conn.row_factory = sqlite3.Row
            # SQLite's lower() is ASCII-only. Treat '%' and '_' literally in artist names.
            conn.create_function("casefold", 1, _casefold, deterministic=True)
            rows = conn.execute("""
                SELECT * FROM video_bookmarks
                WHERE site=:site AND (:rating='' OR rating=:rating)
                  AND (:query='' OR instr(casefold(title), :query) OR instr(casefold(creator), :query)
                       OR instr(casefold('@' || username), :query) OR instr(casefold(video_id), :query))
                ORDER BY sequence DESC LIMIT :size OFFSET :start
            """, dict(site=self.site.key, rating=selected, query=query.strip().casefold(),
                      size=size + 1, start=page * size)).fetchall()
        videos = []
        for row in rows[:size]:
            key = row["video_id"]
            if not self._valid_key(key):
                continue
            url = (self.site.media_keys.watch_url(key) if self.site.media_keys else
                   sites.video_url(key, self.site.key))
            rating = self.site.fixed_rating or row["rating"]
            username = row["username"] or (row["creator"] if self.site.fixed_rating else "")
            videos.append(SearchVideo(
                video_id=key, source_kind=self.site.provider, download_video_id=key,
                source_url=url, title=row["title"],
                author_name=row["creator"], author_username=username, rating=rating,
                thumbnail_url=self._cover(row["cover"]), published_at=row["published_at"], duration=row["duration"],
                views=row["views"], likes=row["likes"] or 0, likes_known=row["likes"] is not None,
                approval_percent=row["approval_percent"], downloadable=bool(row["downloadable"]),
            ))
        return CollectionPage(videos, next_page=page + 1 if len(rows) > size else None)
