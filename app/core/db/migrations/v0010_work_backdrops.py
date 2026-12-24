"""Version 10: the picture chosen for a work's audio player, with its blur and dimming."""
from __future__ import annotations

import sqlite3

VERSION = 10
NAME = "keep the pictures chosen behind works' audio player"


def upgrade(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS work_backdrops (
            work_key TEXT PRIMARY KEY,
            source TEXT NOT NULL DEFAULT '',
            picture TEXT NOT NULL DEFAULT '',
            blur INTEGER NOT NULL DEFAULT -1,
            dim INTEGER NOT NULL DEFAULT -1
        )
    """)
