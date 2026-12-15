"""Search pages for ASMR.one, in the shapes the shared search page shows.

Scopes:

* ``videos`` — works. The keyword may carry the site's own conditions
  (``$tag:…$``, ``$va:…$``, ``$circle:…$``, ``$lang:…$``, a leading ``-`` to
  exclude); an RJ code finds that work. With an empty keyword the sort
  ``popular`` lists the recommender's top works.
* ``tags`` — works with every tag typed (separated by commas or spaces).
* ``authors`` — circles and voice actors whose name contains the keyword;
  opening one searches its works.

The content filter maps to ``$age:general$`` (SFW) or ``$-age:general$``
(R-15 and adult).

A self-hosted Kikoeru server knows neither these conditions nor the
recommender: one tag, circle or voice actor lists that one's works, plain
words search titles, and every other condition and the content filter are
applied to each page here.
"""
from __future__ import annotations

import re
from dataclasses import replace

from ...i18n import tr
from ..rating import RATING_ECCHI, RATING_GENERAL
from ..search.models import SearchAuthor, SearchFilters, SearchPageResult
from . import SORTS, is_custom, work_id_from_code
from . import client

POPULAR = "popular"
AUTHOR_PAGE = 48
_TOKEN = re.compile(r"\$-?[a-z]+:[^$]*\$", re.I)


def condition(kind: str, value: str, *, exclude: bool = False) -> str:
    """One keyword condition (``$tag:name$``); a ``$`` in the value is dropped."""
    text = " ".join(str(value or "").replace("$", "").split())
    return f"${'-' if exclude else ''}{kind}:{text}$" if text else ""


def conditions(keyword: str) -> list[str]:
    return _TOKEN.findall(str(keyword or ""))


def plain_words(keyword: str) -> str:
    return " ".join(_TOKEN.sub(" ", str(keyword or "")).split())


def tag_keyword(text: str) -> str:
    """``"治愈, 耳かき"`` → ``"$tag:治愈$ $tag:耳かき$"`` (conditions already typed are kept)."""
    kept = conditions(text)
    names = [part.strip() for part in re.split(r"[,，、\n]+", plain_words(text)) if part.strip()]
    return " ".join([*kept, *(condition("tag", name) for name in names)])


def _rating_condition(rating: str) -> str:
    if rating == RATING_GENERAL:
        return "$age:general$"
    if rating == RATING_ECCHI:
        return "$-age:general$"
    return ""


def fits(work, rating: str, *, subtitle_only: bool = False) -> bool:
    """Whether ``work`` belongs in a list under ``rating`` (an API rating) and the subtitle filter."""
    if subtitle_only and not work.has_subtitle and not is_custom():  # Kikoeru lists no subtitles
        return False
    if rating == RATING_GENERAL:
        return not work.adult
    if rating == RATING_ECCHI:
        return work.adult
    return True


POPULAR_SKIP = 5  # recommender pages tried at most for one page of results under a rating


def _sort(value: str) -> tuple[str, str]:
    order = value if value in SORTS else "create_date"
    return order, "desc"


def _result(scope: str, page: int, works_page: client.WorksPage) -> SearchPageResult:
    videos = [work.search_video() for work in works_page.works]
    last = max(0, works_page.last_page - 1)
    return SearchPageResult(scope=scope, videos=videos, total=works_page.total, has_more=page < last,
                            next_page=page + 1 if page < last else None, scanned_pages=1, current_page=page,
                            last_page=last)


def run(filters: SearchFilters, scope: str, page: int) -> SearchPageResult:
    """One page of results; the page number counts from 0. Raises ``AsmrError``."""
    page = max(0, int(page))
    if scope == "authors":
        return _authors(filters.keyword, page)
    keyword = tag_keyword(filters.keyword) if scope == "tags" else " ".join(str(filters.keyword or "").split())
    code = work_id_from_code(keyword)
    if code and not conditions(keyword) and plain_words(keyword).upper() in (f"RJ{code:06d}", f"RJ{code:08d}"):
        work = client.work(code)
        if not fits(work, filters.rating, subtitle_only=filters.subtitle_only):
            return SearchPageResult(scope=scope, videos=[], total=0, current_page=0, last_page=0)
        return SearchPageResult(scope=scope, videos=[work.search_video()], total=1, current_page=0, last_page=0)
    if is_custom():
        order, sort = _sort(filters.sort)
        found = _server_search(keyword, filters.rating, page, order, sort, filters.subtitle_only)
        return _result(scope, max(page, found.page - 1), found)
    rating = _rating_condition(filters.rating)
    if filters.sort == POPULAR and not keyword:
        # The recommender knows no content filter: its top works are filtered here, and a page
        # the rating empties is skipped (a phone's list could not scroll past an empty page).
        for _ in range(POPULAR_SKIP):
            found = client.popular(page=page + 1, subtitle=filters.subtitle_only)
            found = replace(found, works=[work for work in found.works if fits(work, filters.rating)])
            if found.works or page + 1 >= found.last_page:
                break
            page += 1
        return _result(scope, page, found)
    order, sort = _sort(filters.sort)
    query = " ".join(part for part in (keyword, rating) if part)
    found = client.search(query, page=page + 1, order=order, sort=sort, subtitle=filters.subtitle_only)
    return _result(scope, page, found)


# A self-hosted Kikoeru server --------------------------------------------------

_CONDITION = re.compile(r"\$(-?)([a-z]+):([^$]*)\$", re.I)
_LISTS = {"tag": "tags", "circle": "circles", "va": "vas"}


def _parsed(keyword: str) -> list[tuple[str, str, bool]]:
    """``(kind, value, exclude)`` of each condition in ``keyword``."""
    found = []
    for match in _CONDITION.finditer(str(keyword or "")):
        value = " ".join(match[3].split())
        if value:
            found.append((match[2].lower(), value, bool(match[1])))
    return found


def _list_id(kind: str, name: str) -> str:
    """The server's id of a tag, circle or voice actor named ``name`` (``""`` when it has none)."""
    wanted = name.casefold()
    if kind == "tag":
        return next((str(tag.tag_id) for tag in client.tags() if tag.name.casefold() == wanted), "")
    return next((person.person_id for person in client.people(_LISTS[kind]) if person.name.casefold() == wanted), "")


def _has(work, kind: str, value: str) -> bool:
    wanted = value.casefold()
    if kind == "tag":
        return any(tag.name.casefold() == wanted for tag in work.tags)
    if kind == "va":
        return any(va.name.casefold() == wanted for va in work.vas)
    if kind == "circle":
        return bool(work.circle) and work.circle.name.casefold() == wanted
    return True  # a condition the server's works do not carry ($lang$, $age$ …): not checked


def _server_search(keyword: str, rating: str, page: int, order: str, sort: str, subtitle_only: bool) -> client.WorksPage:
    """One page (counted from 0) from the self-hosted server; a page that the conditions or the
    content filter empty moves on to the next, a few pages at most."""
    conds = _parsed(keyword)
    words = plain_words(keyword)
    listed = next(((kind, value) for kind, value, exclude in conds if not exclude and kind in _LISTS), None)
    item = _list_id(*listed) if listed and not words else ""
    if listed and not words and not item:
        return client.WorksPage(page=page + 1)  # no such tag, circle or voice actor here

    def keep(work) -> bool:
        if not fits(work, rating):
            return False
        return all(_has(work, kind, value) != exclude for kind, value, exclude in conds if kind in _LISTS)

    found = client.WorksPage(page=page + 1)
    for _ in range(POPULAR_SKIP):
        if item:
            found = client.works_of(_LISTS[listed[0]], item, page=page + 1, order=order, sort=sort)
        elif words:
            found = client.search(words, page=page + 1, order=order, sort=sort)
        else:
            found = client.works(page=page + 1, order=order, sort=sort)
        found = replace(found, works=[work for work in found.works if keep(work)])
        if found.works or not found.has_more:
            break
        page += 1
    return found


def _authors(keyword: str, page: int) -> SearchPageResult:
    text = plain_words(keyword).casefold()
    circle_role = tr("Circle", "社团", "サークル")
    va_role = tr("Voice actor", "声优", "声優")
    found: list[SearchAuthor] = []
    for kind, role, prefix in (("circles", circle_role, "circle"), ("vas", va_role, "va")):
        for person in client.people(kind):
            if text and text not in person.name.casefold():
                continue
            found.append(SearchAuthor(
                author_id=f"{prefix}:{person.person_id}", username="", name=person.name,
                video_count=person.count, raw={"role": role, "kind": prefix, "keyword": condition(prefix, person.name)},
            ))
    found.sort(key=lambda author: (-author.video_count, author.name))
    start = page * AUTHOR_PAGE
    last = max(0, -(-len(found) // AUTHOR_PAGE) - 1)
    return SearchPageResult(scope="authors", authors=found[start:start + AUTHOR_PAGE], total=len(found),
                            has_more=page < last, next_page=page + 1 if page < last else None,
                            current_page=page, last_page=last)


def tag_names(prefix: str, limit: int = 8) -> list[tuple[str, int]]:
    """Tag completions: names starting with (then containing) ``prefix``, most used first."""
    text = str(prefix or "").strip().casefold()
    if not text:
        return []
    tags = client.tags()
    starts = [tag for tag in tags if tag.name.casefold().startswith(text)]
    contains = [tag for tag in tags if text in tag.name.casefold() and tag not in starts]
    return [(tag.name, tag.count) for tag in (starts + contains)[:limit]]


# Followed circles and voice actors (local follows) ---------------------------

FOLLOW_KINDS = ("circle", "va")


def follow_name(kind: str, name: str) -> str:
    """How a followed circle or voice actor is stored: ``circle:Name`` / ``va:Name``."""
    return f"{kind}:{' '.join(str(name or '').split())}"


def parse_follow(value: str) -> tuple[str, str]:
    kind, _, name = str(value or "").partition(":")
    return (kind, name) if kind in FOLLOW_KINDS and name else ("", "")


def follow_label(value: str) -> str:
    kind, name = parse_follow(value)
    if not kind:
        return str(value or "")
    role = tr("Circle", "社团", "サークル") if kind == "circle" else tr("VA", "声优", "声優")
    return f"{name} · {role}"


def followed_works(value: str, page: int):
    """Newest releases first by one followed circle or voice actor (a ``CollectionPage``)."""
    from ..search.personal import CollectionPage
    from ...presentation import preferences

    kind, name = parse_follow(value)
    if not kind:
        return CollectionPage()
    if is_custom():
        found = _server_search(condition(kind, name), preferences.current_rating(), page, "release", "desc", False)
        return CollectionPage([work.search_video() for work in found.works],
                              next_page=found.page if found.has_more else None)
    query = " ".join(part for part in (condition(kind, name), _rating_condition(preferences.current_rating())) if part)
    found = client.search(query, page=page + 1, order="release", sort="desc")
    return CollectionPage([work.search_video() for work in found.works],
                          next_page=page + 1 if found.has_more else None)
