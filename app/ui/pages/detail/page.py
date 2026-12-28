"""A post: ``/detail/video/<id>`` and ``/detail/image/<id>``.

Wide windows put the author's recent videos and related posts in a side column;
narrower ones list related posts under the comments. The cover turns into the player
in place; image posts show their gallery (a click opens the original).
"""
from __future__ import annotations

import asyncio

import flet as ft

from ....core import hanime1, mediaserver, works
from ....core.playback import video_player
from ....core.search.models import SearchVideo
from ....core.search.normalize import small_cover_url
from ....i18n import tr
from ....presentation.media import detail_info
from ....presentation.media.detail_metrics import CONTENT_MAX_WIDTH, sidebar_width, video_stage_width
from ... import layout, routes
from ...components import bookmarks
from ...components.author_status import AuthorStatus
from ...components.cover import Cover
from ...components.page_frame import PageFrame
from ...components.player import InlinePlayer
from ...icons import AppIcon, StateIcon
from ...services.images import SUBSCRIPTION
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...stores.provenance import note_place
from ...stores.detail import DetailModel
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from .comments import comment_section, linked_text
from .hanime_versions import HanimeChoices
from .related import playlist_section, related_grid, related_sidebar

AVATAR = 40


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
        # (the other subtitles are another file: a new player, which goes on from the same second)
        language = hanime1.subtitle_language() if model.has_both_subtitles() else ""
        return InlinePlayer(video.video_id, video.title, model.site, width, on_close=lambda: set_playing(False),
                            handoff=True, author=video.author_name or video.author_username,
                            cover=video.thumbnail_url, on_position=lambda ms: setattr(model, "position", ms),
                            key=f"player:{video.video_id}:{language}")
    overlays: list[ft.Control] = [
        # No cover URL (opened from a library record whose post did not load): the cover cache finds it by id.
        Cover("video" if model.is_hanime or (video and video.thumbnail_url) else SUBSCRIPTION, model.item_id,
              video.thumbnail_url if video else "", width, radius=Radius.CARD, progress_id=model.item_id, show_time=True,
              fallback_url=small_cover_url(video.thumbnail_url) if video else ""),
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


def _only_local(state) -> bool:
    """The site does not give the video (any more), but its downloaded copy is here."""
    given = state.loading or (state.video is not None and state.video.downloadable)
    return bool(state.local) and (bool(state.error) or not given)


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


def _actions(shell, model: DetailModel, set_playing, download=None, save=None, *, width: float) -> ft.Control:
    state = model.state
    video = state.video
    view = shell.state.layout
    compact = view.width_class == layout.WIDTH_COMPACT
    # A wide tablet can still leave a narrow video column next to recommendations.
    label_space = 650 if shell.state.language == "zh" else 780
    more_menu = compact or width < label_space + (100 if shell.state.logged_in and not model.is_hanime else 0)
    controls: list[ft.Control] = []
    if model.kind == "video":
        if not state.playing:
            controls.append(ft.FilledButton(
                key="play", content=tr("Play", "播放", "再生"), icon=AppIcon.PLAY, disabled=not model.can_play,
                on_click=lambda _e: shell.page.run_task(_play, shell, model, set_playing),
            ))

        async def queue() -> None:
            current = video or SearchVideo(video_id=model.item_id, title=model.item_id)
            await shell.downloads.stage_videos([current], rule_id=shell.downloads.page_rule("detail"),
                                               label=current.title or model.item_id)

        if shell.caps.downloads:
            label, hint = download or (tr("Download", "下载", "ダウンロード"), "")
            props = dict(key="download", icon=AppIcon.DOWNLOAD, disabled=video is not None and not video.downloadable,
                         on_click=lambda _e: shell.page.run_task(queue))
            # Reserve space for Save, Like and More on small phones. Keep Play labelled.
            icons = compact and not state.playing and view.body_width() < (
                360 if not model.is_hanime and shell.state.logged_in else 310)
            controls.append(ft.IconButton(tooltip=hint or label, **props) if icons else
                            ft.OutlinedButton(content=label, tooltip=hint or None, **props))
    if save:
        controls.append(save)
    if not model.is_hanime and shell.state.logged_in:
        likes = video.likes if video else 0
        like_icon = StateIcon.LIKE.active if state.liked else StateIcon.LIKE.rest
        props = dict(key="like", icon=like_icon, tooltip=detail_info.like_tooltip(state.liked),
                     disabled=state.loading or bool(state.error) or state.like_busy or video is None,
                     on_click=lambda _e: shell.page.run_task(model.toggle_like))
        if more_menu and (width < 340 or not state.playing and model.kind == "video"):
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
    if more_menu:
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
        return HanimeActions(video, name, lambda _e: _find(shell, hanime1.SOURCE, name),
                             controls, links, key=f"hanime:{model.item_id}:{shell.hanime_account.state.epoch}")
    return ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=[*controls, *links])


def _find(shell, source: str, keyword: str, scope: str = "videos") -> None:
    shell.open_search(lambda: shell.search.search_for(source, keyword, scope))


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

            shell.open_search(lambda: shell.search.browse_hanime(filters=Refinements(tags=(tag_id,))))
            return
        request = detail_info.tag_search_request(model.kind, tag_id)
        _find(shell, "iwara", request["keyword"], request["scope"])

    return ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=[
        ft.Chip(label=label, tooltip=tag_id, on_click=lambda _e, tag_id=tag_id: search(tag_id)) for tag_id, label in chips
    ])


# ── page ─────────────────────────────────────────────────────────────────────


@ft.component
def DetailBody(model: DetailModel):
    shell = use_shell()
    state = model.state
    subscribe(state)
    if state.video is not None:
        note_place(shell, state.video.title)
    local = shell.bookmarks.current
    subscribe(local.state)

    def prepare():
        if model.kind == "video":
            shell.page.run_task(local.prepare)

    ft.use_effect(prepare, [local, model.kind])
    playing = state.playing

    def set_playing(value: bool) -> None:
        model.position = 0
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
    short_action = main_width < (420 if shell.state.language == "zh" else 580)
    download, set_download = ft.use_state(None)

    async def describe_rule():
        if model.kind == "video" and shell.caps.downloads:
            set_download(await asyncio.to_thread(shell.downloads.page_action, "detail", compact=short_action))

    ft.use_effect(describe_rule, [model.kind, shell.state.nas, shell.state.download_rules_revision, shell.state.language, short_action])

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
    if _only_local(state):
        main.append(ft.Text(detail_info.only_local_text(), style=text_style(TYPE.body, color=palette.success.fg)))
    if model.versions() or model.has_both_subtitles():
        main.append(HanimeChoices(model, key=f"choices:{model.item_id}"))
    save = None
    if (model.kind == "video" and state.video and not model.is_hanime and not shell.state.hanime
            and model.site == shell.state.site):
        save, _ = bookmarks.detail_buttons(shell, state.video, "", icon_only=main_width < 480)
    main.append(_actions(shell, model, set_playing, download, save, width=main_width))
    for block in (_author(shell, model), _tags(shell, model)):
        if block is not None:
            main.append(block)
    if model.description():
        main.append(linked_text(model.description(), text_style(TYPE.body), palette.primary))
    main.extend([ft.Divider(), comment_section(shell, model)])
    if not side:
        main.extend(playlist_section(shell, model, main_width))
        related = related_grid(shell, model, main_width)
        if related is not None:
            main += [ft.Divider(), related]
    main_list = ft.ListView(expand=True, padding=ft.Padding.only(bottom=Space.XL), key="post", controls=[
        ft.Column(spacing=Space.MD if compact else Space.LG, controls=main),
    ])
    return ft.Row(expand=True, spacing=side_gap, vertical_alignment=ft.CrossAxisAlignment.STRETCH,
                  controls=[main_list, *([related_sidebar(shell, model, side)] if side else [])])


@ft.component
def DetailPage(destination: str, path: str):
    shell = use_shell()
    route = routes.parse(path)
    kind = route.parts[0] if route.parts else "video"
    item_id = route.parts[1] if len(route.parts) > 1 else ""
    if mediaserver.kind_of(item_id):
        from .media_server import MediaPage

        extra = route.parts[2] if len(route.parts) > 2 else ""
        sort = extra[5:] if extra.startswith("sort-") else ""
        return MediaPage(item_id, play=extra == "play", sort=sort, key=f"media:{item_id}:{sort}")
    if works.site_of(item_id) is not None:
        if route.parts[2:3] == ("watch",):
            from .asmr_watch import WatchPage

            return WatchPage(item_id, key=f"watch:{item_id}")
        from .asmr import WorkPage

        return WorkPage(item_id, key=f"work:{works.work_of(item_id)}")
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
