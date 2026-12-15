"""What the comment list of a detail page shows, without a UI framework."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...core.search.normalize import avatar_url
from ...i18n import tr
from .detail_text import format_date, linkify


@dataclass(frozen=True, slots=True)
class CommentView:
    id: str
    author_name: str
    meta: str  # "@username · date"
    body_html: str  # links made clickable
    avatar_key: str
    avatar_url: str
    reply_count: int
    body: str = ""  # plain text, for link_segments

    def replies_label(self) -> str:
        count = self.reply_count
        return tr(f"Show {count} replies", f"查看 {count} 条回复", f"{count} 件の返信を表示")


@dataclass(frozen=True, slots=True)
class CommentPage:
    number: int
    rows: list[CommentView]
    total: int | None
    has_next: bool


def comment_page(number: int, rows: list[dict], total: int | None, limit: int) -> CommentPage:
    has_next = (more_comments_available(total, (number + 1) * limit, rows) if total is not None
                else len(rows) >= limit)
    return CommentPage(number, [comment_view(row) for row in rows if isinstance(row, dict)], total, has_next)


def comment_view(row: dict[str, Any]) -> CommentView:
    comment_id = str(row.get("id") or "")
    user = row.get("user") if isinstance(row.get("user"), dict) else {}
    return CommentView(
        id=comment_id,
        author_name=str(user.get("name") or user.get("username") or "?"),
        meta=f"@{user.get('username', '')} · {format_date(row.get('createdAt', ''))}",
        body_html=linkify(str(row.get("body") or "")),
        avatar_key=str(user.get("id") or comment_id),
        avatar_url=avatar_url(user),
        reply_count=int(row.get("numReplies") or 0),
        body=str(row.get("body") or ""),
    )


def hanime_comment_view(comment) -> CommentView:
    """A Hanime1 comment (``hanime1.parsing.Comment``): the site gives a relative time and no username."""
    import re

    # The avatar is cached once per user (the path carries the user's number); the default icon once.
    user = re.search(r"/avatar/([1-9][0-9]{0,17})-", comment.avatar or "")
    parts = [comment.when] if comment.when else []
    if comment.likes:
        parts.append(tr(f"{comment.likes} likes", f"{comment.likes} 赞", f"{comment.likes} いいね"))
    return CommentView(
        id=comment.id,
        author_name=comment.author,
        meta=" · ".join(parts),
        body_html=linkify(comment.body),
        avatar_key="hanime1-" + (user[1] if user else "1"),
        avatar_url=comment.avatar,
        reply_count=comment.replies,
        body=comment.body,
    )


def comments_title(total: int | None) -> str:
    if total is None:
        return tr("Comments", "评论", "コメント")
    return tr(f"Comments ({total})", f"评论（{total}）", f"コメント（{total}）")


def comments_hint(error: str, shown: int) -> str:
    """The line under the list: the error, "no comments yet", or nothing."""

    if error:
        return error
    if not shown:
        return tr("No comments yet", "暂无评论", "コメントはまだありません")
    return ""


def more_comments_available(total: int | None, shown: int, last_page: list) -> bool:
    return total is not None and shown < total and bool(last_page)
