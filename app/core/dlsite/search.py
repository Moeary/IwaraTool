"""Search pages over the account's purchases, in the shapes the shared search page shows.

The site's own list is read once (``purchases``) and searched here: titles in every language it has, the
code, circle, credits, genres and series.  Scopes:

* ``videos`` — works. The keyword may carry ASMR.one's conditions (``$tag:…$``, ``$va:…$``, ``$circle:…$``,
  a leading ``-`` excludes) and ``$series:…$``, so a tapped name searches here as it does there.
* ``tags`` — works with every genre typed.
* ``authors`` — circles and voice actors with bought works.
"""
from __future__ import annotations

import random
import re
from collections import Counter
from collections.abc import Iterable

from ...i18n import tr
from ..asmr.search import condition, parse_follow, tag_keyword
from ..rating import RATING_ECCHI, RATING_GENERAL, api_rating
from ..search.models import SearchAuthor, SearchFilters, SearchPageResult
from . import product_code
from .models import PlayWork, fold
from .purchases import library

PAGE = 48
BOUGHT, RELEASE, TITLE, CIRCLE, RANDOM = "bought", "release", "title", "circle", "random"
SORTS = (BOUGHT, RELEASE, TITLE, CIRCLE, RANDOM)
_CONDITION = re.compile(r"\$(-?)([a-z]+):([^$]*)\$", re.I)


def fits(work: PlayWork, rating: str) -> bool:
    """Whether the content filter lets ``work`` show."""
    if rating == RATING_GENERAL:
        return not work.adult
    return work.adult if rating == RATING_ECCHI else True


def _names(work: PlayWork, kind: str) -> tuple[str, ...]:
    if kind == "tag":
        return tuple(tag.name for tag in work.tags)
    if kind == "va":
        return tuple(va.name for va in work.vas) + tuple(name for _role, names in work.credits for name in names)
    if kind == "circle":
        return (work.circle.name,) if work.circle else ()
    if kind == "series":
        return (work.series,)
    if kind == "code":
        return (work.code,)
    return ()


def matches(work: PlayWork, keyword: str) -> bool:
    """Every word is somewhere in the work's names, and every condition holds."""
    text = str(keyword or "")
    for exclude, kind, value in _CONDITION.findall(text):
        wanted = fold(value)
        if wanted and (wanted in map(fold, _names(work, kind.lower()))) == bool(exclude):
            return False
    return all(word in work.words for word in fold(_CONDITION.sub(" ", text)).split())


def ordered(works: Iterable[PlayWork], sort: str, *, seed: int | None = None) -> list[PlayWork]:
    found = list(works)
    if sort == RELEASE:
        found.sort(key=lambda work: work.release, reverse=True)
    elif sort == TITLE:
        found.sort(key=lambda work: fold(work.title))
    elif sort == CIRCLE:
        found.sort(key=lambda work: (fold(work.circle.name) if work.circle else "\uffff", fold(work.title)))
    elif sort == RANDOM:
        random.Random(seed).shuffle(found)
    return found  # the library itself is in the order of purchase


def select(rating: str = "", *, keyword: str = "", kind: str = "", sort: str = BOUGHT,
           seed: int | None = None) -> list[PlayWork]:
    """The bought works a list shows (blocking the first time: reads the purchases)."""
    code = product_code(keyword)
    return ordered((work for work in library().works if fits(work, rating) and (not kind or work.kind == kind)
                    and (work.code == code if code else matches(work, keyword))), sort, seed=seed)


_shuffle = random.Random()
_seed = 0


def _page(scope: str, items: list, page: int) -> dict:
    last = max(0, -(-len(items) // PAGE) - 1)
    return {"scope": scope, "total": len(items), "has_more": page < last, "next_page": page + 1 if page < last else None,
            "scanned_pages": 1, "current_page": page, "last_page": last}


def run(filters: SearchFilters, scope: str, page: int) -> SearchPageResult:
    """One page of results; the page number counts from 0. Raises ``DlsiteError``."""
    global _seed
    page = max(0, int(page))
    if scope == "authors":
        return _authors(filters, page)
    if not page:
        _seed = _shuffle.getrandbits(32)  # another order for each search, the same one on its next pages
    keyword = tag_keyword(filters.keyword) if scope == "tags" else str(filters.keyword or "")
    found = select(filters.rating, keyword=keyword, kind=filters.genre,
                   sort=filters.sort if filters.sort in SORTS else BOUGHT, seed=_seed)
    start = page * PAGE
    return SearchPageResult(videos=[work.search_video() for work in found[start:start + PAGE]],
                            **_page(scope, found, page))


RELATED = 12


def related(code: str) -> list[PlayWork]:
    """Other bought works close to one: its series first, then its circle's, then its voice actors'."""
    works = library().works
    work = next((item for item in works if item.code == product_code(code)), None)
    if work is None:
        return []
    circle, vas = work.circle.name if work.circle else "", {va.name for va in work.vas}

    def closeness(item: PlayWork) -> int:
        same_circle = bool(circle) and item.circle is not None and item.circle.name == circle
        shared = len(vas & {va.name for va in item.vas})
        return 100 * (bool(work.series) and item.series == work.series) + 10 * same_circle + min(9, shared)

    scored = [(closeness(item), item) for item in works if item.code != work.code]
    scored.sort(key=lambda pair: -pair[0])  # (the newest purchase first among equals)
    return [item for score, item in scored if score][:RELATED]


def people(rating: str = "", kind: str = "va") -> list[tuple[str, int]]:
    """Circles, voice actors or genres with how many bought works carry them, the most first."""
    counts: Counter[str] = Counter()
    for work in library().works:
        if fits(work, rating):
            names = [va.name for va in work.vas] if kind == "va" else _names(work, kind)
            counts.update({name for name in names if name})
    return sorted(counts.items(), key=lambda item: (-item[1], fold(item[0])))


def _authors(filters: SearchFilters, page: int) -> SearchPageResult:
    words = fold(_CONDITION.sub(" ", str(filters.keyword or ""))).split()
    roles = {"circle": tr("Circle", "社团", "サークル"), "va": tr("Voice actor", "声优", "声優")}
    found = [SearchAuthor(author_id=f"{kind}:{name}", username="", name=name, video_count=count,
                          raw={"role": role, "kind": kind, "keyword": condition(kind, name)})
             for kind, role in roles.items() for name, count in people(filters.rating, kind)
             if all(word in fold(name) for word in words)]
    found.sort(key=lambda author: (-author.video_count, fold(author.name)))
    start = page * PAGE
    return SearchPageResult(authors=found[start:start + PAGE], **_page("authors", found, page))


def followed_works(value: str, page: int):
    """The bought works of one followed circle or voice actor, newest first (a ``CollectionPage``)."""
    from ...presentation import preferences
    from ..search.personal import CollectionPage

    kind, name = parse_follow(value)
    if not kind:
        return CollectionPage()
    found = select(api_rating(preferences.current_rating()), keyword=condition(kind, name), sort=RELEASE)
    start = max(0, int(page)) * PAGE
    return CollectionPage([work.search_video() for work in found[start:start + PAGE]],
                          next_page=page + 1 if start + PAGE < len(found) else None)


def tag_names(prefix: str, limit: int = 8) -> list[tuple[str, int]]:
    """Genre completions from the purchases already read (nothing is asked for while typing)."""
    from .purchases import loaded

    text = fold(prefix)
    if not text or loaded() is None:
        return []
    names = people(kind="tag")
    starts = [item for item in names if fold(item[0]).startswith(text)]
    return (starts + [item for item in names if text in fold(item[0]) and item not in starts])[:limit]
