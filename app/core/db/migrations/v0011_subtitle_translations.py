"""Version 11: subtitle lines translated with the listener's own API key."""
from __future__ import annotations

import sqlite3

VERSION = 11
NAME = "keep the translations of subtitles"


def upgrade(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS subtitle_translations (
            lines_key TEXT NOT NULL,
            language TEXT NOT NULL,
            texts TEXT NOT NULL,
            model TEXT NOT NULL DEFAULT '',
            updated REAL NOT NULL DEFAULT 0,
            PRIMARY KEY (lines_key, language)
        )
    """)
