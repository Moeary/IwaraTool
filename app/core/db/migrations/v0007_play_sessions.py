"""Version 7: each play as it happened (the history page's timeline), and the way to what was played."""
from __future__ import annotations

import sqlite3

VERSION = 7
NAME = "log each play and the pages that led to it"


def upgrade(conn: sqlite3.Connection) -> None:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(play_history)")}
    if "trail" not in columns:
        # JSON [[path, label], …]: the pages opened before the item, oldest first.
        conn.execute("ALTER TABLE play_history ADD COLUMN trail TEXT NOT NULL DEFAULT ''")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS play_sessions (
            id INTEGER PRIMARY KEY,
            key TEXT NOT NULL,
            site TEXT NOT NULL,
            started REAL NOT NULL,
            ended REAL NOT NULL,
            listened_ms INTEGER NOT NULL DEFAULT 0,
            position_ms INTEGER NOT NULL DEFAULT 0,
            part_title TEXT NOT NULL DEFAULT '',
            trail TEXT NOT NULL DEFAULT ''
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS play_sessions_recent ON play_sessions(started DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS play_sessions_key ON play_sessions(key)")
