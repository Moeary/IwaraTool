"""Hanime1 public pages and MP4 files. No Iwara cookies, tokens or API headers."""
from __future__ import annotations

import re
import threading
import time


from ...config import app_config
from ...i18n import tr
from .. import net_policy, web_session
from ..html_dom import _Node, _parse_tree
from ..net_errors import unreachable
from ..search.models import SearchFilters, SearchPageResult
from ..search.personal import CollectionPage
from ..site import is_iwara_url
from . import (GENRES, ROOT, SORTS, HanimeError, disabled_message, enabled, invalid_link, is_site_url, key_from_url,
               media_url, native_id, pick_quality, root, subtitle_language, version, visit_url, watch_url)
from .catalog import TagGroups, parse_tag_groups
from .network import file_proxies, page_proxies, refusal, refuse, unreachable as page_unreachable
from .parsing import (Comment, CommentBatch, Detail, _changed, parse_comments, parse_detail, parse_downloads,
                      parse_replies, parse_search, parse_search_link)

_local = threading.local()
_catalog: tuple[float, TagGroups] = (0, ())
_catalog_lock = threading.Lock()


def _remember_tags(doc: _Node) -> TagGroups:
    """Reuse the form already received with the results. Never cache the results or page HTML."""
    global _catalog
    groups = parse_tag_groups(doc)
    if groups:
        _catalog = (time.monotonic() + 3600, groups)
    return groups


def tag_groups() -> TagGroups:
    if not enabled():
        raise HanimeError(disabled_message())
    with _catalog_lock:
        expires, groups = _catalog
        if expires > time.monotonic():
            return groups
        groups = _remember_tags(_parse_tree(_page("/search", {})))
        if not groups:
            raise HanimeError(tr("Could not read Hanime1 tags.", "未能读取 Hanime1 标签。",
                                 "Hanime1 のタグを取得できませんでした。"))
        return groups


def _session(*, page: bool):
    if not enabled():
        raise HanimeError(disabled_message())
    name = "pages" if page else "files"
    session = getattr(_local, name, None)
    if session is None:
        session = web_session.new_session()
        session.trust_env = False  # In particular, do not pick up credentials from .netrc.
        if page:
            net_policy.install(session, min_interval=lambda: max(0.2, app_config.request_min_interval_ms / 1000),
                               max_retries=lambda: min(2, app_config.request_max_retries))
        setattr(_local, name, session)
    session.proxies = page_proxies(root()) if page else {}
    return session


def _page(path: str, params: dict) -> str:
    # The site's own switch for a film with a file for either Chinese: a cookie its two pages go by.
    language = subtitle_language() if path in ("/watch", "/download") else ""
    base = root()
    try:
        with _session(page=True).get(base + path, params=params, allow_redirects=False, timeout=(8, 25),
                                     cookies={"user_lang": language} if language else None,
                                     headers={"Referer": base + "/", "Accept": "text/html,application/xhtml+xml"}) as r:
            refuse(r)
            if r.status_code != 200:
                raise HanimeError(f"Hanime1 HTTP {r.status_code}")
            return r.content.decode("utf-8", "replace")
    except (HanimeError, net_policy.RequestCancelled):
        raise
    except Exception as exc:
        raise page_unreachable(exc) from None


def ping(host: str) -> float:
    """How many seconds a small page takes at one of ``ADDRESSES``; HanimeError says why there is none."""
    base = "https://" + host
    started = time.monotonic()
    try:
        session = _session(page=True)
        session.proxies = page_proxies(base)  # as when this address is the chosen one (each _session() sets them anew)
        with session.get(base + "/login", allow_redirects=False, timeout=(8, 15),
                         headers={"Accept": "text/html,application/xhtml+xml"}) as r:
            if said := refusal(r):
                raise HanimeError(said)
            if r.status_code != 200:
                raise HanimeError(f"HTTP {r.status_code}")
    except (HanimeError, net_policy.RequestCancelled):
        raise
    except Exception as exc:
        raise HanimeError(unreachable(host, exc)) from None
    return time.monotonic() - started


def _json(path: str, params: dict, referer: str) -> dict:
    """An AJAX answer of the watch page (comments): a JSON object, else HanimeError."""
    try:
        with _session(page=True).get(root() + path, params=params, allow_redirects=False, timeout=(8, 25), headers={
                "Referer": visit_url(referer), "Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}) as r:
            refuse(r)
            if r.status_code != 200:
                raise HanimeError(f"Hanime1 HTTP {r.status_code}")
            data = r.json()
    except (HanimeError, net_policy.RequestCancelled):
        raise
    except Exception as exc:
        raise page_unreachable(exc) from None
    if not isinstance(data, dict):
        raise _changed()
    return data


def comments(key: str, offset: int = 0) -> CommentBatch:
    """A video's comments: the first batch (about 100), then from ``offset`` on."""
    params = {"id": _params(key)["v"], "type": "video"}
    if offset:
        params["offset"] = int(offset)
    else:
        params["content"] = "comment-tablink"
    data = _json("/loadComment", params, watch_url(key))
    html = data.get("comments") if not offset else data.get("items_html")
    if not isinstance(html, str):
        raise _changed()
    batch = parse_comments(html)
    if offset:
        more = bool(data.get("has_more"))
        following = data.get("next_offset")
        batch = CommentBatch(batch.comments, int(following) if more and isinstance(following, int) and following > offset
                             else None)
    return batch


def replies(key: str, comment_id: str) -> tuple[Comment, ...]:
    if not re.fullmatch(r"[0-9]{1,18}", str(comment_id or "")):
        return ()
    data = _json("/loadReplies", {"id": comment_id}, watch_url(key))
    html = data.get("replies")
    if not isinstance(html, str):
        raise _changed()
    return parse_replies(html)


def _params(key: str) -> dict:
    value, name = native_id(key), version(key)
    if not value:
        raise HanimeError(invalid_link())
    return {"v": value, "var": name} if name else {"v": value}


def detail(key: str) -> Detail:
    return parse_detail(_page("/watch", _params(key)), key)


def search(filters: SearchFilters, page: int) -> SearchPageResult:
    text = filters.keyword.strip()
    if is_site_url(text):
        key = key_from_url(text)
        if key:
            return SearchPageResult(scope="videos", videos=[detail(key).video], total=1, last_page=0, scanned_pages=1)
        linked = parse_search_link(text)
        if linked is None:
            raise HanimeError(invalid_link())
        filters, text = linked, linked.keyword
    if is_iwara_url(text):
        raise HanimeError(invalid_link())
    params = {"page": page + 1, "sort": SORTS.get(filters.sort, SORTS["date"]), **filters.hanime.params()}
    if text:
        params["query"] = text
    if filters.genre in GENRES:
        params["genre"] = filters.genre
    return _search_page(params, page)


def creator_videos(name: str, page: int) -> CollectionPage:
    """The public author link is a literal search, which may also match unrelated titles."""
    name = name.strip()
    if not name:
        return CollectionPage()
    result = _search_page({"page": page + 1, "sort": SORTS["date"], "query": name}, page)
    return CollectionPage([video for video in result.videos if video.author_name == name], result.next_page)


def _search_page(params: dict, page: int) -> SearchPageResult:
    doc = _parse_tree(_page("/search", params))
    result = parse_search(doc, page)
    if time.monotonic() >= _catalog[0]:
        _remember_tags(doc)
    return result


def download(key: str, preferred: str) -> tuple[str, str]:
    files = parse_downloads(_page("/download", _params(key)), key)
    if not files and version(key):
        files = detail(key).sources  # the video page names its files' version itself
    return pick_quality(files, preferred)


def stream(key: str, quality: str) -> tuple[str, str, str, tuple[str, ...]]:
    result = detail(key)
    url, name = pick_quality(result.sources, quality)
    return url, name, result.video.title, tuple(sorted(result.sources, key=int, reverse=True))


def file_headers(key: str) -> dict[str, str]:
    return {"Referer": watch_url(key) or ROOT + "/"}


def fetch_media(key: str, url: str, *, video: bool, headers=None, proxies=None, timeout=60):
    """A validated, non-redirecting request with only the Range and Referer headers."""
    url = media_url(url, video=video)
    if not url or not native_id(key):
        raise HanimeError(invalid_link())
    request_headers = file_headers(key)
    if headers and "Range" in headers:
        request_headers["Range"] = headers["Range"]
    try:
        response = _session(page=False).get(url, headers=request_headers, stream=True, timeout=timeout,
                                            allow_redirects=False, proxies=file_proxies(url, proxies))
    except (HanimeError, net_policy.RequestCancelled):
        raise
    except Exception as exc:
        raise HanimeError(unreachable("Hanime1", exc)) from None
    mime = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    expected = (mime.startswith("video/") or mime == "application/octet-stream") if video else mime.startswith("image/")
    if 300 <= response.status_code < 400 or (response.status_code in (200, 206) and not expected):
        response.close()
        raise HanimeError(tr("Unexpected response from Hanime1", "Hanime1 文件响应异常", "Hanime1 の応答が不正です"))
    return response


class CoverSession:
    """Adapter for the shared image cache, using the page proxy for artwork."""

    def __init__(self, key: str):
        self.key = key

    def get(self, url: str, **kwargs):
        return fetch_media(self.key, url, video=False, proxies=page_proxies(url), timeout=kwargs.get("timeout", 30))
