"""Frames the built-in player saves as pictures, next to the downloads."""
from __future__ import annotations

import os
import time

from ...config import app_config

FOLDER = "Screenshots"


def snapshot_path(video_id: str, position_ms: int, extension: str = "png") -> str:
    """``<download folder>/Screenshots/<video id>_<h-mm-ss>_<time>.<ext>``, the folder created."""
    folder = os.path.join(str(app_config.download_dir or "."), FOLDER)
    os.makedirs(folder, exist_ok=True)
    seconds = max(0, int(position_ms or 0)) // 1000
    stamp = f"{seconds // 3600}-{seconds // 60 % 60:02d}-{seconds % 60:02d}"
    name = f"{video_id or 'video'}_{stamp}_{time.strftime('%Y%m%d%H%M%S')}.{extension}"
    return os.path.join(folder, name)


def save_snapshot(data: bytes, video_id: str, position_ms: int) -> str:
    path = snapshot_path(video_id, position_ms)
    with open(path, "wb") as handle:
        handle.write(data)
    return path
