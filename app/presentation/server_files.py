"""Server mode's folder and file browser: what a folder holds and where browsing starts.

The browser's own pickers name files on the viewer's device; in server mode
the app needs paths on the server (the download folder, ffmpeg, a backup).
``services/pickers.py`` shows these listings in a dialog.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from ..i18n import tr

MAX_ENTRIES = 2000  # a folder with more is cut off (the dialog says so)


@dataclass(frozen=True)
class Listing:
    folder: Path
    folders: tuple[Path, ...]
    files: tuple[Path, ...]
    truncated: bool = False
    error: str = ""


def _visible(entry: os.DirEntry) -> bool:
    return not entry.name.startswith(".")


def list_folder(folder: str | Path, *, files: bool, extensions: tuple[str, ...] = ()) -> Listing:
    """Sub-folders (and files with one of ``extensions``, any when empty) of ``folder``, sorted by name."""
    path = Path(folder).expanduser()
    wanted = tuple(e.lower().lstrip(".") for e in extensions)
    found_folders: list[Path] = []
    found_files: list[Path] = []
    truncated = False
    try:
        with os.scandir(path) as entries:
            for index, entry in enumerate(entries):
                if index >= MAX_ENTRIES:
                    truncated = True
                    break
                if not _visible(entry):
                    continue
                try:
                    if entry.is_dir():
                        found_folders.append(Path(entry.path))
                    elif files and entry.is_file():
                        if not wanted or entry.name.rsplit(".", 1)[-1].lower() in wanted:
                            found_files.append(Path(entry.path))
                except OSError:
                    continue
    except OSError as exc:
        return Listing(path, (), (), error=tr(f"Cannot open this folder: {exc.strerror or exc}",
                                              f"无法打开此文件夹：{exc.strerror or exc}",
                                              f"このフォルダーを開けません: {exc.strerror or exc}"))
    key = lambda p: p.name.casefold()  # noqa: E731
    return Listing(path, tuple(sorted(found_folders, key=key)), tuple(sorted(found_files, key=key)), truncated)


def start_folder(initial: str, fallbacks: list[str]) -> Path:
    """The first existing folder among ``initial`` (or its parent) and ``fallbacks``."""
    for candidate in (initial, *fallbacks):
        if not candidate:
            continue
        path = Path(candidate).expanduser()
        if path.is_file():
            path = path.parent
        if path.is_dir():
            return path
        if path.parent.is_dir():
            return path.parent
    return Path.home() if Path.home().is_dir() else Path("/")


def shortcuts(download_dir: str, data_dir: str, extra: list[str]) -> list[tuple[str, Path]]:
    """Labelled places to jump to: the download and data folders, configured roots, home, the top."""
    items: list[tuple[str, Path]] = []
    seen: set[str] = set()

    def add(label: str, value: str | Path) -> None:
        if not value:
            return
        path = Path(value).expanduser()
        if str(path) in seen or not path.is_dir():
            return
        seen.add(str(path))
        items.append((label, path))

    add(tr("Downloads", "下载目录", "ダウンロード"), download_dir)
    add(tr("Data", "数据目录", "データ"), data_dir)
    for value in extra:
        add(Path(value).name or str(value), value)
    add(tr("Home", "主目录", "ホーム"), Path.home())
    add("/", Path(os.path.abspath(os.sep)))
    return items
