"""Version 3: retain each library record's site and native post ID independently of its file."""
from __future__ import annotations

import sqlite3

from ...media_identity import normalize_record

VERSION = 3
NAME = "record the source site and native ID of downloaded videos"


def upgrade(conn: sqlite3.Connection) -> None:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(downloaded)")}
    for name in ("source_site", "native_id"):
        if name not in columns:
            conn.execute(f"ALTER TABLE downloaded ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
    # Keep the primary key and all user metadata intact. A downgrade may have added rows with empty fields.
    cursor = conn.execute(
        "SELECT rowid, video_id, source_url, raw_json, source_site FROM downloaded "
        "WHERE source_site='' OR native_id='' ORDER BY rowid"
    )
    while rows := cursor.fetchmany(128):
        params = []
        for rowid, key, url, raw, site in rows:
            row = normalize_record({"video_id": key, "source_url": url, "raw_json": raw, "source_site": site})
            if row and row["video_id"] == key:
                params.append((row["source_site"], row["native_id"], row["source_url"], rowid))
        conn.executemany("UPDATE downloaded SET source_site=?, native_id=?, source_url=? WHERE rowid=?", params)
    conn.execute("CREATE INDEX IF NOT EXISTS downloaded_by_site ON downloaded(source_site, native_id)")
