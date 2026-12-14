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
"""
from __future__ import annotations

import re
from dataclasses import replace

from ...i18n import tr
from ..rating import RATING_ECCHI, RATING_GENERAL
from ..search.models import SearchAuthor, SearchFilters, SearchPageResult
from . import SORTS, work_id_from_code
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
    if subtitle_only and not work.has_subtitle:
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
    query = " ".join(part for part in (condition(kind, name), _rating_condition(preferences.current_rating())) if part)
    found = client.search(query, page=page + 1, order="release", sort="desc")
    return CollectionPage([work.search_video() for work in found.works],
                          next_page=page + 1 if found.has_more else None)
