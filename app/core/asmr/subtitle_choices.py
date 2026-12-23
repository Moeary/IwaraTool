"""Which subtitle file of its work a track shows, and how far its lines are moved, kept on this device.

Only what differs from the automatic match is kept.  ``key`` is the track's (``asmr-<work>-<file>``).
The table sits in ``history.db`` but is not history: clearing the history leaves it.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SubtitleChoice:
    file_id: str = ""  # "": the one matched by name
    shift_ms: int = 0  # above 0: the lines show later


class SubtitleChoices:
    def __init__(self, history):
        self._db = history._db  # the same file and lock

    def get(self, key: str) -> SubtitleChoice:
        with self._db() as conn:
            row = conn.execute("SELECT file_id, shift_ms FROM subtitle_choices WHERE key=?", (key,)).fetchone()
        return SubtitleChoice(*row) if row else SubtitleChoice()

    def save(self, key: str, choice: SubtitleChoice) -> None:
        with self._db() as conn:
            if choice == SubtitleChoice():
                conn.execute("DELETE FROM subtitle_choices WHERE key=?", (key,))
            else:
                conn.execute("INSERT OR REPLACE INTO subtitle_choices(key, file_id, shift_ms) VALUES (?, ?, ?)",
                             (key, choice.file_id, int(choice.shift_ms)))
