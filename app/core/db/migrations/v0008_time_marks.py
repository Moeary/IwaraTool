"""Version 8: moments marked in a video or a track, to come back to."""
from __future__ import annotations

import sqlite3

VERSION = 8
NAME = "keep moments marked in videos and tracks"


def upgrade(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS time_marks (
            id INTEGER PRIMARY KEY,
            key TEXT NOT NULL,
            position_ms INTEGER NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created REAL NOT NULL,
            UNIQUE(key, position_ms)
        )
    """)
