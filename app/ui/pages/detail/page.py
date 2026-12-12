"""A post: ``/detail/video/<id>`` and ``/detail/image/<id>``.

Wide windows put the author's recent videos and related posts in a side column;
narrower ones list related posts under the comments. The cover turns into the player
in place; image posts show their gallery (a click opens the original).
"""
from __future__ import annotations

import asyncio

import flet as ft

from ....core import hanime1
from ....core.playback import video_player
from ....core.rules import page_rule_id
from ....core.search.models import SearchVideo
from ....i18n import tr
from ....presentation.media import detail_info
from ....presentation.media.comments import CommentPage, CommentView, comments_hint
from ....presentation.media.detail_metrics import CONTENT_MAX_WIDTH, sidebar_width, video_stage_width
from ....presentation.media.detail_text import link_segments
from ....presentation.media.cards import CardView
from ... import layout, routes
from ...components.author_status import AuthorStatus
from ...components.cover import Cover
from ...components.page_frame import PageFrame
from ...components.player import InlinePlayer
from ...components.video_actions import VideoMenu
from ...components.video_card import VideoCard, text_height
from ...components.video_grid import cover_size_for
from ...icons import AppIcon, StateIcon
from ...services.notify import notice
from ...services.images import SUBSCRIPTION
from ...stores.app_state import subscribe, use_shell
from ...stores.detail import DetailModel
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space

AVATAR = 40
COMMENT_AVATAR = 32


def open_related(shell, model: DetailModel, card: CardView) -> None:
    shell.details.remember(model.recent.get(card.key) or model.related.get(card.key))
    kind = "image" if card.kind == "image" else "video"
    shell.open(routes.route(routes.DETAIL, kind, card.cover_key))


def linked_text(text: str, style: ft.TextStyle, link_color: str, *, preview: bool = False) -> ft.Text:
    spans = [
        ft.TextSpan(piece, url=url, style=ft.TextStyle(color=link_color, decoration=ft.TextDecoration.UNDERLINE))
        if url else ft.TextSpan(piece)
        for piece, url in link_segments(text)
    ]
    return ft.Text(spans=spans, style=style, selectable=not preview, max_lines=3 if preview else None,
                   overflow=ft.TextOverflow.ELLIPSIS if preview else None)


# ── stage: cover → player, or the gallery ────────────────────────────────────


def _stage(shell, model: DetailModel, width: float, playing: bool, set_playing) -> ft.Control:
    video = model.state.video
    palette = palette_for(shell.page)
    if model.kind == "image":
        files = model.gallery()
        if not files:
            return ft.Container()
        tall = max(320.0, shell.state.layout.usable_height - 160)  # a portrait picture fits the window height

        def fit(item) -> float:
            return min(width, tall * item.aspect)
        return ft.Column(spacing=Space.SM, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Container(
                on_click=(lambda _e, url=item.original_url: shell.page.run_task(ft.UrlLauncher().launch_url, url))
                if item.original_url else None,
                tooltip=detail_info.gallery_hint(len(files)),
                border_radius=Radius.CARD,
                clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                content=Cover("gallery_thumb", item.file_id, item.thumb_url, fit(item), aspect=item.aspect, icon=AppIcon.IMAGE,
                              radius=Radius.CARD),
            )
            for item in files
        ])
    width = video_stage_width(width, shell.state.layout.usable_height)
    if playing and video is not None:
        return InlinePlayer(video.video_id, video.title, model.site, width, on_close=lambda: set_playing(False),
                            handoff=True, key=f"player:{video.video_id}")
    overlays: list[ft.Control] = [
        # No cover URL (opened from a library record whose post did not load): the cover cache finds it by id.
        Cover("video" if model.is_hanime or (video and video.thumbnail_url) else SUBSCRIPTION, model.item_id,
              video.thumbnail_url if video else "", width, radius=Radius.CARD),
    ]
    if model.can_play:
        overlays.append(ft.Container(
            expand=True, alignment=ft.Alignment.CENTER,
            content=ft.Container(
                width=Size.ICON_LG * 3, height=Size.ICON_LG * 3, border_radius=Radius.FULL,
                bgcolor=palette.cover_scrim, alignment=ft.Alignment.CENTER,
                content=ft.Icon(AppIcon.PLAY, color=palette.on_cover_scrim, size=Size.ICON_LG * 1.6),
            ),
        ))
        if model.quality():
            overlays.append(ft.Container(
                right=Space.SM, bottom=Space.SM, padding=ft.Padding.symmetric(horizontal=Space.XS, vertical=2),
                border_radius=Radius.BADGE, bgcolor=palette.cover_scrim,
                content=ft.Text(model.quality(), style=text_style(TYPE.badge, color=palette.on_cover_scrim)),
            ))
    return ft.Container(
        width=width, height=width * 9 / 16,
        border_radius=Radius.CARD, clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        on_click=(lambda _e: shell.page.run_task(_play, shell, model, set_playing)) if model.can_play else None,
        content=ft.Stack(expand=True, controls=overlays),
    )


async def _play(shell, model: DetailModel, set_playing) -> None:
    """In place, unless Settings send downloaded files to the system / a custom player."""

    video = model.state.video
    if video is None or not model.can_play:
        return
    mode = video_player.player_mode()
    if mode != video_player.MODE_BUILTIN:
        target = await asyncio.to_thread(video_player.downloaded_target, video.video_id, shell.home.manager)
        if target and video_player.opens_externally(target, mode):
            ok, message = await asyncio.to_thread(video_player.open_local_video, target, mode=mode)
            if not ok:
                notice(shell.page, "error", tr("Could not open the player", "无法打开播放器", "プレイヤーを開けません"), message)
            return
    set_playing(True)


# ── title, actions, author, description, tags ────────────────────────────────


def _actions(shell, model: DetailModel, set_playing) -> ft.Control:
    state = model.state
    video = state.video
    view = shell.state.layout
    compact = view.width_class == layout.WIDTH_COMPACT
    controls: list[ft.Control] = []
    if model.kind == "video":
        if not state.playing:
            controls.append(ft.FilledButton(
                key="play", content=tr("Play", "播放", "再生"), icon=AppIcon.PLAY, disabled=not model.can_play,
                on_click=lambda _e: shell.page.run_task(_play, shell, model, set_playing),
            ))

        async def queue() -> None:
            current = video or SearchVideo(video_id=model.item_id, title=model.item_id)
            await shell.downloads.stage_videos([current], rule_id=page_rule_id("detail"), label=current.title or model.item_id)

        if shell.caps.downloads:
            controls.append(ft.OutlinedButton(key="download", content=tr("Download", "下载", "ダウンロード"), icon=AppIcon.DOWNLOAD,
                                              disabled=video is not None and not video.downloadable,
                                              on_click=lambda _e: shell.page.run_task(queue)))
    if not model.is_hanime:
        likes = video.likes if video else 0
        like_icon = StateIcon.LIKE.active if state.liked else StateIcon.LIKE.rest
        props = dict(key="like", icon=like_icon, tooltip=detail_info.like_tooltip(state.liked),
                     disabled=state.loading or bool(state.error) or state.like_busy or video is None,
                     on_click=lambda _e: shell.page.run_task(model.toggle_like))
        if compact and (view.content_width < 355 or not state.playing and model.kind == "video"):
            controls.append(ft.IconButton(**props))
        else:
            controls.append(ft.OutlinedButton(content=detail_info.like_text(state.liked, likes), **props))

    async def copy_link() -> None:
        await ft.Clipboard().set(model.page_url)
        notice(shell.page, "success", detail_info.link_copied_title(), model.page_url, duration_ms=2000)

    extras = []
    if state.author and shell.search.hanime_available():
        source = "iwara" if model.is_hanime else hanime1.SOURCE
        label = "Iwara" if model.is_hanime else "Hanime1"
        extras.append((AppIcon.SEARCH, tr(f"Find creator on {label}", f"在 {label} 查找作者", f"{label} で作者を検索"),
                       lambda _e: _find(shell, source, state.author.name, "authors" if model.is_hanime else "videos")))
    extras += [
        (AppIcon.BROWSER, tr("Open in browser", "在浏览器中打开", "ブラウザーで開く"),
         lambda _e: shell.page.run_task(ft.UrlLauncher().launch_url, model.page_url)),
        (AppIcon.LINK, tr("Copy link", "复制链接", "リンクをコピー"), lambda _e: shell.page.run_task(copy_link)),
    ]
    links = []
    if compact:
        links.append(ft.PopupMenuButton(key="more", icon=AppIcon.MORE, tooltip=tr("More", "更多", "その他"), items=[
            ft.PopupMenuItem(key=str(icon), content=text, icon=icon, on_click=callback) for icon, text, callback in extras]))
    else:
        # The creator appears after the preview. Keep the browser and copy controls
        # attached to their actions when another button is inserted ahead of them.
        for icon, text, callback in extras:
            links.append(ft.OutlinedButton(key=str(icon), content=text, icon=icon, on_click=callback)
                         if icon == AppIcon.SEARCH else ft.IconButton(key=str(icon), icon=icon, tooltip=text, on_click=callback))
    if model.is_hanime and video is not None:
        from .hanime import HanimeActions

        name = state.author.name if state.author else video.author_name
        return HanimeActions(model.item_id, name, lambda _e: _find(shell, hanime1.SOURCE, name),
                             controls, links, key=f"hanime:{model.item_id}:{shell.hanime_account.state.epoch}")
    return ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=[*controls, *links])


def _find(shell, source: str, keyword: str, scope: str = "videos") -> None:
    shell.search.search_for(source, keyword, scope)
    shell.select(routes.SEARCH)


def _author(shell, model: DetailModel) -> ft.Control | None:
    """One line: the author (a tap opens their page), then subscribe and follow (``AuthorStatus``)."""
    author = model.state.author
    if model.is_hanime or author is None:
        return None
    palette = palette_for(shell.page)
    icon_only = shell.state.layout.width_class == layout.WIDTH_COMPACT
    open_author = lambda _e: shell.open(routes.route(routes.AUTHOR, author.username))  # noqa: E731
    who = ft.Container(
        expand=True, border_radius=Radius.CONTROL, on_click=open_author, tooltip=tr("Author page", "作者主页", "作者ページ"),
        padding=ft.Padding.symmetric(vertical=Space.XXS),
        content=ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            Cover("avatar", author.user_id or author.username, author.avatar_url, AVATAR, aspect=1, round=True,
                  icon=AppIcon.AUTHOR),
            ft.Column(spacing=0, expand=True, controls=[
                ft.Text(author.name, style=text_style(TYPE.label), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                ft.Text(f"@{author.username}", style=text_style(TYPE.meta, color=palette.on_surface_variant),
                        max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ]),
            ft.Icon(AppIcon.CHEVRON_RIGHT, size=Size.ICON, color=palette.on_surface_variant),
        ]),
    )
    return ft.Container(
        padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.SM),
        border_radius=Radius.CARD,
        bgcolor=palette.card,
        content=ft.Row(spacing=Space.SM, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            who,
            AuthorStatus(author.username, author.name, author.user_id, author.avatar_url, icon_only=icon_only,
                         key=f"status:{author.username}:{icon_only}"),
        ]),
    )


def _tags(shell, model: DetailModel) -> ft.Control | None:
    chips = model.tags()
    if not chips:
        return None

    def search(tag_id: str) -> None:
        if model.is_hanime:
            from ....core.hanime1.catalog import Refinements

            shell.search.browse_hanime(filters=Refinements(tags=(tag_id,)))
            shell.open(routes.route(routes.SEARCH))
            return
        request = detail_info.tag_search_request(model.kind, tag_id)
        _find(shell, "iwara", request["keyword"], request["scope"])

    return ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=[
        ft.Chip(label=label, tooltip=tag_id, on_click=lambda _e, tag_id=tag_id: search(tag_id)) for tag_id, label in chips
    ])


# ── comments ─────────────────────────────────────────────────────────────────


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


def _comments(shell, model: DetailModel) -> ft.Control:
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


# ── related ──────────────────────────────────────────────────────────────────


def _related(shell, model: DetailModel, width: float) -> ft.Control | None:
    cards = model.state.related
    if not cards:
        return None
    view = shell.state.layout
    menu = VideoMenu(shell, scope="detail", item_for=lambda c: model.related.get(c.key))

    def card(item: CardView, card_width: float) -> ft.Control:
        return VideoCard(item, card_width, shell.page, touch=view.is_touch,
                         on_open=lambda c: open_related(shell, model, c), menu=menu, key=item.key)

    title = ft.Text(tr("Related", "相关作品", "関連作品"), style=text_style(TYPE.section_title_compact))
    metrics = layout.grid_metrics(width, view.width_class, text_height=text_height(), cover_size=cover_size_for(shell))
    rows = [
        ft.Row(spacing=metrics.gap, vertical_alignment=ft.CrossAxisAlignment.START,
               controls=[card(item, metrics.tile_width) for item in cards[start:start + metrics.columns]])
        for start in range(0, len(cards), metrics.columns)
    ]
    return ft.Column(spacing=metrics.gap, controls=[title, *rows])


def _playlist(shell, model: DetailModel, width: float) -> list[ft.Control]:
    if not model.is_hanime or not model.state.recent:
        return []
    title = tr("Also in this playlist", "同一播放列表", "同じプレイリスト")
    controls = [ft.Text(title, style=text_style(TYPE.label), expand=True)]
    if shell.caps.downloads:
        async def queue() -> None:
            await shell.downloads.stage_videos(list(model.recent.values()), rule_id=page_rule_id("detail"), label=title)

        controls.append(ft.IconButton(icon=AppIcon.DOWNLOAD,
                                      tooltip=tr("Queue the other videos", "加入列表中的其他视频", "他の動画をキューに追加"),
                                      on_click=lambda _e: shell.page.run_task(queue)))
    return [ft.Row(controls=controls), *[RelatedRow(c, model, min(128, width * 0.36), key=f"recent:{c.key}")
                                       for c in model.state.recent]]


def _sidebar(shell, model: DetailModel, width: float) -> ft.Control:
    state = model.state
    cover_width = min(128, width * 0.36)
    controls: list[ft.Control] = []
    if model.is_hanime:
        controls.extend(_playlist(shell, model, width))
    elif state.author is not None and model.kind == "video":
        username = state.author.username
        controls.append(ft.Row(spacing=Space.XS, controls=[
            ft.Text(tr("From this author", "作者最近视频", "作者の新着動画"), style=text_style(TYPE.label), expand=True),
            ft.IconButton(icon=AppIcon.CHEVRON_RIGHT, tooltip=tr("Author page", "作者主页", "作者ページ"),
                          on_click=lambda _e: shell.open(routes.route(routes.AUTHOR, username))),
        ]))
        controls.extend(RelatedRow(card, model, cover_width, key=f"recent:{card.key}") for card in state.recent)

    related = [card for card in state.related if card.key not in model.recent]
    if related:
        controls.append(ft.Text(tr("Related", "类似视频", "関連動画") if model.kind == "video" else
                                tr("Related", "相关作品", "関連作品"), style=text_style(TYPE.label)))
        controls.extend(RelatedRow(card, model, cover_width, key=card.key) for card in related)
    if not controls and state.loading:
        controls.append(ft.Container(alignment=ft.Alignment.TOP_CENTER, padding=Space.XL, content=ft.ProgressRing()))
    return ft.ListView(width=width, spacing=Space.SM, padding=ft.Padding.only(bottom=Space.XL), controls=controls)


@ft.component
def RelatedRow(card: CardView, model: DetailModel, cover_width: float):
    """The side column's compact entry: a small cover beside the title."""

    shell = use_shell()
    palette = palette_for(shell.page)
    hovered, set_hovered = ft.use_state(False)
    recent = model.recent.get(card.key)
    post = model.related.get(card.key)
    subtitle = recent.published_at[:10] if recent else (post.author_name if post else "") or card.subtitle
    cover = ft.Stack(width=cover_width, height=cover_width * 9 / 16, controls=[
        Cover(card.cover_kind, card.cover_key, card.cover_url, cover_width, card.cover_local, radius=Radius.CHIP),
    ])
    if card.duration:
        cover.controls.append(ft.Container(
            right=Space.XS, bottom=Space.XS, padding=ft.Padding.symmetric(horizontal=Space.XS, vertical=1),
            border_radius=Radius.BADGE, bgcolor=palette.cover_scrim,
            content=ft.Text(card.duration, style=text_style(TYPE.badge, color=palette.on_cover_scrim)),
        ))
    return ft.Container(
        padding=Space.XS,
        border_radius=Radius.CONTROL,
        bgcolor=palette.card if hovered else None,
        on_hover=lambda e: set_hovered(bool(e.data)),
        on_click=lambda _e: open_related(shell, model, card),
        tooltip=card.tooltip or None,
        content=ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.START, controls=[
            cover,
            ft.Column(spacing=2, expand=True, controls=[
                ft.Text(card.title, style=text_style(TYPE.card_title), max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
                *([ft.Text(subtitle, style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=1,
                           overflow=ft.TextOverflow.ELLIPSIS)] if subtitle else []),
            ]),
        ]),
    )


# ── page ─────────────────────────────────────────────────────────────────────


@ft.component
def DetailBody(model: DetailModel):
    shell = use_shell()
    state = model.state
    subscribe(state)
    playing = state.playing

    def set_playing(value: bool) -> None:
        state.playing = bool(value)
    palette = palette_for(shell.page)
    view = shell.state.layout
    compact = view.is_mobile or view.width_class == layout.WIDTH_COMPACT
    available = view.body_width(CONTENT_MAX_WIDTH)
    side_gap = Space.LG
    candidate = sidebar_width(available, side_gap)
    recent_enabled = bool(candidate and model.kind == "video" and state.author and not model.is_hanime)
    # Reserve the side column before the author and related posts arrive: opening it
    # later shrank the stage, so the cover first filled a tablet screen and then jumped.
    side = candidate if model.kind == "video" or state.loading or state.related else 0
    main_width = available - side - side_gap if side else available

    async def start() -> None:
        mini = shell.state.mini
        if model.kind == "video" and mini.get("video_id") == model.item_id:
            # Its own page again: the corner player hands the video back, playing on.
            shell.stop_mini(forget=False)
            state.playing = True
        await model.check_local()
        await model.start(shell.details.previews.get(model.item_id))

    def leave() -> None:
        # Phone layout changes replace the widget, even when still on this video.
        if shell.state.path != routes.route(routes.DETAIL, model.kind, model.item_id):
            state.playing = False

    ft.use_effect(start, [model.kind, model.item_id], cleanup=leave)

    async def load_recent() -> None:
        if recent_enabled:
            await model.load_recent(shell.state.rating)

    ft.use_effect(load_recent, [recent_enabled, state.author, model.site, shell.state.rating])

    if state.error and state.video is None:
        return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.Column(
            tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=Space.MD, controls=[
                ft.Icon(AppIcon.ERROR, color=palette.danger.fg, size=Size.ICON_LG),
                ft.Text(state.error, style=text_style(TYPE.body), text_align=ft.TextAlign.CENTER, max_lines=4,
                        overflow=ft.TextOverflow.ELLIPSIS, selectable=True),
                ft.OutlinedButton(content=tr("Try again", "重试", "再試行"), icon=AppIcon.REFRESH,
                                  on_click=lambda _e: shell.page.run_task(start)),
            ]))
    video = state.video
    main: list[ft.Control] = [ft.Container(alignment=ft.Alignment.TOP_CENTER,
                                           content=_stage(shell, model, main_width, playing, set_playing))]
    if video is not None:
        main.append(ft.Column(spacing=Space.XS, controls=[
            ft.Text(video.title, style=text_style(TYPE.section_title_compact if compact else TYPE.section_title),
                    selectable=True),
            ft.Text(model.meta_text(), style=text_style(TYPE.meta, color=palette.on_surface_variant)),
        ]))
    if state.loading and video is None:
        main.append(ft.ProgressRing())
    if state.error:
        main.append(ft.Text(state.error, style=text_style(TYPE.body, color=palette.danger.fg), max_lines=4,
                            overflow=ft.TextOverflow.ELLIPSIS))
    if model.embedded():
        main.append(ft.Text(detail_info.embedded_text(), style=text_style(TYPE.body, color=palette.warning.fg)))
    main.append(_actions(shell, model, set_playing))
    for block in (_author(shell, model), _tags(shell, model)):
        if block is not None:
            main.append(block)
    if model.description():
        main.append(linked_text(model.description(), text_style(TYPE.body), palette.primary))
    if not model.is_hanime:
        main.extend([ft.Divider(), _comments(shell, model)])
    if not side:
        main.extend(_playlist(shell, model, main_width))
        related = _related(shell, model, main_width)
        if related is not None:
            main += [ft.Divider(), related]
    main_list = ft.ListView(expand=True, padding=ft.Padding.only(bottom=Space.XL), key="post", controls=[
        ft.Column(spacing=Space.MD if compact else Space.LG, controls=main),
    ])
    return ft.Row(expand=True, spacing=side_gap, vertical_alignment=ft.CrossAxisAlignment.STRETCH,
                  controls=[main_list, *([_sidebar(shell, model, side)] if side else [])])


@ft.component
def DetailPage(destination: str, path: str):
    shell = use_shell()
    route = routes.parse(path)
    kind = route.parts[0] if route.parts else "video"
    item_id = route.parts[1] if len(route.parts) > 1 else ""
    if hanime1.native_id(item_id) and not shell.search.hanime_available():
        message = tr("Hanime1 is unavailable in SFW mode.", "SFW 分级下不可浏览 Hanime1。",
                     "SFW では Hanime1 を閲覧できません。") if shell.state.rating == "general" else hanime1.disabled_message()
        return PageFrame(title="Hanime1", body=ft.Container(
            expand=True, alignment=ft.Alignment.CENTER, content=ft.Text(message, text_align=ft.TextAlign.CENTER)))
    model = shell.details.model(kind, item_id)
    title = tr("Image", "图片", "画像") if model.kind == "image" else tr("Video", "视频", "動画")
    epoch = 0 if model.is_hanime else shell.state.iwara_login_epoch
    return PageFrame(title=title, body=DetailBody(model, key=f"{model.kind}:{model.item_id}:{epoch}"),
                     max_width=CONTENT_MAX_WIDTH, compact_header=shell.state.layout.is_mobile)
