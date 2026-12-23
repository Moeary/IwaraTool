"""Version 9: the subtitle file chosen for a track, and how far its lines are moved."""
from __future__ import annotations

import sqlite3

VERSION = 9
NAME = "keep the subtitles chosen for tracks and their timing"


def upgrade(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS subtitle_choices (
            key TEXT PRIMARY KEY,
            file_id TEXT NOT NULL DEFAULT '',
            shift_ms INTEGER NOT NULL DEFAULT 0
        )
    """)
