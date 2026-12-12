"""Read public Hanime1 pages. Never evaluate scripts, follow ads or store HTML."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urljoin, urlsplit

from ...i18n import tr
from ..html_dom import _Node, _all, _attr, _classes, _direct_children, _first, _nodes, _parse_tree
from ..search.models import SearchFilters, SearchPageResult, SearchVideo
from ..site import is_iwara_url
from . import GENRES, ROOT, SORTS, SOURCE, HanimeError, is_site_url, key_from_url, media_url, watch_url
from .catalog import Refinements


@dataclass
class Detail:
    video: SearchVideo
    body: str = ""
    sources: dict[str, str] = field(default_factory=dict, repr=False)
    series: list[SearchVideo] = field(default_factory=list)
    related: list[SearchVideo] = field(default_factory=list)

    def metadata(self) -> dict:
        """Only stable fields for download rules, history and NFO."""
        v = self.video
        return {
            "id": v.video_id, "title": v.title, "source_url": v.source_url, "provider": SOURCE,
            "body": self.body, "createdAt": v.published_at, "rating": v.rating,
            "user": {"username": v.author_username, "name": v.author_name},
            "numViews": v.views, "numLikes": v.like_count, "tags": list(v.tags),
            "file": {"duration": int(v.duration)},
        }


def _changed() -> HanimeError:
    return HanimeError(tr("Unrecognized Hanime1 page. Open the original page to check access.",
                          "无法识别 Hanime1 页面，请在原站检查访问情况。",
                          "Hanime1 のページを認識できません。元のサイトでアクセスを確認してください。"))


def _text(n: _Node | None) -> str:
    return n.text().strip() if n else ""


def _by_id(node: _Node, value: str) -> _Node | None:
    return next((child for child in _nodes(node) if _attr(child, "id") == value), None)


def _number(text: str) -> int:
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*([萬万千kKmM]?)", text.replace(",", ""))
    if not match or len(match[1]) > 15:
        return 0
    unit = {"萬": 10000, "万": 10000, "千": 1000, "k": 1000, "m": 1000000}
    return int(float(match[1]) * unit.get(match[2].lower(), 1))


def _duration(value: str) -> int:
    if not re.fullmatch(r"[0-9]{1,5}(?::[0-9]{1,2}){0,2}", value):
        return 0
    total = 0
    for part in value.split(":"):
        total = 60 * total + int(part)
    return total


def _cover(node: _Node) -> str:
    image = _first(node, class_name="main-thumb") or _first(node, tag="img")
    return media_url(_attr(image, "data-src")) or media_url(_attr(image, "src"))


def _cards(root: _Node | None, *, exclude: str = "", limit: int = 100) -> list[SearchVideo]:
    if root is None:
        return []
    cards = {}
    for box in _nodes(root):
        classes = _classes(box)
        if "video-item-container" in classes:
            link = _first(box, class_name="video-link") or _first(box, tag="a")
            label = _first(box, class_name="title") or _first(box, class_name="video-title")
        elif "home-rows-videos-div" in classes:
            # Compact category results put the anchor around (or inside) the card.
            link = next((a for a in _all(box, tag="a") if "/watch?" in _attr(a, "href")), None)
            if not link and box.parent and box.parent.tag == "a":
                link = box.parent
            label = _first(box, class_name="home-rows-videos-title") or _first(box, class_name="title")
        else:
            continue
        try:
            key = key_from_url(urljoin(ROOT, _attr(link, "href")))
        except ValueError:
            continue
        if not key or key == exclude or key in cards:
            continue
        title = _text(label) or _attr(box, "title") or _attr(link, "title")
        if not title:
            continue
        sub = _first(box, class_name="subtitle") or _first(box, class_name="meta-author")
        author = _text(_first(sub, tag="a")) if sub else ""
        stats = [n.text() for n in _all(box, class_name="stat-item")]
        views = next((_number(text) for text in stats if "%" not in text), 0)
        ratio = next((int(m[1]) for text in stats if (m := re.search(r"\b(\d{1,3})%", text)) and int(m[1]) <= 100), None)
        age = _text(_first(box, class_name="subtitle-time")).lstrip("•· ").strip()
        cards[key] = SearchVideo(
            video_id=key, source_kind=SOURCE, download_video_id=key, source_url=watch_url(key),
            title=title, author_name=author, author_username=author, thumbnail_url=_cover(box),
            duration=_duration(_text(_first(box, class_name="duration"))), views=views, rating="ecchi",
            approval_percent=ratio, published_ago=age[:32], likes_known=False,
        )
        if len(cards) >= limit:
            break
    return list(cards.values())


def parse_search_link(url: str) -> SearchFilters | None:
    """Turn a shared search into editable picks. Never replay the URL or store tracking parameters."""
    if not is_site_url(url):
        return None
    parsed = urlsplit(url.strip())
    if parsed.path.rstrip("/") != "/search":
        return None
    try:
        params = parse_qs(parsed.query, max_num_fields=256)
    except ValueError:
        return None

    def first(key):
        return params.get(key, [""])[0].strip()

    text = first("query")
    if "://" in text or is_iwara_url(text):
        return None
    sort = next((key for key, label in SORTS.items() if label == first("sort")), "date")
    genre = first("genre")
    filters = Refinements(tuple(params.get("tags[]", [])), first("broad") == "on", first("date"), first("duration"))
    return SearchFilters(keyword=text, sort=sort, genre=genre if genre in GENRES else "", hanime=filters)


def parse_search(html: str | _Node, page: int) -> SearchPageResult:
    """The public site numbers pages from 1, the app from 0."""
    doc = _parse_tree(html) if isinstance(html, str) else html
    section = _first(doc, class_name="search-rows-wrapper")
    if section is None:
        raise _changed()
    cards = _cards(section)
    if not cards and any("/watch?" in _attr(a, "href") for a in _all(section, tag="a")):
        raise _changed()
    last = page
    for nav in _all(doc, class_name="pagination"):
        for a in _all(nav, tag="a"):
            value = parse_qs(urlsplit(_attr(a, "href")).query).get("page", [a.text()])[0]
            if value.isdecimal() and len(value) <= 7:
                last = max(last, int(value) - 1)
    more = bool(cards) and last > page
    return SearchPageResult(scope="videos", videos=cards, scanned_pages=1, current_page=page,
                            has_more=more, last_page=last if cards else page, next_page=page + 1 if more else None)


def _detail_tags(doc: _Node) -> tuple[str, ...]:
    """The label contains a vote count. Other lookalikes open dialogs instead of searching."""
    tags = {}
    for node in _all(doc, class_name="single-video-tag"):
        link = _attr(_first(node, tag="a"), "href")
        if not link or _attr(node, "data-toggle"):
            continue
        try:
            href = urljoin(ROOT, link)
            if not is_site_url(href) or urlsplit(href).path.rstrip("/") != "/search":
                continue
            for value in parse_qs(urlsplit(href).query).get("tags[]", []):
                tag = value.strip()
                if tag and len(tag) <= 64 and tag.isprintable():
                    tags[tag] = None
        except ValueError:
            continue
    return tuple(tags)


def parse_detail(html: str, key: str) -> Detail:
    doc = _parse_tree(html)
    meta = {_attr(n, "property"): _attr(n, "content") for n in _all(doc, tag="meta")}
    canonical = key_from_url(meta.get("og:url", ""))
    player = _by_id(doc, "player")
    title = _text(_by_id(doc, "shareBtn-title")) or meta.get("og:title", "")
    if not watch_url(key) or (canonical and canonical != key) or not title or (not player and not canonical):
        raise _changed()
    author = _text(_by_id(doc, "video-artist-name"))
    desc = _first(doc, class_name="video-description-panel")
    stats = _text(_first(desc, class_name="hidden-xs")) if desc else ""
    date = re.search(r"\b\d{4}-\d{2}-\d{2}\b", stats)
    likes = re.search(r"\(([\d,]+)\)", _text(_by_id(doc, "video-like-btn")))
    tags = _detail_tags(doc)
    sources = {}
    for source in _all(player, tag="source") if player else ():
        url = media_url(_attr(source, "src"), video=True)
        height = _attr(source, "size").rstrip("p")
        if url and re.fullmatch(r"[1-9][0-9]{1,3}", height):
            sources.setdefault(height, url)
    video = SearchVideo(
        video_id=key, source_kind=SOURCE, download_video_id=key, source_url=watch_url(key),
        title=title, author_username=author, author_name=author, tags=tags, rating="ecchi",
        published_at=date[0] if date else "", views=_number(stats.split(date[0])[0] if date else stats),
        likes=_number(likes[1]) if likes else 0, likes_known=likes is not None,
        duration=_duration(meta.get("og:video:duration", "")),
        thumbnail_url=media_url(_attr(player, "poster")) or media_url(meta.get("og:image", "")),
        downloadable=bool(sources),
    )
    return Detail(
        video, body=_text(_first(doc, class_name="video-caption-text"))[:20000], sources=sources,
        series=_cards(_by_id(doc, "playlist-scroll"), exclude=key),
        related=_cards(_by_id(doc, "related-tabcontent"), exclude=key, limit=24),
    )


def parse_downloads(html: str) -> dict[str, str]:
    """Official file table, grouped by the advertised resolution."""
    sources = {}
    for row in _all(_parse_tree(html), tag="tr"):
        columns = _direct_children(row, tag="td")
        if len(columns) < 2:
            continue
        quality = re.search(r"([1-9][0-9]{1,3})\s*[pP]", columns[1].text())
        if not quality:
            continue
        for link in _all(row, tag="a"):
            url = media_url(_attr(link, "data-url") or _attr(link, "href"), video=True)
            if url:
                sources.setdefault(quality[1], url)
    return sources
