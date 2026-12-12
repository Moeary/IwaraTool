"""Public video cards and creator names saved by the user, never an account or a download queue."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import providers
from .db.migrate import ensure_current
from .search.models import SearchVideo
from .search.personal import CollectionPage
from .sqlite_utils import connect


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
        if not self.site.media_keys:
            raise ValueError("This site has no portable media keys")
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
        check = self.site.media_keys.cover_url
        cover = check(url).partition("?")[0].partition("#")[0] if check else ""
        return "" if cover.lower().endswith((".mp4", ".m3u8")) else cover

    def save(self, video: SearchVideo, wanted: bool) -> None:
        key = video.video_id
        if not self.site.media_keys.native_id(key):
            raise ValueError("The video belongs to a different site")
        with self._db() as conn:
            if not wanted:
                conn.execute("DELETE FROM video_bookmarks WHERE site=? AND video_id=?", (self.site.key, key))
                return
            # No raw metadata, HTML, playable files, account state or relative timestamps.
            conn.execute("""
                INSERT OR IGNORE INTO video_bookmarks
                (site, video_id, title, creator, cover, published_at, duration, views, likes, approval_percent, downloadable)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (self.site.key, key, video.title, video.author_name or video.author_username,
                  self._cover(video.thumbnail_url), video.published_at, video.duration, video.views,
                  video.like_count, video.approval_percent, video.downloadable))

    def saved(self, page: int, size: int = 60) -> CollectionPage:
        with self._db() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT * FROM video_bookmarks WHERE site=? ORDER BY sequence DESC LIMIT ? OFFSET ?
            """, (self.site.key, size + 1, page * size)).fetchall()
        videos = []
        for row in rows[:size]:
            key = row["video_id"]
            if not self.site.media_keys.native_id(key):
                continue
            videos.append(SearchVideo(
                video_id=key, source_kind=self.site.provider, download_video_id=key,
                source_url=self.site.media_keys.watch_url(key), title=row["title"],
                author_name=row["creator"], author_username=row["creator"], rating=self.site.fixed_rating,
                thumbnail_url=self._cover(row["cover"]), published_at=row["published_at"], duration=row["duration"],
                views=row["views"], likes=row["likes"] or 0, likes_known=row["likes"] is not None,
                approval_percent=row["approval_percent"], downloadable=bool(row["downloadable"]),
            ))
        return CollectionPage(videos, next_page=page + 1 if len(rows) > size else None)
