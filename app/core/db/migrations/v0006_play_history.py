"""Version 6: what was played on this device, for its history page, "continue" rows and resuming a work."""
from __future__ import annotations

import sqlite3

VERSION = 6
NAME = "keep a local play history"


def upgrade(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS play_history (
            key TEXT PRIMARY KEY,
            site TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            author TEXT NOT NULL DEFAULT '',
            cover TEXT NOT NULL DEFAULT '',
            first_played REAL NOT NULL,
            last_played REAL NOT NULL,
            plays INTEGER NOT NULL DEFAULT 1,
            position_ms INTEGER NOT NULL DEFAULT 0,
            duration_ms INTEGER NOT NULL DEFAULT 0,
            finished INTEGER NOT NULL DEFAULT 0,
            listened_ms INTEGER NOT NULL DEFAULT 0,
            part_key TEXT NOT NULL DEFAULT '',
            part_title TEXT NOT NULL DEFAULT '',
            part_index INTEGER NOT NULL DEFAULT 0,
            part_count INTEGER NOT NULL DEFAULT 0
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS play_history_recent ON play_history(last_played DESC)")
