"""The Hanime1 part of a post's page (``DetailModel``).

One public page gives the details, the versions of the film and the lists beside it; the comments are a
second request.  A version is a video with a key and a page of its own (``core/hanime1``), but what the
site says about the film is the same there: choosing one opens its page from what is loaded already.
"""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from ...core import hanime1
from ...presentation.media import detail_info
from ...presentation.media.cards import video_card
from ...presentation.media.comments import CommentPage, hanime_comment_view

if TYPE_CHECKING:
    from ...core.hanime1.parsing import Comment, Detail, Version

COMMENTS_PREVIEW_LIMIT = 3
COMMENTS_PAGE_SIZE = 12
# What the pages of a film's versions have in common, as one hands it to the next.
_SHARED = ("comments", "comment_total", "comment_error", "comments_open", "comment_page", "replies")


class HanimeDetail:
    """Mixed into ``DetailModel``, which owns ``state``, ``store`` and ``info``."""

    film: "Detail | None" = None  # the page as read, with this version chosen
    _hanime_comments: "tuple[Comment, ...]" = ()  # in the site's order
    _hanime_next: int | None = 0  # the next offset to ask for; None when all are here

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
        self._show_hanime(result)
        await self._load_hanime_comments()

    def _show_hanime(self, result: "Detail") -> None:
        state = self.state
        self.film = result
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

    # ── versions and subtitle files ──────────────────────────────────────────

    def versions(self) -> "tuple[Version, ...]":
        return self.film.versions if self.film is not None else ()

    def has_both_subtitles(self) -> bool:
        """The film has one file with traditional and one with simplified Chinese subtitles."""
        return self.film is not None and bool(self.film.subtitles)

    def version(self, key: str):
        """The model of another version's page, shown at once: this page said all there is to say."""
        other = self.store.model("video", key)
        if other is self or self.film is None or other.started:
            return other
        other.started = True
        other._show_hanime(self.film.at(key))
        other._hanime_comments, other._hanime_next = self._hanime_comments, self._hanime_next
        for name in _SHARED:
            setattr(other.state, name, getattr(self.state, name))
        if not self._hanime_comments and self._hanime_next is not None:  # still on their way here
            other._request = asyncio.create_task(other._load_hanime_comments())
        return other

    def choose_subtitles(self, language: str) -> None:
        """Every film's from now on, as on the site; a film playing goes on with the other file."""
        from ...config import app_config

        if language in hanime1.SUBTITLES:
            app_config.hanime1_subtitles = language
            self.state.revision += 1

    # ── comments ─────────────────────────────────────────────────────────────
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
        self._hanime_comments += tuple(c for c in batch.comments if c.id not in known)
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
