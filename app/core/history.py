"""SQLite-backed download history for metadata persistence."""
from __future__ import annotations

import os
import sqlite3
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing
from typing import Any

from ..config import app_config
from ..signal_bus import signal_bus
from .db.migrate import ensure_current
from .download.locations import STORAGE_LINKED, STORAGE_LOCAL, STORAGE_REMOTE, normalize_storage
from .media_identity import normalize_record
from .sqlite_utils import connect as _sqlite_connect

COLUMNS = ("video_id", "source_site", "native_id", "title", "author", "published_at", "likes", "views", "slug",
           "rating", "duration", "comments", "tags_json", "raw_json", "source_url", "file_path", "thumbnail_path",
           "quality", "downloaded_at", "watched_at", "storage", "remote_path")
HEAVY_COLUMNS = frozenset(("tags_json", "raw_json"))
LIGHT_COLUMNS = tuple(column for column in COLUMNS if column not in HEAVY_COLUMNS)
DETAILS = tuple(column for column in COLUMNS if column not in ("downloaded_at", "watched_at"))  # all but the dates
_NUMBERS = frozenset(("views", "duration", "comments"))
_CHUNK = 500  # SQLite limits the parameters of one statement
# What else in this file goes by a downloaded file's key.
_KEYED = (("time_marks", "key"), ("subtitle_choices", "key"), ("play_history", "part_key"))


def _likes(record: dict[str, Any]) -> int | None:
    """An explicit null means the source supplied no count. Older payloads default to zero."""
    value = record.get("likes", 0)
    if value is None:
        return None
    try:
        return int(value or 0)
    except (ValueError, TypeError):
        return 0


def _details(record: dict[str, Any]) -> tuple:
    """The values of ``DETAILS`` for a normalized record."""
    values = []
    for column in DETAILS:
        value = record.get(column)
        if column == "likes":
            value = _likes(record)
        elif column in _NUMBERS:
            try:
                value = int(value or 0)
            except (TypeError, ValueError):
                value = 0
        elif column == "storage":
            value = normalize_storage(value)
        elif column == "remote_path" and normalize_storage(record.get("storage")) != STORAGE_REMOTE:
            value = ""
        else:
            value = str(value or "")
        values.append(value)
    return tuple(values)


def _dates(record: dict[str, Any]) -> tuple[str, str]:
    return str(record.get("downloaded_at", "") or ""), str(record.get("watched_at", "") or "")


def _insert(dates: str) -> str:
    return (f"INSERT INTO downloaded ({', '.join(DETAILS)}, downloaded_at, watched_at) "
            f"VALUES ({', '.join('?' for _ in DETAILS)}, {dates})")


_KEPT_DATES = "COALESCE(NULLIF(?, ''), CURRENT_TIMESTAMP), ?"  # the row's own, else now


def _keys(values: Iterable[Any]) -> list[str]:
    return list(dict.fromkeys(key for value in values if (key := str(value or "").strip())))


def _chunks(keys: list[str]) -> Iterator[tuple[list[str], str]]:
    """Some of the keys at a time, with their placeholders."""
    for start in range(0, len(keys), _CHUNK):
        part = keys[start:start + _CHUNK]
        yield part, ",".join("?" for _ in part)


class DownloadHistory:
    """Thread-safe persistent metadata storage for downloaded videos."""

    # Fields the library may correct by hand (its "Edit details"); paths change through update_file_paths.
    EDITABLE_COLUMNS = ("title", "author", "quality", "published_at")

    def __init__(self, db_path: str | None = None):
        if db_path is None:
            db_path = app_config.history_db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._db_path = db_path
        self._lock = threading.Lock()
        self._init_db()

    def _init_db(self) -> None:
        with closing(_sqlite_connect(self._db_path)) as conn:
            ensure_current(conn, self._db_path)  # db/migrate.py: numbered schema steps

    def _run(self, work: Callable[[sqlite3.Connection], Any]) -> Any:
        """``work`` in one transaction, one at a time.  The table is made again when ``history.db`` was
        deleted while the app runs."""
        def attempt() -> Any:
            self._init_db()
            with closing(_sqlite_connect(self._db_path)) as conn, conn:
                return work(conn)

        with self._lock:
            try:
                return attempt()
            except sqlite3.OperationalError as exc:
                if "no such table" not in str(exc).lower():
                    raise
                return attempt()

    # ── writing ──────────────────────────────────────────────────────────────

    def add_downloaded(self, video_id: str):
        identity = normalize_record({"video_id": video_id})
        if identity is None:
            return
        self._run(lambda conn: conn.execute(
            "INSERT INTO downloaded (video_id, source_site, native_id, source_url, downloaded_at) "
            "VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP) "
            "ON CONFLICT(video_id) DO UPDATE SET downloaded_at=CURRENT_TIMESTAMP",
            (identity["video_id"], identity["source_site"], identity["native_id"], identity["source_url"])))
        signal_bus.history_changed.emit()

    def upsert_downloaded(self, meta: dict[str, Any]):
        """Insert or update metadata for a downloaded video."""
        meta = normalize_record(meta)
        if meta is None:
            return
        changed = ", ".join(f"{column}=excluded.{column}" for column in DETAILS if column != "video_id")
        self._run(lambda conn: conn.execute(
            f"INSERT INTO downloaded ({', '.join(DETAILS)}, downloaded_at) "
            f"VALUES ({', '.join('?' for _ in DETAILS)}, CURRENT_TIMESTAMP) "
            f"ON CONFLICT(video_id) DO UPDATE SET {changed}, downloaded_at=CURRENT_TIMESTAMP", _details(meta)))
        signal_bus.history_changed.emit()

    def import_records(self, rows: list[dict[str, Any]]) -> int:
        """Add records brought from another library (``core/remote/library_import.py``) or from folders on this
        device (``core/asmr/folder_import.py``).

        A new row keeps its dates (``downloaded_at``, ``watched_at``); a video
        already recorded here keeps its row and only takes the "watched" date
        when it has none.  Returns how many rows were added.
        """
        params = [(*_details(meta), *_dates(meta)) for record in rows if (meta := normalize_record(record)) is not None]
        if not params:
            return 0

        def work(conn: sqlite3.Connection) -> int:
            before = conn.execute("SELECT COUNT(*) FROM downloaded").fetchone()[0]
            conn.executemany(_insert(_KEPT_DATES) +
                             " ON CONFLICT(video_id) DO UPDATE SET watched_at=excluded.watched_at "
                             "WHERE COALESCE(downloaded.watched_at, '')='' AND excluded.watched_at<>''", params)
            return conn.execute("SELECT COUNT(*) FROM downloaded").fetchone()[0] - before

        added = self._run(work)
        signal_bus.history_changed.emit()
        return int(added)

    def replace_records(self, rows: list[tuple[str, dict[str, Any]]]) -> None:
        """Write each record in the place of the row under the key before it (its own, or one it had until
        now).  A new key takes along what is kept by the old one: marked moments, the subtitles chosen."""
        params = [(str(old), (*_details(meta), *_dates(meta))) for old, record in rows
                  if (meta := normalize_record(record)) is not None]
        if not params:
            return

        def work(conn: sqlite3.Connection) -> None:
            for old, values in params:
                new = values[0]
                conn.execute("DELETE FROM downloaded WHERE video_id IN (?, ?)", (old, new))
                conn.execute(_insert(_KEPT_DATES), values)
                if new == old:
                    continue
                for table, column in _KEYED:
                    conn.execute(f"UPDATE OR IGNORE {table} SET {column}=? WHERE {column}=?", (new, old))
                group, _dash, part = old.rpartition("-")  # a subtitle is named by its number within its work
                conn.execute("UPDATE subtitle_choices SET file_id=? WHERE file_id=? AND key >= ? AND key < ?",
                             (new.rpartition("-")[2], part, group + "-", group + "."))

        self._run(work)
        signal_bus.history_changed.emit()

    def set_watched(self, video_ids: list[str], watched: bool = True) -> int:
        """Stamp (or clear) when the videos were last played; returns how many rows changed."""
        value = "CURRENT_TIMESTAMP" if watched else "''"
        return self._change(f"UPDATE downloaded SET watched_at={value} WHERE video_id IN ", video_ids)

    def remove(self, video_id: str):
        self.remove_many([video_id])

    def remove_many(self, video_ids: list[str]) -> int:
        """Remove several history records in one SQLite transaction."""
        return self._change("DELETE FROM downloaded WHERE video_id IN ", video_ids)

    def _change(self, statement: str, video_ids: list[str]) -> int:
        """Run ``statement`` for the rows of ``video_ids``; how many it changed."""
        keys = _keys(video_ids)
        if not keys:
            return 0
        changed = self._run(lambda conn: sum(max(0, int(conn.execute(f"{statement}({marks})", part).rowcount or 0))
                                             for part, marks in _chunks(keys)))
        if changed:
            signal_bus.history_changed.emit()
        return changed

    def update_file_paths(
        self,
        video_id: str,
        *,
        file_path: str,
        thumbnail_path: str = "",
    ):
        """Update stored local paths after file operations.

        A local file path makes a row of the aria2 host's a local one again (a
        repair or rename always works on a file on this machine).
        """
        video_id = str(video_id or "").strip()
        if not video_id:
            return
        local = (f", storage=CASE storage WHEN '{STORAGE_LINKED}' THEN storage ELSE '{STORAGE_LOCAL}' END, remote_path=''"
                 if str(file_path or "").strip() else "")
        self._run(lambda conn: conn.execute(
            f"UPDATE downloaded SET file_path=?, thumbnail_path=?{local} WHERE video_id=?",
            (file_path, thumbnail_path, video_id)))
        signal_bus.history_changed.emit()

    def update_details(self, video_id: str, fields: dict[str, Any]) -> bool:
        """Set some of ``EDITABLE_COLUMNS`` on one row; False when nothing changed or the row is gone."""
        video_id = str(video_id or "").strip()
        values = {key: str(value or "").strip() for key, value in fields.items() if key in self.EDITABLE_COLUMNS}
        if not video_id or not values:
            return False
        assignments = ", ".join(f"{key}=?" for key in values)
        changed = self._run(lambda conn: int(conn.execute(
            f"UPDATE downloaded SET {assignments} WHERE video_id=?", (*values.values(), video_id)).rowcount or 0) > 0)
        if changed:
            signal_bus.history_changed.emit()
        return changed

    def sync_with_download_folder(self, download_root: str) -> dict[str, int]:
        """Remove DB records whose files are gone or outside the download root.

        Returns a small stats dict with kept/removed/missing/outside counts.
        """
        root = os.path.abspath(download_root or "")
        removed_ids: list[str] = []
        stats = {"kept": 0, "removed": 0, "missing": 0, "outside": 0}

        def standing(record: dict[str, Any]) -> str:
            storage = normalize_storage(record.get("storage"))
            file_path = str(record.get("file_path", "") or "").strip()
            if storage == STORAGE_REMOTE:
                return "kept"  # on the aria2 host: this machine cannot tell whether it is gone
            if not file_path or not os.path.isfile(file_path):
                return "missing"
            if storage == STORAGE_LINKED:
                return "kept"  # in a folder of its owner's
            try:
                inside_root = os.path.commonpath([root, os.path.abspath(file_path)]) == root
            except ValueError:
                inside_root = False
            return "kept" if inside_root else "outside"

        for record in self.list_records():
            video_id = str(record.get("video_id", "") or "").strip()
            if not video_id:
                continue
            found = standing(record)
            stats[found] += 1
            if found != "kept":
                removed_ids.append(video_id)
        stats["removed"] = self.remove_many(removed_ids)
        return stats

    # ── reading ──────────────────────────────────────────────────────────────

    def _rows(self, statement: str, params: Iterable[Any] = ()) -> list[tuple]:
        return self._run(lambda conn: conn.execute(statement, tuple(params)).fetchall())

    def is_downloaded(self, video_id: str) -> bool:
        return bool(self._rows("SELECT 1 FROM downloaded WHERE video_id=?", (video_id,)))

    def get_record(self, video_id: str, *, include_raw: bool = False) -> dict[str, Any] | None:
        """Return one history row as a dict."""
        key = str(video_id or "").strip()
        return self.get_records([key], include_raw=include_raw).get(key) if key else None

    def get_records(
        self, video_ids: list[str], *, include_raw: bool = False
    ) -> dict[str, dict[str, Any]]:
        """Return history rows keyed by video_id for a batch of ids."""
        keys = _keys(video_ids)
        if not keys:
            return {}
        columns = COLUMNS if include_raw else LIGHT_COLUMNS

        def work(conn: sqlite3.Connection) -> list[tuple]:
            return [row for part, marks in _chunks(keys) for row in conn.execute(
                f"SELECT {', '.join(columns)} FROM downloaded WHERE video_id IN ({marks})", part)]

        return {str(row[0] or ""): dict(zip(columns, row)) for row in self._run(work)}

    def get_part_records(self, keys: list[str]) -> dict[str, list[dict[str, Any]]]:
        """Records filed under ``<key>-…`` (an ASMR.one work's files), keyed by ``key``."""
        columns = ("video_id", "file_path", "storage", "remote_path")
        wanted = _keys(keys)
        if not wanted:
            return {}

        def work(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
            # A range on the primary key ("-" is followed by "."): an index search, not a scan.
            found = {key: conn.execute(f"SELECT {', '.join(columns)} FROM downloaded "
                                       "WHERE video_id >= ? AND video_id < ?", (key + "-", key + ".")).fetchall()
                     for key in wanted}
            return {key: [dict(zip(columns, row)) for row in rows] for key, rows in found.items() if rows}

        return self._run(work)

    def list_records(self, *, include_raw: bool = False) -> list[dict[str, Any]]:
        """Return all history rows, newest first."""
        columns = COLUMNS if include_raw else LIGHT_COLUMNS
        return [dict(zip(columns, row)) for row in self._rows(
            f"SELECT {', '.join(columns)} FROM downloaded ORDER BY downloaded_at DESC")]

    def all_ids(self) -> list[str]:
        return [row[0] for row in self._rows("SELECT video_id FROM downloaded ORDER BY downloaded_at DESC")]

    def recorded_file_paths(self) -> set[str]:
        """Every file a library record points at, as ``normcase`` of both its absolute and its real path."""
        paths = [str(row[0]) for row in self._rows("SELECT file_path FROM downloaded WHERE file_path <> ''")]
        # Both spellings: a linked folder may point elsewhere by the time a caller compares.
        return {os.path.normcase(p) for path in paths for p in (os.path.abspath(path), os.path.realpath(path))}

    def tags_by_id(self) -> dict[str, list[str]]:
        """Every row's saved Iwara tags (``tags_json``), without loading the heavy ``raw_json``."""
        from .nfo import parse_tags

        rows = self._rows("SELECT video_id, tags_json FROM downloaded WHERE tags_json != ''")
        return {str(video_id): tags for video_id, tags_json in rows if (tags := parse_tags(str(tags_json or "")))}
