"""The account's purchases on DLsite Play: asked for once and kept in memory, never written to disk."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

from ...i18n import current_language, tr
from ...logging_setup import get_logger
from . import DlsiteError, SignInRequired, product_code
from .client import Account, account, on_change, owner, request, unexpected
from .models import AUDIO_TYPES, PlayWork, genre_ids, parse_work

logger = get_logger(__name__)

LIBRARY_SECONDS = 3600
MISSING_SECONDS = 60  # a work not in the list: how old the list may be before it is asked for again
BATCH = 500  # works per request, at most what the site allows
GENRES = 100  # genre names per request (the site refuses more)

_lock = threading.Lock()
_loading = threading.Lock()  # one request for the purchases at a time; the others wait for its answer
_purchases: "_Purchases | None" = None
_parsed: "Library | None" = None
_genres: dict[int, Any] = {}  # public names, the same for every account


@dataclass(frozen=True)
class _Purchases:
    buyer: Account = field(repr=False)
    rows: tuple[dict, ...]  # the audio works
    dates: dict[str, str]
    total: int  # every purchase the site lists, audio or not
    read: float


@dataclass(frozen=True)
class Library:
    """The account's audio works, the newest purchase first."""

    works: tuple[PlayWork, ...] = ()
    total: int = 0
    language: str = ""


def clear() -> None:
    global _purchases, _parsed
    with _lock:
        _purchases = _parsed = None


on_change(clear)


def _load(buyer: Account) -> _Purchases:
    count = request("GET", "/api/v4/content/count", params={"last": 0})
    if not isinstance(count, dict):
        raise unexpected()
    sales = request("GET", "/api/v4/content/sales", params={"last": 0}) if count.get("user") else []
    dates: dict[str, str] = {}
    for sale in sales if isinstance(sales, list) else []:
        code = product_code(sale.get("workno")) if isinstance(sale, dict) else ""
        if code:
            dates[code] = str(sale.get("sales_date") or "")
    try:
        size = max(1, min(BATCH, int(count.get("page_limit") or GENRES)))
    except (TypeError, ValueError):
        size = GENRES
    hidden = _hidden() if dates else set()
    rows, listed, codes = [], 0, [code for code in dates if code not in hidden]
    for start in range(0, len(codes), size):
        data = request("POST", "/api/v4/content/works", body={"worknos": codes[start:start + size]})
        found = data.get("works") if isinstance(data, dict) else None
        if not isinstance(found, list):
            raise unexpected()
        found = [row for row in found if isinstance(row, dict) and product_code(row.get("workno")) in dates]
        listed += len(found)
        rows += [row for row in found if row.get("work_type") in AUDIO_TYPES]
    rows.sort(key=lambda row: dates[product_code(row["workno"])], reverse=True)
    _load_genres(sorted({number for row in rows for number in genre_ids(row)}))
    return _Purchases(buyer, tuple(rows), dates, listed, time.monotonic())


def _hidden() -> set[str]:
    """The works the account hides on DLsite Play: they stay hidden here."""
    try:
        data = request("GET", "/api/ignore")
    except SignInRequired:
        raise
    except DlsiteError:
        logger.info("The works hidden on DLsite Play did not load", exc_info=True)
        return set()
    works = data.get("works") if isinstance(data, dict) else None
    return {code for item in (works if isinstance(works, list) else []) if (code := product_code(item))}


def _load_genres(numbers: list[int]) -> None:
    """The names of the works' genres; without them the works show without."""
    missing = [number for number in numbers if number not in _genres]
    try:
        for start in range(0, len(missing), GENRES):
            data = request("POST", "/api/v3/genres", body={"genre_ids": missing[start:start + GENRES]})
            for genre in (data.get("genres") or []) if isinstance(data, dict) else []:
                if isinstance(genre, dict) and isinstance(genre.get("id"), int):
                    _genres[genre["id"]] = genre.get("name")
    except SignInRequired:
        raise
    except DlsiteError:
        logger.info("DLsite's genre names did not load", exc_info=True)


def library(*, refresh: bool = False, max_age: float = LIBRARY_SECONDS) -> Library:
    """The account's audio works (blocking; asked for once an hour, or when ``refresh``)."""
    global _purchases, _parsed
    kept, buyer, asked = _purchases, owner(), time.monotonic()
    with _loading:
        found = _purchases
        # (A refresh takes the list another caller read while this one waited, told by the list and not by the
        # clock, which stands still for 15 ms at a time on Windows.)
        if found is None or found.buyer != buyer or asked - found.read > max_age or refresh and found is kept:
            found = _load(buyer)
            with _lock:
                if account() != buyer:
                    raise SignInRequired()
                _purchases, _parsed = found, None
        language = current_language()
        parsed = _parsed
        if parsed is None or parsed.language != language:
            works = (parse_work(row, bought=found.dates.get(product_code(row.get("workno"))), genres=_genres)
                     for row in found.rows)
            parsed = Library(tuple(work for work in works if work is not None), found.total, language)
            with _lock:
                if _purchases is found:
                    _parsed = parsed
    return parsed


def loaded() -> Library | None:
    """The purchases already read, without asking for them."""
    return _parsed


def work(code: str) -> PlayWork:
    """One bought audio work; a purchase made since the list was read is looked for once more."""
    code = product_code(code)
    for max_age in (LIBRARY_SECONDS, MISSING_SECONDS):
        found = next((item for item in library(max_age=max_age).works if item.code == code), None)
        if found is not None:
            return found
    raise DlsiteError(tr("This work is not among the account's audio works on DLsite Play.",
                         "此账号在 DLsite Play 的已购音声中没有这部作品。",
                         "このアカウントが DLsite Play で購入した音声作品の中にありません。"))
