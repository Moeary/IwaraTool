"""What a bug report needs, without the account: version, platform, key settings, recent problems.

``summary`` is a few lines to paste into an issue; ``recent_problems`` picks
the last warnings and errors from the log (repeats folded into one line);
``write_log_bundle`` zips both with the log files.  Everything passes through
``redact``: tokens, passwords, signed links' hashes, e-mail addresses, the
signed-in name and the home folder's user name are replaced.
"""
from __future__ import annotations

import os
import platform
import re
import threading
import weakref
import zipfile
from datetime import datetime
from typing import Any, Iterable
from urllib.parse import urlsplit

from ..config import app_config
from ..logging_setup import LOG_FILE_NAME, log_dir
from ..version import __version__
from . import web_session

PROBLEM_LEVELS = ("WARNING", "ERROR", "CRITICAL")
RECENT_PROBLEMS = 20
LINE_LIMIT = 300

_RECORD_START = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
_RECORD = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})[,.]\d+\s+(\w+)\s+(.*)$")
_SECRETS = (
    (re.compile(r"""(?i)((?:hanime1_session|remember_web_[0-9a-f]+|x-csrf-token|xsrf-token)['"]?\s*[:=]\s*['"]?)[^\s;,'"]+"""),
     r"\1<redacted>"),
    # Jellyfin / Emby: Token="…" in their Authorization header, X-Emby-Token, and api_key in links
    (re.compile(r"""(?i)(\bx-(?:emby|mediabrowser)-token['"]?\s*[:=]\s*['"]?)[^\s,;'"]+"""), r"\1<redacted>"),
    (re.compile(r"""(?i)(\btoken\s*=\s*\\?["'])[^"'\\]+"""), r"\1<redacted>"),
    (re.compile(r"(?i)(\bapi_?key['\"]?\s*[:=]\s*['\"]?)[^&\s,;'\"]+"), r"\1<redacted>"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer <redacted>"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+"), "<token>"),
    (re.compile(r"(?i)([?&;\s](?:[\w-]*token|password|passwd|secret|key|hash|auth|signature)=)[^&\s'\"]+"),
     r"\1<redacted>"),
    (re.compile(r"(?i)(\"(?:access_token|refresh_token|token|auth_token|password|secret)\"\s*:\s*\")[^\"]*"), r"\1<redacted>"),
    (re.compile(r"(?i)((?:access_token|refresh_token|auth_token|password|rpc_token)\s*[:=]\s*)['\"]?[^\s,'\"&]+"),
     r"\1<redacted>"),
    (re.compile(r"(?i)(x-iwaratool-token['\"]?\s*[:=]\s*['\"]?)[^\s,'\"]+"), r"\1<redacted>"),
    (re.compile(r"\b(?:iwt_|gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{16,}"), "<token>"),
    (re.compile(r"(/media/[fs]/)[^/\s?'\"]+"), r"\1<redacted>"),  # a NAS's signed file and stream links
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"), "<email>"),
)
_accounts: "weakref.WeakSet[Any]" = weakref.WeakSet()
_accounts_lock = threading.Lock()
_THREAD_NUMBER = re.compile(r"^(\w+ \[[^\]]*?)_\d+\]")  # the same pool's threads count as one
_USER_FOLDER = re.compile(r"(?i)([\\/](?:Users|home)[\\/])[^\\/\s'\"]+")


def protect(account: Any) -> None:
    """Keep a site account's ``name``, ``token`` and ``secret_values()`` out of reports for as long as it exists
    (windows and browser tabs own the ASMR.one and Hanime1 ones, so nothing else lists them)."""
    with _accounts_lock:
        _accounts.add(account)


def _site_secrets() -> list[str]:
    """Names, tokens and private server addresses of the sites besides Iwara."""
    from . import mediaserver
    from .mediaserver import client

    found = [account for kind in mediaserver.KINDS if (account := client.account(kind)) is not None]
    with _accounts_lock:
        found += list(_accounts)
    values = [str(getattr(account, key, "") or "") for account in found for key in ("name", "token")]
    for account in found:
        if callable(more := getattr(account, "secret_values", None)):
            values += more()
    for name in ("jellyfin_server", "emby_server", "asmr_custom_server"):
        values.append(urlsplit(str(getattr(app_config, name, "") or "")).netloc)
    return [value.strip() for value in values if len(value.strip()) >= 3]


def _known_secrets() -> list[str]:
    values = []
    try:
        values += _site_secrets()
    except Exception:
        pass
    for name in ("username", "password", "auth_token", "aria2_rpc_token"):
        try:
            value = str(getattr(app_config, name, "") or "").strip()
        except Exception:
            value = ""
        if len(value) >= 3:
            values.append(value)
    try:
        from .remote import connection

        paired = connection.backend()
        if paired is not None and len(paired.token) >= 3 and paired.token != "open":  # "open": no password, no secret
            values.append(paired.token)  # the NAS pairing token, in any form a log line carries it
    except Exception:
        pass
    try:
        from ..mcp import access

        values += access.secrets_in_use()
    except Exception:
        pass
    return sorted(set(values), key=len, reverse=True)


def redact(text: str, *, secrets: Iterable[str] | None = None) -> str:
    """``text`` without tokens, passwords, link hashes, e-mail addresses, account names or the user's folder name."""
    out = str(text or "")
    for value in (_known_secrets() if secrets is None else secrets):
        if value:
            out = out.replace(value, "<redacted>")
    home = os.path.expanduser("~")
    if home and home not in ("~", os.sep):
        out = re.sub(re.escape(home), "~", out, flags=re.IGNORECASE if os.name == "nt" else 0)
        out = re.sub(re.escape(home.replace("\\", "/")), "~", out, flags=re.IGNORECASE if os.name == "nt" else 0)
    out = _USER_FOLDER.sub(r"\1<user>", out)
    for pattern, replacement in _SECRETS:
        out = pattern.sub(replacement, out)
    return out


def _on_off(value: Any) -> str:
    return "on" if value else "off"


def _downloads() -> str:
    if app_config.aria2_rpc_enabled:
        return "aria2 (remote host)" if app_config.aria2_remote_enabled else "aria2"
    return f"built-in, {app_config.native_download_connections} connections"


def summary(*, interface: str = "", toolkit: str = "", signed_in: bool | None = None, nas: bool | None = None) -> str:
    """A few lines for a bug report: version, platform and the settings that change behaviour
    (``toolkit``: the interface's framework and version, which the core does not import)."""
    try:
        workers = int(app_config.get_ui_value("subscription_refresh_workers_v1", 3) or 3)
    except (TypeError, ValueError):
        workers = 3
    lines = [
        f"IwaraTool {__version__}" + (f" ({interface})" if interface else ""),
        f"OS: {platform.platform()} ({platform.machine() or '?'})",
        f"Python {platform.python_version()}" + (f" · {toolkit}" if toolkit else ""),
        f"HTTP: {web_session.description()}",
        f"Language: {app_config.ui_language} · Site: {app_config.iwara_site}"
        + ("" if signed_in is None else f" · Signed in: {'yes' if signed_in else 'no'}"),
        f"Downloads: {_downloads()} · {app_config.max_concurrent} at a time"
        + ("" if nas is None else f" · NAS: {'connected' if nas else 'no'}"),
        f"Proxy: API {_on_off(app_config.api_proxy_enabled)}, downloads {_on_off(app_config.download_proxy_enabled)}",
        f"Requests: {app_config.request_min_interval_ms} ms apart, {app_config.request_max_retries} retries · "
        f"Subscription refresh: {workers} at a time",
        f"Data folder: {os.path.abspath(app_config.app_data_dir)}",
    ]
    return redact("\n".join(lines))


def _records(lines: Iterable[str]) -> list[list[str]]:
    records: list[list[str]] = []
    for line in lines:
        line = line.rstrip("\r\n")
        if _RECORD_START.match(line) or not records:
            records.append([line])
        else:
            records[-1].append(line)
    return records


def recent_problems(text: str, limit: int = RECENT_PROBLEMS) -> list[str]:
    """The last ``limit`` warnings and errors of a log: the message, and an error's last traceback line;
    the same message in a row is one line with a count."""
    picked: list[tuple[str, str, int]] = []  # (time, message, repeats)
    last_key = ""
    for record in _records(text.splitlines()):
        match = _RECORD.match(record[0])
        if not match or match.group(2) not in PROBLEM_LEVELS:
            continue
        when, level, message = match.groups()
        message = f"{level} {message}"[:LINE_LIMIT]
        tail = next((line.strip() for line in reversed(record[1:]) if line.strip()), "")
        if tail:
            message += f"\n    {tail[:LINE_LIMIT]}"
        key = _THREAD_NUMBER.sub(r"\1]", message)
        if picked and key == last_key:
            picked[-1] = (picked[-1][0], picked[-1][1], picked[-1][2] + 1)
        else:
            picked.append((when, message, 1))
        last_key = key
    lines = [f"{when} {message}" + (f"  (×{count})" if count > 1 else "") for when, message, count in picked[-limit:]]
    return [redact(line) for line in lines]


def _log_files() -> list[str]:
    folder = log_dir()
    try:
        names = sorted(name for name in os.listdir(folder) if name.startswith(LOG_FILE_NAME))
    except OSError:
        return []
    return [os.path.join(folder, name) for name in names if os.path.isfile(os.path.join(folder, name))]


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read()


def report(**facts: Any) -> str:
    """``summary`` plus the current log's recent problems (blocking: reads the log)."""
    current = os.path.join(log_dir(), LOG_FILE_NAME)
    try:
        problems = recent_problems(_read(current))
    except OSError:
        problems = []
    text = summary(**facts)
    if problems:
        text += "\n\nRecent warnings and errors:\n" + "\n".join(problems)
    return text


def bundle_name() -> str:
    return f"IwaraTool-logs-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"


def write_log_bundle(path: str, **facts: Any) -> int:
    """Zip ``report`` and the redacted log files at ``path``; returns how many log files went in (blocking)."""
    files = _log_files()
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("diagnostics.txt", report(**facts))
        for file in files:
            try:
                archive.writestr(f"logs/{os.path.basename(file)}", redact(_read(file)))
            except OSError:
                continue
    return len(files)
