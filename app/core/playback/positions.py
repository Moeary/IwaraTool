"""Where the built-in player stopped in each video, to continue from there next time.

A small JSON file in the data folder keeps the most recent entries.  A video
watched to (nearly) the end, or barely started, has no entry: it starts from
the beginning again.
"""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass

from ...config import app_config
from ...logging_setup import get_logger
from .. import works

logger = get_logger(__name__)

FILE_NAME = "playback_positions.json"
KEEP = 300  # entries
MIN_POSITION_MS = 10_000  # earlier than this starts over
END_MARGIN_MS = 15_000  # this close to the end counts as finished

_lock = threading.Lock()
_cache: dict[str, dict] | None = None


@dataclass(frozen=True)
class Progress:
    position_ms: int
    duration_ms: int

    @property
    def fraction(self) -> float:
        return self.position_ms / self.duration_ms


AUDIO_MARGIN_MS = 5_000  # an audio track (often short): both ends are 5 seconds


def checkpoint(position_ms: int, duration_ms: int, video_id: str = "") -> Progress | None:
    """Apply the same thresholds to a new checkpoint and to data restored from disk."""
    audio = works.is_file_key(video_id)
    start, end = (AUDIO_MARGIN_MS, AUDIO_MARGIN_MS) if audio else (MIN_POSITION_MS, END_MARGIN_MS)
    try:
        position, duration = int(position_ms), int(duration_ms)
    except (TypeError, ValueError, OverflowError):
        return None
    if position < start or position >= duration - end or duration > 2**53:
        return None
    return Progress(position, duration)


def _path() -> str:
    return os.path.join(app_config.app_data_dir, FILE_NAME)


def _load() -> dict[str, dict]:
    global _cache
    if _cache is None:
        try:
            with open(_path(), encoding="utf-8") as handle:
                data = json.load(handle)
            _cache = {str(k): v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}
        except FileNotFoundError:
            _cache = {}
        except (OSError, ValueError):
            logger.warning("Could not read the playback positions", exc_info=True)
            _cache = {}
    return _cache


def _write(entries: dict[str, dict]) -> bool:
    path = _path()
    temp = f"{path}.tmp"
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(entries, handle, ensure_ascii=False)
        os.replace(temp, path)
        return True
    except OSError:
        logger.warning("Could not save the playback positions", exc_info=True)
        return False


def _progress(entry: dict, video_id: str = "") -> Progress | None:
    return checkpoint(entry.get("position_ms", 0), entry.get("duration_ms", 0), video_id)


def snapshot() -> dict[str, Progress]:
    """One device read for the visible covers and the built-in player."""
    with _lock:
        entries = list(_load().items())[-KEEP:]
    return {key: point for key, entry in entries if (point := _progress(entry, key))}


def resume_position(video_id: str) -> int:
    """Milliseconds to continue ``video_id`` from, 0 to start at the beginning."""
    if not app_config.playback_resume_enabled or not video_id:
        return 0
    with _lock:
        point = _progress(_load().get(str(video_id)) or {}, str(video_id))
    return point.position_ms if point else 0


def remember(video_id: str, position_ms: int, duration_ms: int) -> None:
    """Keep where ``video_id`` stopped; forget it when it barely started or (nearly) finished."""
    if not video_id:
        return
    point = checkpoint(position_ms, duration_ms, video_id)
    with _lock:
        entries = _load()
        previous = entries.pop(str(video_id), None)
        if point:
            entries[str(video_id)] = {"position_ms": point.position_ms, "duration_ms": point.duration_ms, "at": int(time.time())}
            while len(entries) > KEEP:
                entries.pop(next(iter(entries)))
        elif previous is None:
            return
        _write(dict(entries))


def rename(keys: dict[str, str]) -> None:
    """Files that go by another key now (old key → new) keep where they stopped."""
    with _lock:
        entries = _load()
        moved = {new: entries.pop(old) for old, new in keys.items() if old != new and old in entries}
        if moved:
            entries.update(moved)
            _write(dict(entries))


def clear() -> bool:
    """Discard cached resume points only after the empty file was committed."""
    global _cache
    with _lock:
        if not _write({}):
            return False
        _cache = {}
        return True
