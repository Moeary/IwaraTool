"""Keep Iwara's stable author handle and filter local saves before paging."""
from __future__ import annotations

import sqlite3

from .baseline import columns

VERSION = 5
NAME = "store the creator username and content rating on saved videos"


def upgrade(conn: sqlite3.Connection) -> None:
    existing = columns(conn, "video_bookmarks")
    for field in ("username", "rating"):
        if field not in existing:
            conn.execute(f"ALTER TABLE video_bookmarks ADD COLUMN {field} TEXT NOT NULL DEFAULT ''")
    conn.execute("CREATE INDEX IF NOT EXISTS bookmarks_by_site ON video_bookmarks(site, sequence DESC)")
