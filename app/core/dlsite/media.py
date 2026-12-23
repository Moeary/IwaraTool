"""A work's files on DLsite Play: its folder tree, and the signed addresses the site streams them from.

The media host gets a signed address without the account's cookie. Only the audio, scripts and subtitles the
site itself prepares for its player are read; pictures it stores scrambled are left to its own viewer.
"""
from __future__ import annotations

import json
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import urlencode, urlsplit

from ..asmr.lyrics import Line, decode, parse_any
from ..hanime1.network import file_proxies, page_proxies
from . import MEDIA, DlsiteError, SignInRequired, cover_url, media_url, product_code
from .client import Account, account, check, failure, on_change, owner, request, session, unexpected
from .models import PlayNode, localized, parse_manifest

FILES_SECONDS = 1800
KEPT = 32

_lock = threading.Lock()
# Both by the account they were read for and the work.
_signatures: "OrderedDict[tuple[Account, str], _Signature]" = OrderedDict()
_files: "OrderedDict[tuple[Account, str], tuple[float, tuple[PlayNode, ...]]]" = OrderedDict()


@dataclass(frozen=True)
class _Signature:
    base: str
    params: dict[str, str] = field(repr=False)
    expires: float


def clear() -> None:
    with _lock:
        _signatures.clear()
        _files.clear()


on_change(clear)


def _keep(kept: OrderedDict, reader: Account, code: str, value) -> None:
    """Keep what ``reader`` was handed, unless another account (or none) took over while it was read."""
    with _lock:
        if account() != reader:
            raise SignInRequired()
        kept[reader, code] = value
        while len(kept) > KEPT:
            kept.popitem(last=False)


def _signature(code: str) -> _Signature:
    reader = owner()
    with _lock:
        found = _signatures.get((reader, code))
    if found is not None and found.expires - time.time() > 120:
        return found
    data = request("GET", "/api/v4/download/sign/url", params={"workno": code})
    data = data if isinstance(data, dict) else {}
    base, params = media_url(data.get("url")), data.get("params")
    if not base.endswith(f"/{code}/") or not isinstance(params, dict) or not params:
        raise unexpected()
    try:
        expires = datetime.fromisoformat(str(data.get("expires") or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        expires = time.time() + 600
    found = _Signature(base, {str(name): str(value) for name, value in params.items()}, expires)
    _keep(_signatures, reader, code, found)
    return found


def _code_of(url: str) -> str:
    """The work an address on the media host belongs to (``…/content/work/doujin/RJ…/<code>/…``)."""
    parts = urlsplit(media_url(url)).path.split("/")
    return product_code(parts[5]) if len(parts) > 6 else ""


def signed(url: str) -> str:
    """A file's address with the account's signature, good for some hours."""
    code = _code_of(url)
    if not code:
        raise unexpected()
    return url + ("&" if "?" in url else "?") + urlencode(_signature(code).params)


def open_media(url: str, *, headers: dict | None = None, proxies=None, timeout=30, **_kwargs):
    """A streaming response for a signed address; the account's cookie is not sent. A signature the site no
    longer takes is dropped, so the next one asked for is new."""
    reader = owner()
    if not media_url(url):
        raise unexpected()
    try:
        response = session("files").get(url, headers=headers, stream=True, timeout=timeout, allow_redirects=False,
                                         proxies=file_proxies(MEDIA, proxies))
    except Exception as exc:
        raise failure(exc) from None
    if response.status_code in (401, 403):
        with _lock:
            _signatures.pop((reader, _code_of(url)), None)
    return response


def read(url: str, limit: int) -> bytes:
    """A small file of a work (its list, a script, subtitles); ``b""`` when larger than ``limit``."""
    for attempt in range(2):
        response = open_media(signed(url))
        try:
            if response.status_code in (401, 403) and not attempt:
                continue
            check(response)
            data = bytearray()
            for chunk in response.iter_content(65536):
                data += chunk
                if len(data) > limit:
                    return b""
            return bytes(data)
        except DlsiteError:
            raise
        except Exception as exc:
            raise failure(exc) from None
        finally:
            response.close()
    raise failure(status=403)


def tracks(code: str) -> tuple[PlayNode, ...]:
    """A work's folders and files."""
    code, reader = product_code(code), owner()
    with _lock:
        kept = _files.get((reader, code))
    if kept is not None and kept[0] > time.monotonic():
        return kept[1]
    base = _signature(code).base
    try:
        data = json.loads(read(base + "ziptree.json", 32 * 1024 * 1024))
    except ValueError:
        raise unexpected() from None
    nodes = parse_manifest(data, code, base)
    _keep(_files, reader, code, (time.monotonic() + FILES_SECONDS, nodes))
    return nodes


def file_bytes(node: PlayNode, limit: int = 4 * 1024 * 1024) -> bytes:
    """A script or a subtitle file as its text; ``b""`` for a file only the site's own viewer shows."""
    if not node.stream_url:
        return b""
    data = read(node.stream_url, limit)
    if not urlsplit(node.stream_url).path.endswith(".json"):
        return data
    # The site hands a WebVTT file out as JSON: back to the file's own form.
    cues = [f"{_clock(line.start)} --> {_clock(line.end or line.start + 5000)}\n{line.text}" for line in parse_webvtt(data)]
    return "\n\n".join(["WEBVTT", *cues]).encode() if cues else b""


def subtitle_lines(node: PlayNode) -> list[Line]:
    return parse_any(decode(file_bytes(node)), "vtt" if node.stream_url.partition("?")[0].endswith(".json") else node.ext)


def _clock(ms: int) -> str:
    seconds, ms = divmod(max(0, int(ms)), 1000)
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}.{ms:03d}"


_CLOCK = re.compile(r"(?:(\d{1,3}):)?(\d{1,2}):(\d{1,2})[.,](\d{1,3})")


def _ms(value: Any) -> int:
    match = _CLOCK.fullmatch(str(value or "").strip())
    if not match:
        return -1
    hours, minutes, seconds, fraction = match.groups()
    return ((int(hours or 0) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int(fraction.ljust(3, "0"))


def parse_webvtt(data: bytes) -> list[Line]:
    """``{"webvtt": [{"start_time": "00:00:01.200", "end_time": …, "subtitles": ["…"]}]}``."""
    try:
        cues = json.loads(data).get("webvtt")
    except (ValueError, AttributeError):
        return []
    found = []
    for cue in cues if isinstance(cues, list) else []:
        if not isinstance(cue, dict):
            continue
        start, end = _ms(cue.get("start_time")), _ms(cue.get("end_time"))
        words = cue.get("subtitles")
        text = " ".join(localized(word) for word in words) if isinstance(words, list) else localized(words)
        if start >= 0 and text.strip():
            found.append(Line(start, max(0, end), " ".join(re.sub(r"<[^>]{0,200}>", "", text).split())))
    found.sort(key=lambda line: line.start)
    return found


# Pictures ---------------------------------------------------------------------

class CoverSession:
    """The shared image cache's way to the public covers: no account, no cookie."""

    def get(self, url: str, **kwargs):
        if not cover_url(url):
            raise unexpected()
        return session("files").get(url, stream=True, timeout=kwargs.get("timeout", 30), allow_redirects=False,
                                     proxies=page_proxies(url))
