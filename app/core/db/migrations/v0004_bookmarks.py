"""Version 4: local saves and creator shortcuts are independent of downloads and site accounts."""
from __future__ import annotations

import sqlite3

VERSION = 4
NAME = "keep device bookmarks and creators separate for each browsing site"


def upgrade(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS video_bookmarks (
            sequence INTEGER PRIMARY KEY,
            site TEXT NOT NULL,
            video_id TEXT NOT NULL,
            title TEXT NOT NULL,
            creator TEXT NOT NULL,
            cover TEXT NOT NULL,
            published_at TEXT NOT NULL,
            duration REAL NOT NULL,
            views INTEGER NOT NULL,
            likes INTEGER,
            approval_percent INTEGER,
            downloadable INTEGER NOT NULL,
            UNIQUE (site, video_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS creator_bookmarks (
            sequence INTEGER PRIMARY KEY,
            site TEXT NOT NULL,
            creator TEXT NOT NULL,
            UNIQUE (site, creator)
        )
    """)
