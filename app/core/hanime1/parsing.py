"""Read public Hanime1 pages. Never evaluate scripts, follow ads or store HTML."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from urllib.parse import parse_qs, urljoin, urlsplit

from ...i18n import tr
from ..html_dom import _Node, _all, _attr, _classes, _direct_children, _first, _nodes, _parse_tree
from ..search.models import SearchFilters, SearchPageResult, SearchVideo
from ..site import is_iwara_url
from . import (GENRES, MAIN, ROOT, SORTS, SOURCE, SUBTITLES, HanimeError, film_key, is_site_url, key_from_url, media_url,
               version, version_key, watch_url)
from .catalog import Refinements

_VERSIONS = re.compile(r"\bvar\s+playbackVersions\s*=\s*(\[.*?\])\s*;", re.S)
_HEIGHT = re.compile(r"[1-9][0-9]{1,3}")


@dataclass(frozen=True)
class Version:
    """One of the versions a film comes in, under a key of its own."""

    key: str
    name: str  # as the site calls it
    duration: int = 0
    sources: dict[str, str] = field(default_factory=dict, repr=False, compare=False)


@dataclass
class Detail:
    video: SearchVideo
    body: str = ""
    sources: dict[str, str] = field(default_factory=dict, repr=False)
    series: list[SearchVideo] = field(default_factory=list)
    related: list[SearchVideo] = field(default_factory=list)
    comment_count: int | None = None
    title: str = ""  # the film's, without the name of the version
    versions: tuple[Version, ...] = ()  # empty for a film with just the one
    subtitles: str = ""  # the subtitle language of these files, when the film has a file for either

    def at(self, key: str) -> Detail:
        """The same page with the version ``key`` chosen (nothing of the site is asked for that)."""
        chosen = next((item for item in self.versions if item.key == key), None)
        if chosen is None:
            return self
        # The site names a version's files the same way: the main one is just the film.
        title = f"{self.title} - {chosen.name}" if version(key) else self.title
        video = replace(self.video, video_id=key, download_video_id=key, source_url=watch_url(key), title=title,
                        duration=chosen.duration or self.video.duration, downloadable=True)
        return replace(self, video=video, sources=chosen.sources)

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


def _heights(sources: object) -> dict[str, str]:
    """``{"1080": address}`` from a script's own table, without what is no file of the site."""
    found = {}
    for height, value in sources.items() if isinstance(sources, dict) else ():
        url = media_url(value, video=True) if isinstance(value, str) else ""
        if url and _HEIGHT.fullmatch(str(height)):
            found[str(height)] = url
    return found


def _versions(html: str, film: str) -> tuple[Version, ...]:
    """What the page's version switcher offers; empty without one (the script is read, never run)."""
    match = _VERSIONS.search(html)
    try:
        rows = json.loads(match[1]) if match else ()
    except (ValueError, RecursionError):
        return ()
    found: dict[str, Version] = {}
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict):
            continue
        key = version_key(film, str(row.get("key") or ""))
        sources = _heights(row.get("qualities"))
        if not sources and isinstance(row.get("sd"), str):  # one file: its name tells the height
            height = re.search(r"-([1-9][0-9]{1,3})p\.mp4", row["sd"])
            sources = _heights({height[1]: row["sd"]}) if height else {}
        if not key or key in found or not sources:
            continue
        duration = row.get("duration")
        name = " ".join(str(row.get("title") or "").split())[:60]
        found[key] = Version(key, name or version(key) or MAIN,
                             int(duration) if isinstance(duration, (int, float)) and 0 < duration < 10**6 else
                             _duration(str(row.get("duration_text") or "")), sources)
    return tuple(found.values()) if len(found) > 1 else ()


def _subtitles(doc: _Node) -> str:
    """The subtitle language of the page's files, kept on the button that changes to the other one."""
    language = _attr(_by_id(doc, "player-switch-lang"), "data-lang")
    return language if language in SUBTITLES else ""


def parse_detail(html: str, key: str) -> Detail:
    doc = _parse_tree(html)
    meta = {_attr(n, "property"): _attr(n, "content") for n in _all(doc, tag="meta")}
    canonical = key_from_url(meta.get("og:url", ""))
    player = _by_id(doc, "player")
    title = _text(_by_id(doc, "shareBtn-title")) or meta.get("og:title", "")
    film = film_key(key)
    if not film or (canonical and film_key(canonical) != film) or not title or (not player and not canonical):
        raise _changed()
    author = _text(_by_id(doc, "video-artist-name"))
    desc = _first(doc, class_name="video-description-panel")
    stats = _text(_first(desc, class_name="hidden-xs")) if desc else ""
    date = re.search(r"\b\d{4}-\d{2}-\d{2}\b", stats)
    likes = re.search(r"\(([\d,]+)\)", _text(_by_id(doc, "video-like-btn")))
    tags = _detail_tags(doc)
    versions = _versions(html, film)
    if version(key) and key not in {item.key for item in versions}:
        raise HanimeError(tr("Hanime1 no longer offers this version of the video.", "Hanime1 已不提供该影片的这一版本。",
                             "Hanime1 はこの動画のこのバージョンを提供していません。"))
    sources = {}
    for source in _all(player, tag="source") if player else ():
        url = media_url(_attr(source, "data-src"), video=True) or media_url(_attr(source, "src"), video=True)
        height = _attr(source, "size").rstrip("p")
        if url and _HEIGHT.fullmatch(height):
            sources.setdefault(height, url)
    video = SearchVideo(
        video_id=film, source_kind=SOURCE, download_video_id=film, source_url=watch_url(film),
        title=title, author_username=author, author_name=author, tags=tags, rating="ecchi",
        published_at=date[0] if date else "", views=_number(stats.split(date[0])[0] if date else stats),
        likes=_number(likes[1]) if likes else 0, likes_known=likes is not None,
        duration=_duration(meta.get("og:video:duration", "")),
        thumbnail_url=media_url(_attr(player, "poster")) or media_url(meta.get("og:image", "")),
        downloadable=bool(sources),
    )
    return Detail(
        video, body=_text(_first(doc, class_name="video-caption-text"))[:20000], sources=sources,
        series=_cards(_by_id(doc, "playlist-scroll"), exclude=film),
        related=_cards(_by_id(doc, "related-tabcontent"), exclude=film, limit=24),
        comment_count=comment_count(html), title=title, versions=versions, subtitles=_subtitles(doc),
    ).at(key)


def parse_downloads(html: str, key: str) -> dict[str, str]:
    """The official files of ``key`` by the advertised resolution; empty when its version has none here.

    The page lists the files of every version: which one a file belongs to is part of its name
    (``42-v1-1080p.mp4``).
    """
    found: dict[str, dict[str, str]] = {}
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
                name = re.search(r"-(v[1-9][0-9]{0,2})-[^/]*\Z", urlsplit(url).path)
                found.setdefault(name[1] if name else "", {}).setdefault(quality[1], url)
    wanted = version(key)
    if not wanted and len(found) == 1:
        return next(iter(found.values()))  # the film has one version, whatever its files are called
    return found.get(wanted, {})


@dataclass(frozen=True)
class Comment:
    id: str
    author: str
    when: str  # as the site writes it ("8個月前")
    body: str
    avatar: str = ""
    likes: int = 0
    replies: int = 0


@dataclass(frozen=True)
class CommentBatch:
    comments: tuple[Comment, ...]
    next_offset: int | None  # None: no more


def _comment_head(block: _Node) -> tuple[str, str]:
    """The author and the time from the first ``comment-index-text`` line."""
    head = _first(block, class_name="comment-index-text")
    link = _first(head, tag="a") if head else None
    if link is None:
        return "", ""
    author = "".join(c for c in link.children if isinstance(c, str)).replace("\xa0", " ").strip()
    return author[:200], _text(_first(link, tag="span"))[:40]


def _comment_body(block: _Node) -> str:
    lines = _all(block, class_name="comment-index-text")
    return _text(lines[1])[:5000] if len(lines) > 1 else ""


def _comment_likes(block: _Node) -> int:
    spans = _all(block, tag="span")
    for icon, count in zip(spans, spans[1:]):
        if _text(icon) == "thumb_up":
            value = _text(count)
            return int(value) if value.isdigit() else 0
    return 0


def _comment(block: _Node, comment_id: str, *, replies: int = 0) -> Comment | None:
    author, when = _comment_head(block)
    body = _comment_body(block)
    if not comment_id or not (author or body):
        return None
    avatar = next((media_url(_attr(img, "src")) for img in _all(block, tag="img") if "img-circle" in _classes(img)), "")
    return Comment(comment_id, author or "?", when, body, avatar, _comment_likes(block), replies)


def parse_comments(html: str) -> CommentBatch:
    """The top-level comments of a ``/loadComment`` answer (its first page or a later one)."""
    doc = _parse_tree(html)
    found: list[Comment] = []
    for block in _all(doc, class_name="comment-item-block"):
        comment_id = _attr(block, "data-comment-id")
        more = _first(block, class_name="load-replies-btn")
        count = re.search(r"([0-9]+)", _text(more)) if more else None
        comment = _comment(block, comment_id if re.fullmatch(r"[0-9]{1,18}", comment_id) else "",
                           replies=int(count[1]) if count else 0)
        if comment is not None:
            found.append(comment)
    sentinel = _by_id(doc, "comment-scroll-sentinel")
    offset = _attr(sentinel, "data-next-offset") if sentinel else ""
    more = sentinel is not None and _attr(sentinel, "data-has-more") == "1" and offset.isdigit()
    return CommentBatch(tuple(found), int(offset) if more else None)


def parse_replies(html: str) -> tuple[Comment, ...]:
    doc = _parse_tree(html)
    found: list[Comment] = []
    for block in _all(doc, class_name="report-btn-wrapper"):
        report = next((n for n in _nodes(block) if _attr(n, "data-reportable-type") == "reply"), None)
        reply_id = _attr(report, "data-reportable-id") if report else ""
        # The likes sit in the sibling after the wrapper.
        parent = block.parent
        likes = 0
        if parent is not None:
            siblings = [c for c in parent.children if isinstance(c, _Node)]
            index = siblings.index(block)
            if index + 1 < len(siblings):
                likes = _comment_likes(siblings[index + 1])
        comment = _comment(block, reply_id if re.fullmatch(r"[0-9]{1,18}", reply_id) else "")
        if comment is not None:
            found.append(Comment(comment.id, comment.author, comment.when, comment.body, comment.avatar, likes))
    return tuple(found)


def comment_count(html: str) -> int | None:
    """The count on a watch page's comments tab."""
    match = re.search(r'id="tab-comments-count"[^>]*>\s*([0-9][0-9,]*)', html)
    return int(match[1].replace(",", "")) if match else None
