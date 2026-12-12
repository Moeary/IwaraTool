"""Linked descriptions, Iwara comment threads, replies and pagination."""
from __future__ import annotations

import flet as ft

from ....i18n import tr
from ....presentation.media.comments import CommentPage, CommentView, comments_hint
from ....presentation.media.detail_text import link_segments
from ...components.cover import Cover
from ...icons import AppIcon, StateIcon
from ...stores.detail import DetailModel
from ...theme import palette_for, text_style
from ...tokens import TYPE, Size, Space

COMMENT_AVATAR = 32


def linked_text(text: str, style: ft.TextStyle, link_color: str, *, preview: bool = False) -> ft.Text:
    spans = [
        ft.TextSpan(piece, url=url, style=ft.TextStyle(color=link_color, decoration=ft.TextDecoration.UNDERLINE))
        if url else ft.TextSpan(piece)
        for piece, url in link_segments(text)
    ]
    return ft.Text(spans=spans, style=style, selectable=not preview, max_lines=3 if preview else None,
                   overflow=ft.TextOverflow.ELLIPSIS if preview else None)


def _comment_pager(page: CommentPage, loading: bool, on_page) -> ft.Control:
    number = page.number + 1
    return ft.Row(spacing=Space.XS, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
        ft.IconButton(icon=AppIcon.CHEVRON_LEFT, tooltip=tr("Previous page", "上一页", "前のページ"),
                      disabled=loading or page.number == 0, on_click=lambda _e: on_page(page.number - 1)),
        ft.Text(tr(f"Page {number}", f"第 {number} 页", f"{number} ページ"), style=text_style(TYPE.meta)),
        ft.IconButton(icon=AppIcon.CHEVRON_RIGHT, tooltip=tr("Next page", "下一页", "次のページ"),
                      disabled=loading or not page.has_next, on_click=lambda _e: on_page(page.number + 1)),
    ])


def _comment(shell, model: DetailModel, comment: CommentView, *, reply: bool = False, preview: bool = False) -> ft.Control:
    palette = palette_for(shell.page)
    state = model.state
    body: list[ft.Control] = [
        ft.Row(spacing=Space.SM, controls=[
            ft.Text(comment.author_name, style=text_style(TYPE.label), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text(comment.meta, style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS, expand=True),
        ]),
        linked_text(comment.body, text_style(TYPE.body), palette.primary, preview=preview),
    ]
    if not (preview or reply) and comment.id and comment.reply_count:
        replies = state.replies.get(comment.id)
        loading = comment.id in state.replies_loading
        if replies is None:
            body.append(ft.TextButton(
                content=comment.replies_label(), disabled=loading,
                icon=StateIcon.EXPAND.rest,
                on_click=lambda _e: shell.page.run_task(model.load_replies, comment.id),
            ))
        else:
            body.extend(_comment(shell, model, row, reply=True) for row in replies.rows)
            if replies.number or replies.has_next:
                body.append(_comment_pager(replies, loading, lambda page: shell.page.run_task(model.load_replies, comment.id, page)))
    return ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.START, controls=[
        Cover("avatar", comment.avatar_key, comment.avatar_url, COMMENT_AVATAR, aspect=1, round=True, icon=AppIcon.AUTHOR),
        ft.Column(spacing=Space.XS, expand=True, controls=body),
    ])


def comment_section(shell, model: DetailModel) -> ft.Control:
    state = model.state
    palette = palette_for(shell.page)
    title = ft.Text(model.comments_title(), expand=True, style=text_style(TYPE.section_title_compact))
    controls: list[ft.Control] = []
    if state.comments_open:
        controls.append(ft.Row(controls=[title, ft.TextButton(
            content=tr("Collapse comments", "收起评论", "コメントを折りたたむ"), icon=StateIcon.EXPAND.active,
            on_click=lambda _e: setattr(state, "comments_open", False),
        )]))
        current = state.comment_page
        if current is not None:
            if current.rows:
                controls.append(ft.ListView(
                    key=f"comments:{current.number}",
                    height=max(140, min(420, shell.state.layout.usable_height * 0.6)), spacing=Space.LG,
                    controls=[_comment(shell, model, row) for row in current.rows],
                ))
            else:
                controls.append(ft.Text(comments_hint("", 0), color=palette.on_surface_variant))
            if current.number or current.has_next:
                controls.append(_comment_pager(current, state.comment_page_loading,
                                               lambda page: shell.page.run_task(model.load_comment_page, page)))
        if state.comment_page_error:
            controls.append(ft.Text(state.comment_page_error, color=palette.danger.fg))
            if current is None:
                controls.append(ft.TextButton(content=tr("Try again", "重试", "再試行"),
                                              on_click=lambda _e: shell.page.run_task(model.load_comment_page, 0)))
        if state.comment_page_loading:
            controls.append(ft.ProgressRing(width=Size.ICON_LG, height=Size.ICON_LG))
        return ft.Column(spacing=Space.MD, controls=controls)

    controls.append(ft.Row(controls=[title]))
    controls.extend(_comment(shell, model, row, preview=True) for row in state.comments)
    hint = "" if state.comments_loading else comments_hint(state.comment_error, len(state.comments))
    if hint:
        controls.append(ft.Text(hint, style=text_style(TYPE.body, color=palette.on_surface_variant)))
    if state.comments_loading:
        controls.append(ft.ProgressRing(width=Size.ICON_LG, height=Size.ICON_LG))
    elif state.comments or state.comment_total or state.comment_error:
        controls.append(ft.OutlinedButton(content=tr("View all comments", "查看全部评论", "すべてのコメントを表示"),
                                          on_click=lambda _e: shell.page.run_task(model.open_comments)))
    return ft.Column(spacing=Space.LG, controls=controls)
