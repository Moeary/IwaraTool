"""Parse Hanime1's own account marker, video forms and personal collections.

No user HTML, signed media URLs or form tokens are copied to library metadata.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urljoin, urlsplit

from ...i18n import tr
from ..html_dom import _Node, _all, _attr, _classes, _first, _nodes
from ..search.models import SearchVideo
from ..search.personal import CollectionPage
from . import ROOT, SOURCE, HanimeError, film_key, is_site_url, key_from_url, native_id, watch_url
from .parsing import _by_id, _cards, _changed, _cover, _duration, _text

_ID = re.compile(r"[1-9][0-9]{0,17}")
LIST_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
SAVE = "save"


class SignInRequired(HanimeError):
    def __init__(self):
        super().__init__(tr("Sign in to Hanime1 again.", "请重新登录 Hanime1。", "Hanime1 に再ログインしてください。"))


@dataclass(frozen=True)
class SaveOption:
    key: str
    title: str
    selected: bool
    private: bool = False


@dataclass(frozen=True)
class Actions:
    artist: str = ""
    following: bool = False
    options: tuple[SaveOption, ...] = ()

    def option(self, key: str) -> SaveOption | None:
        return next((x for x in self.options if x.key == key), None)


@dataclass(frozen=True)
class WatchForm:
    actions: Actions
    csrf: str = field(default="", repr=False)
    subscribe_csrf: str = field(default="", repr=False)


def _internal_link(href: str):
    try:
        link = urljoin(ROOT, href)
        if href and is_site_url(link):
            return urlsplit(link)
    except ValueError:
        pass
    return None


def _input(node: _Node | None, name: str) -> _Node | None:
    return next((el for el in _all(node, tag="input") if _attr(el, "name") == name), None) if node else None


def _value(node: _Node | None, name: str) -> str:
    return _attr(_input(node, name), "value").strip()


def _meta(doc: _Node, name: str) -> str:
    return next((_attr(el, "content").strip() for el in _all(doc, tag="meta") if _attr(el, "name") == name), "")


def identity(doc: _Node) -> str:
    """Do not confuse the uploader, a linked profile, or a guest cookie with the current user."""
    ids = set()
    for link in _nodes(doc):
        if link.tag not in ("a", "form"):
            continue
        href = _attr(link, "href" if link.tag == "a" else "action")
        if "/edit" in href and (url := _internal_link(href)):
            if match := re.fullmatch(r"/user/([1-9][0-9]{0,17})/edit/?", url.path):
                ids.add(match[1])
    for name in ("auth-user-id", "current-user-id", "user-id", "user_id", "userId"):
        if _ID.fullmatch(value := _meta(doc, name)):
            ids.add(value)
    for name in ("subscribe-user-id", "comment-user-id", "like-user-id", "comment-like-user-id"):
        if _ID.fullmatch(value := _value(doc, name)):
            ids.add(value)
    return next(iter(ids)) if len(ids) == 1 else ""


def require_identity(doc: _Node, expected: str = "") -> str:
    """An unfamiliar document is not proof that a saved session has expired."""
    owner = identity(doc)
    if owner:
        if expected and owner != expected:
            raise SignInRequired()
        return owner
    for node in _nodes(doc):
        if node.tag not in ("form", "a"):
            continue
        href = _attr(node, "action" if node.tag == "form" else "href")
        if "/login" in href and (url := _internal_link(href)) and url.path.rstrip("/") == "/login":
            raise SignInRequired()
    raise _changed()


def account_name(doc: _Node) -> str:
    return _value(doc, "name")[:80]


def save_options(node: _Node | None, *, wrapped_only: bool = False) -> tuple[SaveOption, ...]:
    """Accept both form labels and the site's separate Watch Later / playlist wrappers."""
    if not node:
        return ()
    options = {}
    for box in _all(node, tag="input"):
        key = _attr(box, "id")
        if key != SAVE and not _ID.fullmatch(key):
            continue
        if _attr(box, "type").lower() not in ("", "checkbox") or "disabled" in box.attrs:
            continue
        parent, label, wrapper = box.parent, None, None
        while parent and parent is not node:
            if parent.tag == "label":
                label = parent
            if ("playlist-checkbox-wrapper" in _classes(parent)
                    or (key == SAVE and _attr(parent, "id") == "playlist-save-checkbox")):
                wrapper = parent
                break
            parent = parent.parent
        if not wrapper and (wrapped_only or "playlist-checkbox" not in _classes(box)):
            continue
        if not label:
            label = wrapper or next((el for el in _all(node, tag="label") if _attr(el, "for") == key), None)
        title = (_text(_first(label, tag="span")) or _text(label)) if label else ""
        icon = _attr(_first(label, tag="img"), "src") if label else ""
        if key in options and options[key].selected != ("checked" in box.attrs):
            raise _changed()
        options[key] = SaveOption(key, title[:140] or key, "checked" in box.attrs, "private" in icon.lower())
    return tuple(options.values())


def watch_form(doc: _Node, key: str, user_id: str) -> WatchForm:
    if not _ID.fullmatch(user_id):
        raise SignInRequired()
    token = _meta(doc, "csrf-token")
    canonical = next((_attr(el, "content") for el in _all(doc, tag="meta") if _attr(el, "property") == "og:url"), "")
    if not native_id(key) or (canonical and film_key(key_from_url(canonical)) != film_key(key)):
        raise HanimeError(tr("The video changed. Refresh first.", "作品已变更，请刷新后重试。", "動画を再読み込みしてください。"))
    save = _by_id(doc, "video-save-form")
    # Some layouts render the checkboxes outside the form. Bind these to a
    # verified canonical video URL, never to an arbitrary page with checkboxes.
    field = _input(save or doc, "playlist-video-id")
    if field and _attr(field, "value").strip() != native_id(key):
        raise _changed()
    if save and not (field or canonical):
        raise _changed()
    options = save_options(save)
    if not options and canonical:
        options = save_options(doc, wrapped_only=True)
    sub = _by_id(doc, "video-subscribe-form") or _by_id(doc, "video-subscribe-form-wrapper")
    artist = _value(sub, "subscribe-artist-id")
    status = _value(sub, "subscribe-status")
    # Some templates use zero as a placeholder. The caller has already
    # checked this document's account marker against the verified profile.
    if _value(sub, "subscribe-user-id") not in ("", "0", user_id):
        raise SignInRequired()
    if (not _ID.fullmatch(artist) or artist == user_id or not _input(sub, "subscribe-status")
            or not (canonical or save) or status not in ("", "0", "1")):
        artist = ""
    return WatchForm(Actions(artist, bool(artist) and status == "1", options),
                     _value(save, "_token") or token, _value(sub, "_token") or token)


def playlists(doc: _Node) -> tuple[tuple[str, str], ...]:
    found = {}
    for card in _all(doc, class_name="video-item-container"):
        link = _first(card, class_name="video-link") or _first(card, tag="a")
        url = _internal_link(_attr(link, "href"))
        if not url or url.path.rstrip("/") != "/playlist":
            continue
        key = parse_qs(url.query).get("list", [""])[0]
        title = _text(_first(card, class_name="title")) or _attr(card, "title")
        if LIST_ID.fullmatch(key) and title:
            found[key] = title[:140]
    return tuple(found.items())


def _creators(doc: _Node) -> tuple[str, ...]:
    names = {}
    for card in _all(doc, class_name="subscriptions-artist-card"):
        if "artist-option" in _classes(card):
            name = _text(_first(card, class_name="search-artist-title"))
            if name and len(name) <= 160:
                names[name] = None
    return tuple(names)


def next_page(doc: _Node, page: int) -> int | None:
    for nav in _all(doc, class_name="pagination"):
        for a in _all(nav, tag="a"):
            if url := _internal_link(_attr(a, "href")):
                target = parse_qs(url.query).get("page", [""])[0]
                if target.isdecimal() and len(target) < 8 and int(target) > page + 1:
                    return page + 1
    return None


def collection(doc: _Node, page: int, *, subscriptions: bool = False, playlist: bool = False) -> CollectionPage:
    """Subscriptions, Watch Later and custom playlists have three different card layouts."""
    found = {}
    if playlist:
        body = _first(doc, class_name="video-playlist-wrapper") or doc
    else:
        body = (_first(doc, class_name="search-rows-wrapper") or _first(doc, class_name="home-rows-videos-wrapper")
                or _first(doc, tag="main") or doc)
        found = {v.video_id: v for v in _cards(body, limit=1000)}
    # Only fall back to image anchors on a Watch Later page without regular cards.
    nodes = (_all(body, class_name="playlist-video-card") if playlist else
             _all(body, tag="a") if not found and not subscriptions else ())
    for node in nodes:
        if not playlist and not _first(node, tag="img"):
            continue
        anchor = next((a for a in _all(node, tag="a") if "/watch?" in _attr(a, "href")), None) if playlist else node
        link = _internal_link(_attr(anchor, "href"))
        if not link or link.path.rstrip("/") != "/watch":
            continue
        key = key_from_url(link.geturl())
        if not key or key in found:
            continue
        title = (_text(_first(node, class_name="video-title") or _first(node, class_name="title"))
                 or _attr(anchor, "title") or _attr(_first(node, tag="img"), "alt") or _attr(node, "title"))
        if not title:
            continue
        author = _first(node, class_name="meta-author") or _first(node, class_name="subtitle")
        name = _text(_first(author, tag="a")) if author else ""
        found[key] = SearchVideo(
            key, title, source_kind=SOURCE, source_url=watch_url(key), download_video_id=key,
            author_name=name, author_username=name, thumbnail_url=_cover(node), rating="ecchi",
            duration=_duration(_text(_first(node, class_name="duration"))), likes_known=False,
        )
    if not found and (playlist and nodes or not playlist and _first(body, class_name="video-item-container")):
        raise _changed()
    return CollectionPage(list(found.values()), next_page(doc, page) if found else None,
                          creators=_creators(doc) if subscriptions else ())
