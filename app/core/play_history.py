"""What was played on this device: a local history, never sent anywhere.

One row per video, ASMR.one work or media server item (``key``): when it was played first and last,
how often, where it stopped (for a work: which track, and where in it), whether it was played to
the end, and how long was listened in all. The history page, the "Continue" rows on Home and a
work's "Continue listening" read it; Settings can pause it, leave sites out or clear it.

Like ``bookmarks.Bookmarks``: a native app keeps it in its own ``history.db`` (also when connected to
a NAS); a server UI gets one memory-only database per browser session.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from .db.migrate import ensure_current
from .sqlite_utils import connect

KEEP = 5000  # rows kept; the oldest go first
KEEP_SESSIONS = 20000
TRAIL_STEPS = 5  # pages kept on the way to an item


def trail_json(trail) -> str:
    steps = [[str(path), str(label)] for path, label in list(trail or ())[-TRAIL_STEPS:] if path]
    return json.dumps(steps, ensure_ascii=False) if steps else ""


def parse_trail(text: str) -> tuple[tuple[str, str], ...]:
    try:
        data = json.loads(text) if text else []
    except (TypeError, ValueError):
        return ()
    return tuple((str(step[0]), str(step[1])) for step in data
                 if isinstance(step, list) and len(step) == 2 and step[0])
FINISHED_SHARE = 0.95  # past this share of its length a video counts as played to the end
MIN_RESUME_MS = 30_000  # less than this in, nothing worth continuing


@dataclass(frozen=True)
class Entry:
    key: str
    site: str
    title: str = ""
    author: str = ""
    cover: str = ""
    first_played: float = 0.0
    last_played: float = 0.0
    plays: int = 0
    position_ms: int = 0
    duration_ms: int = 0
    finished: bool = False
    listened_ms: int = 0
    part_key: str = ""  # a work's last track
    part_title: str = ""
    part_index: int = 0
    part_count: int = 0
    trail: tuple[tuple[str, str], ...] = ()  # (path, label) of the pages that led to it, oldest first

    @property
    def resumable(self) -> bool:
        """Stopped somewhere worth coming back to."""
        if self.finished:
            return False
        if self.part_count > 1 and self.part_index > 0:
            return True  # a work some tracks in
        return self.position_ms >= MIN_RESUME_MS and (not self.duration_ms or self.position_ms < self.duration_ms * FINISHED_SHARE)

    @property
    def share(self) -> float:
        """How far in, 0–1 (a work: by tracks, then within the track)."""
        if self.finished:
            return 1.0
        within = self.position_ms / self.duration_ms if self.duration_ms else 0.0
        if self.part_count > 1:
            return min(1.0, (self.part_index + within) / self.part_count)
        return min(1.0, within)


_COLUMNS = ("key", "site", "title", "author", "cover", "first_played", "last_played", "plays", "position_ms",
            "duration_ms", "finished", "listened_ms", "part_key", "part_title", "part_index", "part_count", "trail")


def _entry(row) -> Entry:
    data = dict(zip(_COLUMNS, row))
    data["finished"] = bool(data["finished"])
    data["trail"] = parse_trail(data["trail"])
    return Entry(**data)


@dataclass(frozen=True)
class Session:
    """One play: from when to when, how much of it was really played, and the way to it."""
    id: int
    key: str
    site: str
    started: float
    ended: float
    listened_ms: int = 0
    position_ms: int = 0
    part_title: str = ""
    trail: tuple[tuple[str, str], ...] = ()
    title: str = ""
    author: str = ""
    cover: str = ""
    duration_ms: int = 0


class PlayHistory:
    def __init__(self, db_path: str | None):
        self._path = db_path
        self._memory: sqlite3.Connection | None = None
        self._lock = threading.Lock()

    @contextmanager
    def _db(self):
        with self._lock:
            if self._path is None:
                if self._memory is None:
                    self._memory = sqlite3.connect(":memory:", check_same_thread=False)
                ensure_current(self._memory, ":memory:")
                with self._memory as conn:
                    yield conn
            else:
                Path(self._path).parent.mkdir(parents=True, exist_ok=True)
                with closing(connect(self._path)) as conn:
                    ensure_current(conn, self._path)
                    with conn:
                        yield conn

    # ── writing ──────────────────────────────────────────────────────────────

    def started(self, key: str, site: str, *, title: str = "", author: str = "", cover: str = "",
                trail=(), now: float | None = None) -> None:
        """A play began: counted once, logged as a session, and the item moves to the top. Empty fields
        (and an empty ``trail``) keep what is known."""
        if not key:
            return
        now = time.time() if now is None else now
        way = trail_json(trail)
        with self._db() as conn:
            conn.execute("""
                INSERT INTO play_history(key, site, title, author, cover, first_played, last_played, plays, trail)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                ON CONFLICT(key) DO UPDATE SET
                    site=excluded.site, last_played=excluded.last_played, plays=plays + 1, finished=0,
                    title=CASE WHEN excluded.title != '' THEN excluded.title ELSE title END,
                    author=CASE WHEN excluded.author != '' THEN excluded.author ELSE author END,
                    cover=CASE WHEN excluded.cover != '' THEN excluded.cover ELSE cover END,
                    trail=CASE WHEN excluded.trail != '' THEN excluded.trail ELSE trail END
            """, (key, site, title, author, cover, now, now, way))
            if not way:  # the session keeps the item's known way to it
                row = conn.execute("SELECT trail FROM play_history WHERE key=?", (key,)).fetchone()
                way = row[0] if row else ""
            conn.execute("INSERT INTO play_sessions(key, site, started, ended, trail) VALUES (?, ?, ?, ?, ?)",
                         (key, site, now, now, way))
            conn.execute("""
                DELETE FROM play_history WHERE key IN (
                    SELECT key FROM play_history ORDER BY last_played DESC LIMIT -1 OFFSET ?)
            """, (KEEP,))
            conn.execute("DELETE FROM play_sessions WHERE id IN (SELECT id FROM play_sessions ORDER BY id DESC "
                         "LIMIT -1 OFFSET ?)", (KEEP_SESSIONS,))

    def progress(self, key: str, position_ms: int, duration_ms: int, *, listened_ms: int = 0,
                 part: tuple[str, str, int, int] | None = None, finished: bool | None = None,
                 now: float | None = None) -> None:
        """Where it is now (only for an item already started). ``part``: a work's (track key, title,
        index, count). ``finished`` None: decided by the position (a video near its end)."""
        if not key:
            return
        now = time.time() if now is None else now
        if finished is None:
            finished = bool(duration_ms) and position_ms >= duration_ms * FINISHED_SHARE and (
                part is None or part[2] >= part[3] - 1)
        fields = ["position_ms=?", "duration_ms=?", "listened_ms=listened_ms + ?", "last_played=?", "finished=?"]
        values: list = [max(0, int(position_ms)), max(0, int(duration_ms)), max(0, int(listened_ms)), now, int(finished)]
        if part is not None:
            fields += ["part_key=?", "part_title=?", "part_index=?", "part_count=?"]
            values += [part[0], part[1], int(part[2]), int(part[3])]
        with self._db() as conn:
            conn.execute(f"UPDATE play_history SET {', '.join(fields)} WHERE key=?", (*values, key))
            conn.execute("""
                UPDATE play_sessions SET ended=?, listened_ms=listened_ms + ?, position_ms=?,
                    part_title=CASE WHEN ? != '' THEN ? ELSE part_title END
                WHERE id=(SELECT MAX(id) FROM play_sessions WHERE key=?)
            """, (now, max(0, int(listened_ms)), max(0, int(position_ms)), part[1] if part else "",
                  part[1] if part else "", key))

    def delete(self, keys) -> None:
        keys = [key for key in keys if key]
        if not keys:
            return
        with self._db() as conn:
            conn.executemany("DELETE FROM play_history WHERE key=?", [(key,) for key in keys])
            conn.executemany("DELETE FROM play_sessions WHERE key=?", [(key,) for key in keys])

    def clear(self, site: str = "") -> int:
        with self._db() as conn:
            if site:
                conn.execute("DELETE FROM play_sessions WHERE site=?", (site,))
                return conn.execute("DELETE FROM play_history WHERE site=?", (site,)).rowcount
            conn.execute("DELETE FROM play_sessions")
            return conn.execute("DELETE FROM play_history").rowcount

    # ── reading ──────────────────────────────────────────────────────────────

    def get(self, key: str) -> Entry | None:
        with self._db() as conn:
            row = conn.execute(f"SELECT {', '.join(_COLUMNS)} FROM play_history WHERE key=?", (key,)).fetchone()
        return _entry(row) if row else None

    def recent(self, *, site: str = "", query: str = "", limit: int = 200, offset: int = 0) -> list[Entry]:
        where, params = [], []
        if site:
            where.append("site=?")
            params.append(site)
        if query.strip():
            where.append("(title LIKE ? ESCAPE '\\' OR author LIKE ? ESCAPE '\\' OR part_title LIKE ? ESCAPE '\\')")
            like = "%" + query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            params += [like, like, like]
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        with self._db() as conn:
            rows = conn.execute(f"SELECT {', '.join(_COLUMNS)} FROM play_history {clause} "
                                "ORDER BY last_played DESC LIMIT ? OFFSET ?", (*params, limit, offset)).fetchall()
        return [_entry(row) for row in rows]

    def resumable(self, *, site: str = "", limit: int = 24) -> list[Entry]:
        """What was left part-way, most recent first (the "Continue" rows)."""
        found = [entry for entry in self.recent(site=site, limit=limit * 4) if entry.resumable]
        return found[:limit]

    def sessions(self, *, site: str = "", query: str = "", since: float = 0.0, limit: int = 300,
                 offset: int = 0) -> list[Session]:
        """Plays newest first, with the item's title, author and cover."""
        where, params = ["s.started >= ?"], [since]
        if site:
            where.append("s.site=?")
            params.append(site)
        if query.strip():
            like = "%" + query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(h.title LIKE ? ESCAPE '\\' OR h.author LIKE ? ESCAPE '\\' OR s.part_title LIKE ? ESCAPE '\\')")
            params += [like, like, like]
        with self._db() as conn:
            rows = conn.execute(f"""
                SELECT s.id, s.key, s.site, s.started, s.ended, s.listened_ms, s.position_ms, s.part_title, s.trail,
                       COALESCE(h.title, ''), COALESCE(h.author, ''), COALESCE(h.cover, ''), COALESCE(h.duration_ms, 0)
                FROM play_sessions s LEFT JOIN play_history h ON h.key = s.key
                WHERE {' AND '.join(where)} ORDER BY s.started DESC, s.id DESC LIMIT ? OFFSET ?
            """, (*params, limit, offset)).fetchall()
        return [Session(*row[:8], parse_trail(row[8]), *row[9:]) for row in rows]

    def sites(self) -> dict[str, int]:
        with self._db() as conn:
            rows = conn.execute("SELECT site, COUNT(*) FROM play_history GROUP BY site ORDER BY MAX(last_played) DESC")
            return {site: count for site, count in rows}

    def close(self) -> None:
        if self._path is not None:
            return
        with self._lock:
            if self._memory is not None:
                self._memory.close()
                self._memory = None
