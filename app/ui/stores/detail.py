"""A post's detail page: the record, related posts, comments, likes.

``DetailStore`` keeps the last few posts on the shell, so Back to a post
repaints from the answers already fetched (no new request, comments and
opened replies kept).  Each ``DetailModel`` loads off the loop and pins the
site the post was opened on, like the old view.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

import flet as ft

from ...core import hanime1, site as sites
from ...core.home.feed import MODE_AUTHOR, MODE_BROWSE
from ...core.home.loading import call_with_client, load_comments, load_detail, load_feed_page
from ...core.playback import video_player
from ...core.rating import api_rating, filter_by_rating
from ...core.search.models import SearchVideo
from ...core.search.normalize import normalize_image, normalize_video
from ...logging_setup import get_logger
from ...presentation import preferences
from ...presentation.history.library import saved_post
from ...presentation.media import comments as comment_text
from ...presentation.media import detail_info
from ...presentation.media.cards import CardView, video_card
from ...presentation.media.comments import CommentPage, CommentView, comment_page, comment_view, hanime_comment_view

logger = get_logger(__name__)

KEEP_POSTS = 12
RECENT_LIMIT = 3
COMMENTS_PREVIEW_LIMIT = 3
COMMENTS_PAGE_SIZE = 12


@ft.observable
@dataclass
class DetailViewState:
    loading: bool = True
    error: str = ""
    video: SearchVideo | None = None
    revision: int = 0  # the record changed (likes after a like, …)
    liked: bool = False
    like_busy: bool = False
    playing: bool = False  # the cover turned into the player (reset on leaving the page)
    local: str = ""  # the downloaded copy (file, or its NAS URL): plays even when the post cannot load
    author: detail_info.AuthorInfo | None = None
    recent: list[CardView] = field(default_factory=list)
    related: list[CardView] = field(default_factory=list)
    comments: list[CommentView] = field(default_factory=list)
    comment_total: int | None = None
    comment_error: str = ""
    comments_loading: bool = False
    comments_open: bool = False
    comment_page: CommentPage | None = None
    comment_page_loading: bool = False
    comment_page_error: str = ""
    replies: dict[str, CommentPage] = field(default_factory=dict)
    replies_loading: frozenset[str] = field(default_factory=frozenset)


class DetailModel:
    def __init__(self, store: "DetailStore", kind: str, item_id: str):
        self.store = store
        self.kind = "image" if kind == "image" else "video"
        self.item_id = str(item_id)
        self.is_hanime = self.kind == "video" and bool(hanime1.native_id(self.item_id))
        self._hanime_comments: list = []  # hanime1.parsing.Comment, in the site's order
        self._hanime_next: int | None = 0  # the next offset to ask for; None when all are here
        self.site = sites.current_site()
        self.info: dict[str, Any] = {}
        self.related: dict[str, SearchVideo] = {}
        self.recent: dict[str, SearchVideo] = {}
        self._recent_request: tuple | None = None
        self.state = DetailViewState()
        self.started = False
        self._saved: SearchVideo | None = None  # the post as the downloaded copy's record knows it
        self._request: asyncio.Task | None = None
        self._discarded = False

    # ── what the page shows ──────────────────────────────────────────────────

    @property
    def page_url(self) -> str:
        return detail_info.page_url(self.kind, self.item_id, self.site)

    @property
    def can_play(self) -> bool:
        video = self.state.video
        if self.kind != "video" or video is None:
            return False
        return video.downloadable or bool(self.state.local)

    async def check_local(self) -> None:
        """Look for a downloaded copy (each visit: it may have just finished downloading)."""
        if self.kind != "video":
            return
        try:
            self.state.local = await asyncio.to_thread(video_player.downloaded_target, self.item_id, self.store.manager)
            if self.state.local and self.state.video is None:
                self._saved = await asyncio.to_thread(saved_post, self.item_id, self.store.manager)
        except Exception:
            logger.debug("Looking for a downloaded copy failed", exc_info=True)

    def meta_text(self) -> str:
        return detail_info.meta_text(self.state.video, self.kind) if self.state.video else ""

    def tags(self) -> list[tuple[str, str]]:
        if self.is_hanime:
            return detail_info.tag_chips(self.info.get("tags"))
        return detail_info.tag_chips(self.info.get("tags"), getattr(self.store.manager, "tag_dictionary", None))

    def gallery(self) -> list[detail_info.GalleryFile]:
        return [detail_info.gallery_file(f) for f in detail_info.gallery_files(self.info)] if self.kind == "image" else []

    def description(self) -> str:
        return str(self.info.get("body") or "").strip()

    def quality(self) -> str:
        return detail_info.file_quality(self.info)

    def embedded(self) -> bool:
        return self.kind == "video" and self.state.video is not None and not self.state.video.downloadable and bool(self.info.get("embedUrl"))

    def comments_title(self) -> str:
        return comment_text.comments_title(self.state.comment_total)

    # ── loading ──────────────────────────────────────────────────────────────

    def _can_read_hanime(self) -> bool:
        return preferences.can_browse_hanime(active=getattr(self.store.shell.state, "hanime", False))

    async def start(self, preview: SearchVideo | None = None) -> None:
        if self._discarded or self.store.closed or (self.is_hanime and not self._can_read_hanime()):
            return
        # The first resize can unmount a phone's detail body while the request is
        # running. The cached model owns that work and the next body joins it.
        if self._request is not None and not self._request.done():
            await asyncio.shield(self._request)
            return
        if self.started:
            return
        self.started = True
        if preview is not None:
            self.state.video = preview
            if not self.is_hanime:
                self.site = sites.site_of_item(preview, self.site)
                self.state.liked = bool(preview.raw.get("liked"))
        self._request = asyncio.create_task(self._load_hanime() if self.is_hanime else self._load_iwara())
        await asyncio.shield(self._request)

    def discard(self) -> None:
        self._discarded = True
        if self._request is not None and not self._request.done():
            self._request.cancel()

    async def _load_iwara(self) -> None:
        loop = asyncio.get_running_loop()

        def deliver(fn, *args):
            if not self._discarded:
                loop.call_soon_threadsafe(fn, *args)

        def work():
            with sites.site_scope(self.site):
                load_detail(
                    self.store.manager, self.kind, self.item_id,
                    on_info=lambda info, error: deliver(self._on_info, info, error),
                    on_related=lambda videos: deliver(self._on_related, videos),
                    on_comments=lambda rows, total, error: deliver(self._on_comments, rows, total, error),
                    comments_limit=COMMENTS_PREVIEW_LIMIT,
                    should_stop=lambda: self.store.closed or self._discarded,
                )

        self.state.comments_loading = True
        try:
            await asyncio.to_thread(work)
        except Exception as exc:
            logger.exception("Loading a post failed")
            self._on_info(None, str(exc))
        self.state.loading = False
        self.state.comments_loading = False

    async def _load_hanime(self) -> None:
        """One public page supplies the details, site playlist and related cards."""
        from ...core.hanime1.client import detail

        state = self.state
        state.loading = True
        try:
            result = await asyncio.to_thread(detail, self.item_id)
        except Exception as exc:
            self._on_info(None, str(exc))
            return
        if self.store.closed or not self._can_read_hanime():
            self.started = False
            state.loading = False
            return
        state.video = result.video
        self.info = result.metadata()
        if result.sources:
            self.info["file"]["height"] = max(map(int, result.sources))
        state.author = detail_info.author_of(self.info)
        videos = result.series
        state.recent = [video_card(v) for v in videos]
        self.recent = {card.key: video for card, video in zip(state.recent, videos)}
        listed = {v.video_id for v in videos}
        self._on_related([v for v in result.related if v.video_id not in listed])
        state.loading = False
        state.error = ""
        state.comment_total = result.comment_count
        state.revision += 1
        await self._load_hanime_comments()

    # Hanime1 sends about 100 comments at once and the rest by offset: they are kept here and shown
    # a page at a time like Iwara's.
    async def _load_hanime_comments(self) -> bool:
        """The next batch; False when it failed (the error is on the state)."""
        from ...core.hanime1.client import comments

        state = self.state
        offset = self._hanime_next
        if offset is None:
            return True
        state.comments_loading = not self._hanime_comments
        try:
            batch = await asyncio.to_thread(comments, self.item_id, offset)
        except Exception as exc:
            message = str(exc)
            if self._hanime_comments or state.comments_open:
                state.comment_page_error = message
            else:
                state.comment_error = message
            return False
        finally:
            state.comments_loading = False
        if self._discarded or self.store.closed:
            return False
        known = {c.id for c in self._hanime_comments}
        self._hanime_comments += [c for c in batch.comments if c.id not in known]
        self._hanime_next = batch.next_offset
        state.comment_error = ""
        state.comments = [hanime_comment_view(c) for c in self._hanime_comments[:COMMENTS_PREVIEW_LIMIT]]
        if batch.next_offset is None:
            state.comment_total = len(self._hanime_comments)
        elif state.comment_total is None or state.comment_total < len(self._hanime_comments):
            state.comment_total = len(self._hanime_comments)
        return True

    async def _hanime_comment_page(self, page: int) -> None:
        state = self.state
        end = (page + 1) * COMMENTS_PAGE_SIZE
        while len(self._hanime_comments) < end and self._hanime_next is not None:
            if not await self._load_hanime_comments():
                return
        rows = self._hanime_comments[page * COMMENTS_PAGE_SIZE:end]
        if page and not rows:
            return
        has_next = len(self._hanime_comments) > end or self._hanime_next is not None
        state.comment_page = CommentPage(page, [hanime_comment_view(c) for c in rows], state.comment_total, has_next)

    async def _hanime_replies(self, comment_id: str) -> None:
        from ...core.hanime1.client import replies

        state = self.state
        state.replies_loading = state.replies_loading | {comment_id}
        try:
            found = await asyncio.to_thread(replies, self.item_id, comment_id)
        except Exception as exc:
            from ..services.notify import notice

            notice(self.store.shell.page, "warning", str(exc))
            return
        finally:
            state.replies_loading = state.replies_loading - {comment_id}
        rows = [hanime_comment_view(c) for c in found]
        state.replies = {**state.replies, comment_id: CommentPage(0, rows, len(rows), False)}

    def _on_info(self, info: dict | None, error: str) -> None:
        state = self.state
        state.loading = False
        if not isinstance(info, dict):
            state.error = detail_info.load_failed_text(error)
            if state.video is None and state.local:
                state.video = self._saved  # opened by its link: the page still has a title and plays the copy (#56)
            state.comments_loading = False
            self.started = False  # a later visit tries again
            return
        self.info = info
        self.site = sites.site_of_item(info, self.site) or self.site
        video = (normalize_image if self.kind == "image" else normalize_video)(info)
        if video is not None:
            if state.video is not None and not video.thumbnail_url:
                video.thumbnail_url = state.video.thumbnail_url
            state.video = video
        state.liked = bool(info.get("liked", state.liked))
        state.author = detail_info.author_of(info, video)
        state.error = ""
        state.revision += 1

    def _on_related(self, videos: list[SearchVideo]) -> None:
        videos = [v for v in videos if isinstance(v, SearchVideo)]
        if not self.is_hanime:
            videos = detail_info.rated_related(videos)
        self.related = {}
        cards = []
        for video in videos:
            card = video_card(video)
            if card.key not in self.related and video.video_id != self.item_id:
                self.related[card.key] = video
                cards.append(card)
        self.state.related = cards

    async def load_recent(self, rating: str) -> None:
        author = self.state.author
        if author is None or self.is_hanime:
            return
        request = (self.site, author.username, author.user_id, rating)
        if request == self._recent_request:
            return
        self._recent_request = request
        self.recent = {}
        self.state.recent = []

        def work():
            params = {"sort": "date", "rating": api_rating(rating)}
            if author.user_id:
                params["user"] = author.user_id
            with sites.site_scope(request[0]):
                return load_feed_page(self.store.manager, "video", params, 0, RECENT_LIMIT + 1,
                                      mode=MODE_BROWSE if author.user_id else MODE_AUTHOR, value=author.username)

        try:
            result = await asyncio.to_thread(work)
        except asyncio.CancelledError:
            if self._recent_request is request:
                self._recent_request = None
            raise
        if self._recent_request is not request or self.store.closed:
            return
        if result.error:
            self._recent_request = None
            logger.debug("Could not load recent posts for %s: %s", author.username, result.error)
            return
        cards = []
        for video in filter_by_rating(result.items, rating):
            card = video_card(video)
            if video.video_id != self.item_id and card.key not in self.recent:
                self.recent[card.key] = video
                cards.append(card)
                if len(cards) == RECENT_LIMIT:
                    break
        self.state.recent = cards

    def _on_comments(self, rows: list[dict], total: int | None, error: str) -> None:
        state = self.state
        state.comments = [comment_view(row) for row in rows[:COMMENTS_PREVIEW_LIMIT] if isinstance(row, dict)]
        state.comment_total = total
        state.comment_error = error
        state.comments_loading = False

    async def open_comments(self) -> None:
        self.state.comments_open = True
        if self.state.comment_page is None:
            await self.load_comment_page(0)

    async def load_comment_page(self, page: int) -> None:
        state = self.state
        if page < 0 or state.comment_page_loading:
            return
        state.comment_page_loading = True
        state.comment_page_error = ""
        try:
            if self.is_hanime:
                await self._hanime_comment_page(page)
                return
            rows, total, error = await asyncio.to_thread(self._comments, page, "")
            if error:
                state.comment_page_error = error
                return
            state.comment_page = comment_page(page, rows, total, COMMENTS_PAGE_SIZE)
            if total is not None:
                state.comment_total = total
        finally:
            state.comment_page_loading = False

    async def load_replies(self, comment_id: str, page: int = 0) -> None:
        state = self.state
        current = state.replies.get(comment_id)
        if page < 0 or comment_id in state.replies_loading or (current is not None and current.number == page):
            return
        if self.is_hanime:
            await self._hanime_replies(comment_id)
            return
        state.replies_loading = state.replies_loading | {comment_id}
        try:
            rows, total, error = await asyncio.to_thread(self._comments, page, comment_id)
        finally:
            state.replies_loading = state.replies_loading - {comment_id}
        if error and not rows:
            from ..services.notify import notice

            notice(self.store.shell.page, "warning", error)
            return
        state.replies = {**state.replies, comment_id: comment_page(page, rows, total, COMMENTS_PAGE_SIZE)}

    def _comments(self, page: int, parent: str):
        with sites.site_scope(self.site):
            return load_comments(self.store.manager, self.kind, self.item_id, page=page, parent=parent,
                                 limit=COMMENTS_PAGE_SIZE)

    # ── like ─────────────────────────────────────────────────────────────────

    async def toggle_like(self) -> None:
        from ..services.notify import notice

        state = self.state
        if (self.is_hanime or self._discarded or self.store.closed or state.loading
                or state.error or state.like_busy or state.video is None):
            return
        page = self.store.shell.page
        if not self.store.shell.state.logged_in:
            notice(page, "warning", *detail_info.sign_in_to_like())
            return
        wanted = not state.liked
        kind, item_id = self.kind, self.item_id
        shell = self.store.shell
        epoch = getattr(shell.state, "iwara_login_epoch", 0)
        state.like_busy = True

        def work():
            with sites.site_scope(self.site):
                return call_with_client(self.store.manager, lambda client: client.set_liked(kind, item_id, wanted))

        try:
            result, error = await asyncio.to_thread(work)
        finally:
            state.like_busy = False
        if (self.store.closed or epoch != getattr(shell.state, "iwara_login_epoch", 0)
                or not shell.state.logged_in):
            return
        ok, message = result if isinstance(result, tuple) and len(result) == 2 else (False, error)
        if not ok:
            notice(page, "error", detail_info.like_failed_title(), str(message or error))
            return
        state.liked = wanted
        self.info["liked"] = wanted
        if (self.kind == "video" and (likes := getattr(shell, "likes", None))
                and likes.key[:2] == ("likes", self.site)):
            likes.changed(item_id, removed=not wanted)
        if state.video is not None:
            state.video.likes = max(0, state.video.likes + (1 if wanted else -1))
        state.revision += 1


class DetailStore:
    def __init__(self, shell, manager: Any):
        self.shell = shell
        self.manager = manager
        self.closed = False
        self._models: OrderedDict[tuple[str, str], DetailModel] = OrderedDict()
        self.previews: dict[str, SearchVideo] = {}  # what the card already knew, painted at once

    def model(self, kind: str, item_id: str) -> DetailModel:
        key = ("image" if kind == "image" else "video", str(item_id))
        model = self._models.get(key)
        if model is None:
            model = self._models[key] = DetailModel(self, *key)
        self._models.move_to_end(key)
        while len(self._models) > KEEP_POSTS:
            _, evicted = self._models.popitem(last=False)
            evicted.discard()
        return model

    def remember(self, video: SearchVideo | None, key: str = "") -> None:
        key = key or (video.video_id if video is not None else "")
        if isinstance(video, SearchVideo) and key:
            self.previews[key] = video
            if len(self.previews) > 200:
                self.previews.pop(next(iter(self.previews)))

    def clear_site(self, *, hanime: bool) -> None:
        """An account change must not retain the previous user's liked flag or private previews."""
        for key, model in list(self._models.items()):
            if model.is_hanime == hanime:
                self._models.pop(key).discard()
        for key in list(self.previews):
            if bool(hanime1.native_id(key)) == hanime:
                self.previews.pop(key)

    def close(self) -> None:
        self.closed = True
        for model in self._models.values():
            model.discard()
