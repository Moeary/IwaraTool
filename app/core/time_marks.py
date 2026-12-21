"""Moments marked in a video or an audio track ("12:34 — note"), kept on this device.

They sit in the play history's database (``history.db``) but are not history: clearing the history, or
turning it off, leaves them. ``key`` is what plays: a video's ID or a track's (``asmr-<work>-<file>``).
"""
from __future__ import annotations

import time
from dataclasses import dataclass

NOTE_LIMIT = 500
SAME_MS = 1000  # marking again this close to a mark keeps the one there
KEEP_PER_KEY = 200


@dataclass(frozen=True, slots=True)
class TimeMark:
    id: int
    key: str
    position_ms: int
    note: str = ""


class TimeMarks:
    def __init__(self, history):
        self._db = history._db  # the same file and lock

    def add(self, key: str, position_ms: int, note: str = "") -> bool:
        """False when that moment (or that many) is marked already."""
        position = max(0, int(position_ms))
        if not key:
            return False
        with self._db() as conn:
            near = conn.execute("SELECT 1 FROM time_marks WHERE key=? AND ABS(position_ms - ?) < ?",
                                (key, position, SAME_MS)).fetchone()
            count = conn.execute("SELECT COUNT(*) FROM time_marks WHERE key=?", (key,)).fetchone()[0]
            if near or count >= KEEP_PER_KEY:
                return False
            conn.execute("INSERT INTO time_marks(key, position_ms, note, created) VALUES (?, ?, ?, ?)",
                         (key, position, note.strip()[:NOTE_LIMIT], time.time()))
        return True

    def note(self, mark_id: int, note: str) -> None:
        with self._db() as conn:
            conn.execute("UPDATE time_marks SET note=? WHERE id=?", (note.strip()[:NOTE_LIMIT], int(mark_id)))

    def delete(self, mark_id: int) -> None:
        with self._db() as conn:
            conn.execute("DELETE FROM time_marks WHERE id=?", (int(mark_id),))

    def of(self, keys) -> list[TimeMark]:
        """The marks of ``keys``, in the order of the keys, then of time."""
        keys = list(dict.fromkeys(key for key in keys if key))
        found: dict[str, list[TimeMark]] = {}
        with self._db() as conn:
            for start in range(0, len(keys), 500):
                part = keys[start:start + 500]
                for row in conn.execute("SELECT id, key, position_ms, note FROM time_marks WHERE key IN "
                                        f"({','.join('?' * len(part))}) ORDER BY position_ms", part):
                    found.setdefault(row[1], []).append(TimeMark(*row))
        return [mark for key in keys for mark in found.get(key, ())]
