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

from ...config import app_config
from ...logging_setup import get_logger

logger = get_logger(__name__)

FILE_NAME = "playback_positions.json"
KEEP = 300  # entries
MIN_POSITION_MS = 10_000  # earlier than this starts over
END_MARGIN_MS = 15_000  # this close to the end counts as finished

_lock = threading.Lock()
_cache: dict[str, dict] | None = None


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


def _write(entries: dict[str, dict]) -> None:
    path = _path()
    temp = f"{path}.tmp"
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(entries, handle, ensure_ascii=False)
        os.replace(temp, path)
    except OSError:
        logger.warning("Could not save the playback positions", exc_info=True)


def resume_position(video_id: str) -> int:
    """Milliseconds to continue ``video_id`` from, 0 to start at the beginning."""
    if not app_config.playback_resume_enabled or not video_id:
        return 0
    with _lock:
        entry = _load().get(str(video_id)) or {}
    try:
        return max(0, int(entry.get("position_ms", 0)))
    except (TypeError, ValueError):
        return 0


def remember(video_id: str, position_ms: int, duration_ms: int) -> None:
    """Keep where ``video_id`` stopped; forget it when it barely started or (nearly) finished."""
    if not video_id:
        return
    position_ms, duration_ms = int(position_ms or 0), int(duration_ms or 0)
    finished = duration_ms > 0 and position_ms >= duration_ms - END_MARGIN_MS
    with _lock:
        entries = _load()
        if position_ms < MIN_POSITION_MS or finished or duration_ms <= 0:
            if entries.pop(str(video_id), None) is None:
                return
        else:
            entries.pop(str(video_id), None)
            entries[str(video_id)] = {"position_ms": position_ms, "duration_ms": duration_ms, "at": int(time.time())}
            while len(entries) > KEEP:
                entries.pop(next(iter(entries)))
        _write(dict(entries))

