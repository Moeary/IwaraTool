"""Backup and restore of the portable ``data/`` folder.

A backup never contains credentials (account, login token, aria2 secret) and
skips caches. Restoring is staged and applied by :func:`apply_pending_restore` at
the next start, before any database or settings file is opened. In ``data/``:

* ``restore_staging``: the archive is unpacked and checked here. With the mark (its
  last file) it is whole, and takes the place of
* ``restore_pending``: what the next start applies.
* ``restore_applying``: the same while files are swapped, with those from before in
  ``before``. As long as a file of the backup is left in it the data is of two kinds:
  nothing may use it, and the next start goes on. A swap that fails is undone.
* ``restore_replaced``: to be deleted, never used again.

This module must stay importable before ``app.config`` (no Qt, no config).
"""
from __future__ import annotations

import errno
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import threading
import time
import zipfile
import zlib
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from datetime import datetime
from pathlib import Path

MANIFEST_NAME = "backup_manifest.txt"
STAGING_DIR_NAME = "restore_staging"
PENDING_DIR_NAME = "restore_pending"
APPLYING_DIR_NAME = "restore_applying"
REPLACED_DIR_NAME = "restore_replaced"
BEFORE_DIR_NAME = "before"
LOCK_NAME = "restore.lock"
LOCK_SECONDS = 60
_threads = threading.Lock()
SAFETY_DIR_NAME = "backup_before_restore"

# Only these top-level files travel in a backup (caches, logs and updates do not).
BACKUP_FILES = (
    "config.ini",
    "history.db",
    "tasks.json",
    "rules.json",
    "subscriptions.sources.json",
    "x_version_salts.json",
)
_SQLITE_FILES = frozenset({"history.db"})
SENSITIVE_KEYS = (
    "username",
    "password",
    "auth_token",
    "auth_token_saved_at",
    "hanime1_remembered",
    "jellyfin_remembered",  # a restored backup must not turn auto sign-in on
    "emby_remembered",
    "mediaserver_device_id",  # nor make two installations one device on the server
    "dlsite_remembered",
    "ai_key_kept",
    "aria2_rpc_token",
    "mcp_enabled",  # what this device lets agents do is decided on this device
    "mcp_issue_reports",
)
_SENSITIVE_LINE = re.compile(
    r"^(?:%s)\s*=" % "|".join(re.escape(key) for key in SENSITIVE_KEYS)
)
_MAX_MEMBER_BYTES = 2 * 1024 ** 3


class BackupError(RuntimeError):
    pass


class DamagedRestore(BackupError):
    """What was staged is not whole and has been dropped; the text is the damaged file's name."""


class UnfinishedRestore(BackupError):
    """Some files are the backup's and some are not: nothing may use the data until a start has swapped the rest."""


class _Damaged(Exception):
    """The same for an archive that is being staged."""


def default_backup_name(now: datetime | None = None) -> str:
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    return f"IwaraTool_backup_{stamp}.zip"


# ── config.ini credential handling ───────────────────────────────────────────


def strip_sensitive(text: str) -> str:
    """Drop credential keys from QSettings INI text."""
    kept = [line for line in text.splitlines() if not _SENSITIVE_LINE.match(line.strip())]
    return "\n".join(kept) + ("\n" if kept else "")


def sensitive_lines(text: str) -> list[str]:
    return [
        line.strip()
        for line in text.splitlines()
        if _SENSITIVE_LINE.match(line.strip())
    ]


def merge_credentials(restored_text: str, current_text: str) -> str:
    """Restored settings plus the credentials that are currently logged in."""
    keep = sensitive_lines(current_text)
    body = strip_sensitive(restored_text).splitlines()
    if not keep:
        return "\n".join(body) + "\n"
    for index, line in enumerate(body):
        if line.strip().lower() == "[general]":
            body[index + 1:index + 1] = keep
            break
    else:
        body = ["[General]", *keep, *body]
    return "\n".join(body) + "\n"


# ── Creating ─────────────────────────────────────────────────────────────────


def create_backup(data_dir: str, dest_zip: str) -> list[str]:
    """Write a credential-free backup archive; returns the stored file names."""
    stored: list[str] = []
    with tempfile.TemporaryDirectory(prefix="iwara_backup_") as scratch:
        with zipfile.ZipFile(dest_zip, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in BACKUP_FILES:
                source = os.path.join(data_dir, name)
                if not os.path.isfile(source):
                    continue
                if name in _SQLITE_FILES:
                    snapshot = os.path.join(scratch, name)
                    _snapshot_sqlite(source, snapshot)
                    archive.write(snapshot, name)
                elif name == "config.ini":
                    with open(source, "r", encoding="utf-8", errors="replace") as fh:
                        archive.writestr(name, strip_sensitive(fh.read()))
                elif not _sound_json(source):
                    continue  # the app takes it for empty too; with it the backup could not be restored
                else:
                    archive.write(source, name)
                stored.append(name)
            archive.writestr(
                MANIFEST_NAME,
                f"IwaraTool backup\ncreated={datetime.now().isoformat(timespec='seconds')}\n"
                f"files={','.join(stored)}\ncredentials=excluded\n",
            )
    return stored


def _snapshot_sqlite(source: str, target: str) -> None:
    """Consistent copy even while the app writes (handles WAL)."""
    src = sqlite3.connect(source, timeout=30)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


# ── Restoring ────────────────────────────────────────────────────────────────


def stage_restore(zip_path: str, data_dir: str) -> list[str]:
    """Validate ``zip_path`` and unpack it for the next start; returns file names."""
    from ..i18n import tr  # (it reads the settings)

    not_ours = tr("This is not a backup made by IwaraTool.", "这不是 IwaraTool 的备份文件。", "IwaraTool のバックアップではありません。")
    try:
        archive = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise BackupError(tr(f"The backup cannot be opened: {exc}", f"无法打开这个备份：{exc}",
                             f"バックアップを開けません: {exc}")) from exc
    with archive:
        if MANIFEST_NAME not in archive.namelist():
            raise BackupError(not_ours)
        members = []
        for info in archive.infolist():
            name = info.filename
            if name == MANIFEST_NAME:
                continue
            if name not in BACKUP_FILES:
                raise BackupError(f"{not_ours} ({name[:80]!r})")
            if info.file_size > _MAX_MEMBER_BYTES:
                raise BackupError(tr(f"A file in the backup is too large: {name}", f"备份里的文件过大：{name}",
                                     f"バックアップ内のファイルが大きすぎます: {name}"))
            members.append(info)
        if not members:
            raise BackupError(tr("The backup is empty.", "这个备份是空的。", "バックアップが空です。"))

        try:
            os.makedirs(data_dir, exist_ok=True)
            with _one_at_a_time(data_dir):  # (two tabs of the server's page may restore at once)
                return _stage(archive, members, data_dir)
        except _Damaged as exc:
            raise BackupError(tr(f"{exc} in the backup is damaged. Nothing was changed.",
                                 f"备份里的 {exc} 已损坏，没有改动任何数据。",
                                 f"バックアップ内の {exc} が破損しています。データは変更していません。")) from exc
        except (OSError, sqlite3.Error, zipfile.BadZipFile, zlib.error, EOFError, RuntimeError) as exc:  # (RuntimeError: encrypted)
            raise BackupError(tr(f"The backup could not be unpacked: {exc}. Nothing was changed.",
                                 f"无法解开这个备份：{exc}。没有改动任何数据。",
                                 f"バックアップを展開できませんでした: {exc}。データは変更していません。")) from exc


def _stage(archive: zipfile.ZipFile, members: list[zipfile.ZipInfo], data_dir: str) -> list[str]:
    staging = os.path.join(data_dir, STAGING_DIR_NAME)
    names = [info.filename for info in members]
    _promote(data_dir)
    try:
        os.makedirs(staging)
        for info in members:
            with archive.open(info) as src, open(os.path.join(staging, info.filename), "wb") as dst:
                shutil.copyfileobj(src, dst)
                _to_disk(dst)
        if "config.ini" in names:
            _rewrite(os.path.join(staging, "config.ini"), strip_sensitive)
        if damaged := _damaged(staging, names, texts=True):
            raise _Damaged(damaged)
        mark = os.path.join(staging, MANIFEST_NAME)
        with open(f"{mark}.new", "w", encoding="utf-8") as fh:
            fh.write(f"staged={datetime.now().isoformat(timespec='seconds')}\n")
            _to_disk(fh)
        os.replace(f"{mark}.new", mark)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    with suppress(OSError):  # (then the next start does it)
        _promote(data_dir)
    return names


def _promote(data_dir: str) -> None:
    """A restore unpacked to the end takes the place of the one staged before; any other is dropped."""
    staging, pending = (os.path.join(data_dir, name) for name in (STAGING_DIR_NAME, PENDING_DIR_NAME))
    shutil.rmtree(os.path.join(data_dir, REPLACED_DIR_NAME), ignore_errors=True)
    if MANIFEST_NAME in _files(staging):
        _discard(data_dir, pending)
        os.rename(staging, pending)
    else:
        shutil.rmtree(staging, ignore_errors=True)


def _discard(data_dir: str, folder: str) -> None:
    """Delete ``folder``; its name goes first, so that nothing takes what is left of it for a whole one."""
    replaced = os.path.join(data_dir, REPLACED_DIR_NAME)
    shutil.rmtree(replaced, ignore_errors=True)
    with suppress(FileNotFoundError):
        os.rename(folder, replaced)
    shutil.rmtree(replaced, ignore_errors=True)


def _files(folder: str) -> set[str]:
    """What is in ``folder``, nothing when there is none; raises when that cannot be told."""
    try:
        return set(os.listdir(folder))
    except (FileNotFoundError, NotADirectoryError):
        return set()


@contextmanager
def _one_at_a_time(data_dir: str) -> Iterator[None]:
    """For one thread of one program: two that start together must not both swap files."""
    with _threads, open(os.path.join(data_dir, LOCK_NAME), "ab") as fh:
        until = time.monotonic() + LOCK_SECONDS
        while not _locked(fh):
            if time.monotonic() > until:
                raise UnfinishedRestore(f"Another IwaraTool is restoring a backup in {data_dir}. Close it and try again.")
            time.sleep(0.1)
        try:
            yield
        finally:
            if os.name == "nt":  # (elsewhere closing the file lets go)
                import msvcrt

                with suppress(OSError):
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


def _locked(fh) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            return False
        if exc.errno not in (errno.ENOLCK, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP):
            raise
        # A network drive that knows no locks: better restored without one than never.
    return True


def _to_disk(stream) -> None:
    """So that a power cut cannot leave the folder's new name and not what is in it."""
    stream.flush()
    os.fsync(stream.fileno())


def _rewrite(path: str, change) -> None:
    """``change`` a settings file's text; the file is the old or the new one at any time, and the user's alone to read."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = change(fh.read())
    fresh = f"{path}.new"
    with suppress(FileNotFoundError):
        os.remove(fresh)
    with open(fresh, "w", encoding="utf-8", newline="", opener=lambda name, flags: os.open(name, flags, 0o600)) as fh:
        fh.write(text)
        _to_disk(fh)
    os.replace(fresh, path)


def _damaged(folder: str, names: list[str], *, texts: bool = False) -> str:
    """The first of ``names`` that is not whole, ``""`` when all are; ``texts``: the JSON files as well."""
    for name in names:
        path = os.path.join(folder, name)
        if not stat.S_ISREG(os.stat(path).st_mode):
            sound = False
        elif name in _SQLITE_FILES:
            sound = _sound_sqlite(path)
        elif texts and name.endswith(".json"):
            sound = _sound_json(path)
        else:
            sound = True
        if not sound:
            return name
    return ""


def _sound_json(path: str) -> bool:
    try:
        with open(path, encoding="utf-8") as fh:
            json.load(fh)
        return True
    except ValueError:
        return False


def _sound_sqlite(path: str) -> bool:
    """Whether the database is whole; one that cannot be read just now raises instead."""
    with open(path, "rb") as fh:
        if fh.read(16) != b"SQLite format 3\0":  # (an empty file passes for an empty database)
            return False
    try:
        # immutable: nothing writes there, and SQLite leaves no -wal or -shm file beside it
        with closing(sqlite3.connect(f"{Path(path).absolute().as_uri()}?immutable=1", uri=True)) as conn:
            return conn.execute("PRAGMA quick_check(1)").fetchone() == ("ok",)
    except sqlite3.DatabaseError as exc:
        if getattr(exc, "sqlite_errorcode", sqlite3.SQLITE_ERROR) & 0xFF in (sqlite3.SQLITE_ERROR, sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
            return False
        raise


def _staged_names(folder: str) -> list[str]:
    found = _files(folder)
    return [name for name in BACKUP_FILES if name in found]


def has_pending_restore(data_dir: str) -> bool:
    return bool(_staged_names(os.path.join(data_dir, PENDING_DIR_NAME))) or \
        MANIFEST_NAME in _files(os.path.join(data_dir, STAGING_DIR_NAME))


def apply_pending_restore(data_dir: str) -> list[str]:
    """Swap staged files into ``data_dir``; the old ones are kept as a safety copy.

    All of them or none: files only change their folder here, which needs no room on a full disk, and go back
    when one cannot follow.  Then this raises and the restore stays for the next start; one that is not whole
    is dropped (``DamagedRestore``).  ``UnfinishedRestore``: some could not go back either.
    """
    applying = os.path.join(data_dir, APPLYING_DIR_NAME)
    try:
        # (In the order they take each other's name, so that one renamed meanwhile is not missed.)
        folders = (STAGING_DIR_NAME, PENDING_DIR_NAME, APPLYING_DIR_NAME, REPLACED_DIR_NAME)
        if not any(_there(os.path.join(data_dir, name)) for name in folders):
            return []
        with _one_at_a_time(data_dir):
            return _go_on(applying, data_dir) + _apply(applying, data_dir)
    except OSError as exc:
        try:
            half = bool(_staged_names(applying))
        except OSError:
            half = True
        if not half:
            raise
        # (English only: the language is in the settings, which nothing may read now.)
        raise UnfinishedRestore(
            f"Restoring a backup stopped half way: {exc}. Close other programs that use {data_dir}, check that it can be "
            f"written, and start IwaraTool again: it goes on from there. The files from before are in "
            f"{os.path.join(applying, BEFORE_DIR_NAME)}."
        ) from exc


def _there(path: str) -> bool:
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


def _go_on(applying: str, data_dir: str) -> list[str]:
    """Finish what the last start was interrupted in."""
    names = _staged_names(applying)
    _swap(applying, data_dir, names, [])
    _settle(applying, data_dir)
    return names


def _apply(applying: str, data_dir: str) -> list[str]:
    _promote(data_dir)
    pending = os.path.join(data_dir, PENDING_DIR_NAME)
    names = _staged_names(pending)
    if not names:
        return []
    # Up to v1.6.7 a restore that failed half way was left there like a whole one, without the mark.
    if damaged := _damaged(pending, names, texts=MANIFEST_NAME not in _files(pending)):
        _discard(data_dir, pending)
        raise DamagedRestore(damaged)
    if "config.ini" in names:
        current = ""
        with suppress(FileNotFoundError), open(os.path.join(data_dir, "config.ini"), encoding="utf-8", errors="replace") as fh:
            current = fh.read()
        _rewrite(os.path.join(pending, "config.ini"), lambda text: merge_credentials(text, current))
    os.rename(pending, applying)
    moved: list[tuple[str, str]] = []
    try:
        _swap(applying, data_dir, names, moved)
    except OSError:
        # In turn, up to the first that stays: undoing the ones before it would write over what the next start needs.
        if all(_put_back(target, source) for source, target in reversed(moved)):
            _put_back(applying, pending)
        raise
    _settle(applying, data_dir)
    return names


def _swap(applying: str, data_dir: str, names: list[str], moved: list[tuple[str, str]]) -> None:
    """Move ``names`` into ``data_dir`` and what they replace out of it."""
    def move(source: str, target: str) -> None:
        os.replace(source, target)
        moved.append((source, target))

    before = os.path.join(applying, BEFORE_DIR_NAME)
    if names:
        os.makedirs(before, exist_ok=True)
    for name in names:
        suffixes = ("-wal", "-shm", "") if name in _SQLITE_FILES else ("",)
        for suffix in suffixes:  # a stale WAL must not shadow the restored database
            with suppress(FileNotFoundError):
                move(os.path.join(data_dir, name + suffix), os.path.join(before, name + suffix))
        move(os.path.join(applying, name), os.path.join(data_dir, name))


def _put_back(source: str, target: str) -> bool:
    """Undo one move; a program that holds a file for a moment (a virus scanner) gets time to let go."""
    for wait in (0.1, 0.3, 0.6, 0):
        try:
            os.replace(source, target)
            return True
        except OSError:
            time.sleep(wait)
    return False


def _settle(applying: str, data_dir: str) -> None:
    """All is swapped: the files from before go under their date.  What fails here is left for the next start."""
    before = os.path.join(applying, BEFORE_DIR_NAME)
    with suppress(OSError):
        if _files(before):
            safety = os.path.join(data_dir, SAFETY_DIR_NAME, time.strftime("%Y%m%d_%H%M%S"))
            while os.path.exists(safety):
                safety += "_"
            os.makedirs(os.path.dirname(safety), exist_ok=True)
            os.rename(before, safety)
        shutil.rmtree(applying)
