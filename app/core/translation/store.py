"""The translations made so far, kept on this device by the subtitle's own words.

The same subtitle in another folder, another edition of the work or on the paired NAS finds its translation
again.  The table sits in ``history.db`` but is not history: clearing the history leaves it.
"""
from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Mapping, Sequence


def key_of(texts: Sequence[str]) -> str:
    return hashlib.sha256("\n".join(texts).encode("utf-8", "replace")).hexdigest()[:40]


class SubtitleTranslations:
    def __init__(self, history):
        self._db = history._db  # the same file and lock

    def get(self, key: str, language: str) -> tuple[dict[int, str], str]:
        """The translated lines by their index, and the model that made them."""
        with self._db() as conn:
            row = conn.execute("SELECT texts, model FROM subtitle_translations WHERE lines_key=? AND language=?",
                               (key, language)).fetchone()
        if row is None:
            return {}, ""
        try:
            texts = json.loads(row[0])
        except ValueError:
            return {}, ""
        return {index: text for index, text in enumerate(texts) if isinstance(text, str) and text}, row[1]

    def save(self, key: str, language: str, texts: Mapping[int, str], model: str) -> None:
        if not texts:
            return
        rows = [texts.get(index) for index in range(max(texts) + 1)]
        with self._db() as conn:
            conn.execute("INSERT OR REPLACE INTO subtitle_translations(lines_key, language, texts, model, updated) "
                         "VALUES (?, ?, ?, ?, ?)",
                         (key, language, json.dumps(rows, ensure_ascii=False, separators=(",", ":")), model, time.time()))

    def delete(self, key: str, language: str) -> None:
        with self._db() as conn:
            conn.execute("DELETE FROM subtitle_translations WHERE lines_key=? AND language=?", (key, language))

    def count(self) -> int:
        with self._db() as conn:
            return conn.execute("SELECT COUNT(*) FROM subtitle_translations").fetchone()[0]

    def clear(self) -> None:
        with self._db() as conn:
            conn.execute("DELETE FROM subtitle_translations")
