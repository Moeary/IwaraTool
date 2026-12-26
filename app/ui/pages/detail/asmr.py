"""An audio work: ``/detail/video/asmr-<id>`` on ASMR.one, ``/detail/video/dlsite-<code>`` on DLsite Play.

The cover and the record (circle, voice actors, tags open searches on the work's own site; with an
ASMR.one account signed in, its mark, stars and playlists for the work), then the
work's folders and files (a click plays a track or previews a picture or a script;
"Download" shows a check box on each to pick what it takes), then similar works.
DLsite Play is for listening online: no downloads, and other bought works close to this one.
"""
from __future__ import annotations

import functools

import flet as ft

from ....core import asmr, dlsite, works
from ....core.asmr import search as asmr_search
from ....core.asmr.models import IMAGE, TEXT, Node, files
from ....core.play_history import Entry
from ....i18n import tr
from ....presentation import asmr as text
from ....presentation import play_history as words
from ....presentation.media import detail_info
from ....presentation.media.cards import CardView
from ....presentation.media.detail_metrics import CONTENT_MAX_WIDTH
from ... import layout, routes
from ...components import bookmarks
from ...components.audio_layout import COVER_ASPECT
from ...components.back_step import use_back_step
from ...components.cover import Cover
from ...components.page_frame import PageFrame
from ...components.time_marks import MarkList, marks_title, use_marks
from ...components.video_card import VideoCard, text_height
from ...components.video_grid import cover_size_for
from ...icons import AppIcon, StateIcon
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...stores.provenance import note_place
from ...stores.works import WorkModel, folder_path
from .asmr_marks import AccountMarks
from .asmr_preview import look_at
from .asmr_watch import has_picture, watch, watch_button
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space

INDENT = 20


def _find(shell, site: str, keyword: str, scope: str = "videos") -> None:
    shell.open_search(lambda: shell.search.browse_works(site, keyword=keyword, scope=scope), options_open=True)


def _person(shell, site: str, kind: str, name: str) -> ft.Control:
    """A circle or voice actor: a tap lists their works, the trailing icon follows them on this device."""
    local = shell.bookmarks.current
    # Follows belong to the site's own list: a work opened while browsing another site (from the
    # library or the audio bar) offers no bell, rather than writing into that site's list.
    index = local.state.index if local.active and local.records.site.key == site else None
    value = asmr_search.follow_name(kind, name)
    following = index is not None and value in index.creators
    follow = {}
    if index is not None:
        follow = dict(
            delete_icon=ft.Icon(StateIcon.SUBSCRIBE.pick(following), size=Size.ICON_SM),
            delete_icon_tooltip=(tr("Unfollow", "取消关注", "フォロー解除") if following else
                                 tr("Follow on this device", "在本机关注", "この端末でフォロー")),
            on_delete=lambda _e: shell.page.run_task(bookmarks.change, local, value, not following),
        )
    return ft.Chip(label=name, leading=ft.Icon(AppIcon.AUTHORS if kind == "circle" else AppIcon.AUTHOR, size=Size.ICON_SM),
                   tooltip=text.circle_tooltip() if kind == "circle" else text.va_tooltip(),
                   on_click=lambda _e: _find(shell, site, asmr_search.condition(kind, name)), **follow)


def _people(shell, model: WorkModel) -> list[ft.Control]:
    work = model.state.work
    if work is None:
        return []
    chips: list[ft.Control] = []
    site = model.site.key
    if work.circle:
        chips.append(_person(shell, site, "circle", work.circle.name))
    chips += [_person(shell, site, "va", va.name) for va in work.vas]
    if series := getattr(work, "series", ""):
        chips.append(ft.Chip(label=series, leading=ft.Icon(AppIcon.PLAYLIST, size=Size.ICON_SM),
                             tooltip=text.series_tooltip(),
                             on_click=lambda _e: _find(shell, site, asmr_search.condition("series", series))))
    return chips


def _tags(shell, model: WorkModel) -> ft.Control | None:
    work = model.state.work
    if work is None or not work.tags:
        return None
    return ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=[
        ft.Chip(label=tag.name, on_click=lambda _e, name=tag.name: _find(shell, model.site.key, name, "tags"))
        for tag in work.tags
    ])


def bought_on_play(shell, work):
    """The same product among the DLsite Play purchases already read (nothing is asked for here)."""
    from ....core.dlsite import purchases

    found = purchases.loaded() if dlsite.enabled() and shell.dlsite_account.signed_in else None
    code = work.code or asmr.rj_code(work.work_id)
    return next((item for item in found.works if item.code == code), None) if found is not None else None


def _actions(shell, model: WorkModel, last: Entry | None = None) -> ft.Control:
    """``last``: the work in the play history, part-way: "Continue" at its track, "Play" starts over."""
    work = model.state.work

    async def copy_link() -> None:
        await ft.Clipboard().set(model.page_url)
        notice(shell.page, "success", detail_info.link_copied_title(), model.page_url, duration_ms=2000)

    controls: list[ft.Control] = []
    audio = shell.audio
    here = audio.now.work_key == model.key
    if work is not None:
        if here:
            controls.append(ft.FilledButton(content=tr("Now playing", "正在播放", "再生中"), icon=AppIcon.AUDIO,
                                            on_click=lambda _e: audio.set_expanded(True)))
        else:
            playable = any(node.is_audio for node in model.files())
            resume = last is not None and last.resumable and bool(last.part_key)
            if resume:
                controls.append(ft.FilledButton(
                    key="continue", content=words.continue_label(last), icon=AppIcon.PLAY, disabled=not playable,
                    tooltip=last.part_title or None,
                    on_click=lambda _e: shell.page.run_task(
                        functools.partial(audio.play, work, model.state.nodes, None, at=last.part_key))))
            play = ft.FilledButton if not resume else ft.OutlinedButton
            controls.append(play(
                key="play", content=tr("Play", "播放", "再生") if not resume else tr("From the start", "从头播放", "最初から"),
                icon=AppIcon.PLAY if not resume else AppIcon.RETRY, disabled=not playable,
                on_click=lambda _e: shell.page.run_task(audio.play, work, model.state.nodes, None)))
    if work is not None:
        save, _ = bookmarks.detail_buttons(shell, work.search_video(), "", icon_only=False)
        if save is not None:
            controls.append(save)
    bought = bought_on_play(shell, work) if work is not None and model.site.key == asmr.SOURCE else None
    if bought is not None:
        controls.append(ft.OutlinedButton(
            key="bought", content=tr("Bought: DLsite Play", "已购：DLsite Play", "購入済み：DLsite Play"), icon=AppIcon.AUDIO,
            tooltip=tr("You bought this work. Listen to it on DLsite Play.", "你买过这部作品，可以在 DLsite Play 中收听。",
                       "購入済みの作品です。DLsite Play で聴けます。"),
            on_click=lambda _e: shell.open(routes.route(routes.DETAIL, "video", bought.key))))
    browser = tr("Open in browser", "在浏览器中打开", "ブラウザーで開く")
    # A phone's row has no room for the words, but on DLsite Play it is the way to what the app does not show.
    narrow = shell.state.layout.width_class == layout.WIDTH_COMPACT and model.site.downloads
    to_site = lambda _e: shell.page.run_task(ft.UrlLauncher().launch_url, model.page_url)  # noqa: E731
    controls += [
        ft.IconButton(icon=AppIcon.BROWSER, tooltip=browser, on_click=to_site) if narrow else
        ft.OutlinedButton(content=browser, icon=AppIcon.BROWSER, on_click=to_site),
        ft.IconButton(icon=AppIcon.LINK, tooltip=tr("Copy link", "复制链接", "リンクをコピー"),
                      on_click=lambda _e: shell.page.run_task(copy_link)),
    ]
    if work is not None:
        url = model.site.store_url(work)
        controls.append(ft.IconButton(icon=AppIcon.OPEN_IN_NEW, tooltip=tr("Open on DLsite", "在 DLsite 打开",
                                                                           "DLsite で開く"),
                                      on_click=lambda _e: shell.page.run_task(ft.UrlLauncher().launch_url, url)))
    return ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=controls)


def _header(shell, model: WorkModel, width: float, last: Entry | None = None) -> ft.Control:
    state = model.state
    work = state.work
    palette = palette_for(shell.page)
    side = width >= 640
    cover_width = min(400.0, width * 0.42) if side else width
    preview = shell.details.previews.get(model.key)
    url = (work.cover or work.thumbnail) if work else (preview.thumbnail_url if preview else "")
    cover = Cover("video", model.key, url, cover_width,
                  aspect=COVER_ASPECT, radius=Radius.CARD, icon=AppIcon.AUDIO)
    info: list[ft.Control] = []
    if work is not None:
        info += [
            ft.Text(work.title, style=text_style(TYPE.section_title), selectable=True),
            *[ft.Text(line, style=text_style(TYPE.meta, color=palette.on_surface_variant), selectable=True)
              for line in (text.meta_text(work), text.credits_text(work)) if line],
        ]
        badges = [text.age_label(work.age)]
        if work.has_subtitle:
            badges.append(tr("Subtitles", "有字幕", "字幕あり"))
        info.append(ft.Row(spacing=Space.XS, controls=[
            ft.Container(padding=ft.Padding.symmetric(horizontal=Space.SM, vertical=2), border_radius=Radius.BADGE,
                         bgcolor=palette.primary_container,
                         content=ft.Text(badge, style=text_style(TYPE.badge, color=palette.on_primary_container)))
            for badge in badges
        ]))
        people = _people(shell, model)
        if people:
            info.append(ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=people))
    elif state.loading:
        info.append(ft.ProgressRing())
    if state.error:
        info.append(ft.Text(detail_info.load_failed_text(state.error), style=text_style(TYPE.body, color=palette.danger.fg),
                            max_lines=4, overflow=ft.TextOverflow.ELLIPSIS, selectable=True))
    info.append(_actions(shell, model, last))
    if work is not None and model.site.key == asmr.SOURCE and shell.asmr_account.signed_in:
        info.append(AccountMarks(model.work_id, work.code or asmr.rj_code(work.work_id), key=f"marks:{model.work_id}"))
    column = ft.Column(spacing=Space.SM, expand=side, controls=info)
    if side:
        return ft.Row(spacing=Space.LG, vertical_alignment=ft.CrossAxisAlignment.START, controls=[cover, column])
    return ft.Column(spacing=Space.MD, controls=[cover, column])


def _file_icon(node: Node):
    if node.is_audio:
        return AppIcon.AUDIO
    if node.is_subtitle:
        return AppIcon.SUBTITLES
    if has_picture(node):
        return AppIcon.VIDEO
    if node.kind == IMAGE:
        return AppIcon.IMAGE
    if node.kind == TEXT:
        return AppIcon.TEXT
    return AppIcon.FILE


def _rows(shell, model: WorkModel, nodes: tuple[Node, ...], depth: int, out: list[ft.Control], left_at: str = "") -> None:
    """``left_at``: the key of the track the work was left in."""
    state = model.state
    palette = palette_for(shell.page)
    for node in nodes:
        indent = ft.Container(width=depth * INDENT)
        if node.is_folder:
            path = folder_path(node)
            opened = path in state.expanded
            inside = {item.file_id for item in files(node.children)}
            chosen = len(inside & state.selected)
            value = True if inside and chosen == len(inside) else (None if chosen else False)
            out.append(ft.Container(
                border_radius=Radius.CONTROL, on_click=lambda _e, path=path: model.toggle_folder(path),
                padding=ft.Padding.only(right=Space.SM),
                content=ft.Row(spacing=Space.XS, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                    indent,
                    *([ft.Checkbox(value=value, tristate=True, on_change=lambda _e, node=node, value=value:
                                   model.set_folder_selected(node, value is not True))] if state.choosing else []),
                    ft.Icon(StateIcon.EXPAND.active if opened else AppIcon.CHEVRON_RIGHT, size=Size.ICON),
                    ft.Icon(AppIcon.FOLDER_OPEN if opened else AppIcon.FOLDER, size=Size.ICON, color=palette.primary),
                    ft.Text(node.title, style=text_style(TYPE.label), expand=True, max_lines=2,
                            overflow=ft.TextOverflow.ELLIPSIS),
                    ft.Text(text.folder_meta(node), style=text_style(TYPE.meta, color=palette.on_surface_variant)),
                ]),
            ))
            if opened:
                _rows(shell, model, node.children, depth + 1, out, left_at)
            continue
        key = node.key(model.work_id)
        done = key in state.downloaded
        pictured = has_picture(node) and bool(node.stream_url or node.download_url or done)
        audio = shell.audio
        playing = audio.now.track_key == key
        last = bool(left_at) and key == left_at and audio.now.work_key != model.key
        heard = text.heard_text(shell.progress.get(key), last) if node.is_audio and not playing else ""
        title = ft.Text(node.title, style=text_style(TYPE.body, color=palette.primary if playing else None),
                        max_lines=2, overflow=ft.TextOverflow.ELLIPSIS, tooltip=node.relative_path)
        if node.is_audio and state.work is not None:
            lead: ft.Control = ft.IconButton(
                icon=AppIcon.NOW_PLAYING if playing else AppIcon.PLAY, icon_size=Size.ICON, selected=playing,
                icon_color=palette.primary, tooltip=tr("Play from here", "从这里播放", "ここから再生"),
                style=ft.ButtonStyle(padding=0), width=Size.ICON + Space.SM, height=Size.ICON + Space.SM,
                on_click=lambda _e, node=node: shell.page.run_task(audio.play, state.work, state.nodes, node))
        else:
            lead = ft.Container(width=Size.ICON + Space.SM)
        if state.choosing:
            click = lambda _e, file_id=node.file_id: model.toggle_file(file_id)  # noqa: E731
        elif node.is_audio and state.work is not None:
            click = lambda _e, node=node: shell.page.run_task(audio.play, state.work, state.nodes, node)  # noqa: E731
        elif pictured:
            click = lambda _e, key=key: watch(shell, key)  # noqa: E731
        else:
            click = lambda _e, node=node: look_at(shell, state.work, model.work_id, node, state.nodes)  # noqa: E731
        out.append(ft.Container(
            border_radius=Radius.CONTROL, on_click=click,
            padding=ft.Padding.only(right=Space.SM),
            content=ft.Row(spacing=Space.XS, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                indent,
                *([ft.Checkbox(value=node.file_id in state.selected,
                               on_change=lambda _e, file_id=node.file_id: model.toggle_file(file_id))]
                  if state.choosing else []),
                lead,
                ft.Icon(_file_icon(node), size=Size.ICON, color=palette.on_surface_variant),
                ft.Column(expand=True, spacing=0, tight=True, controls=[title, *([ft.Text(
                    heard, style=text_style(TYPE.meta, color=palette.primary if last else palette.on_surface_variant))]
                    if heard else [])]),
                *([watch_button(shell, key)] if pictured and not state.choosing else []),
                *([ft.Icon(AppIcon.WATCHED, size=Size.ICON_SM, color=palette.success.fg,
                           tooltip=tr("Downloaded", "已下载", "ダウンロード済み"))] if done else []),
                ft.Text(text.node_meta(node), style=text_style(TYPE.meta, color=palette.on_surface_variant)),
            ]),
        ))


def _tracks(shell, model: WorkModel, last: Entry | None = None) -> ft.Control:
    state = model.state
    palette = palette_for(shell.page)
    chosen = model.chosen()
    async def download() -> None:
        result = await shell.downloads.stage_work(state.work, model.chosen(), rule_id=shell.downloads.page_rule("detail"))
        if (result or {}).get("staged"):
            model.set_choosing(False)  # done picking; a refused or failed download keeps the choice

    if not model.site.downloads:
        tools: list[ft.Control] = [ft.Text(
            tr("Online only", "仅在线收听", "オンライン再生のみ"), tooltip=dlsite.online_only(),
            style=text_style(TYPE.meta, color=palette.on_surface_variant))]
    elif not shell.caps.downloads:
        tools = []
    elif not state.choosing:
        tools = [ft.FilledTonalButton(
            key="choose", content=tr("Download…", "下载…", "ダウンロード…"), icon=AppIcon.DOWNLOAD,
            disabled=not state.nodes or state.work is None,
            tooltip=tr("Pick the files to download", "勾选要下载的文件", "ダウンロードするファイルを選ぶ"),
            on_click=lambda _e: model.set_choosing(True))]
    else:
        tools = [
            ft.TextButton(content=tr("Cancel", "取消", "キャンセル"), on_click=lambda _e: model.set_choosing(False)),
            ft.FilledTonalButton(
                key="download",
                content=tr(f"Download ({len(chosen)})", f"下载所选（{len(chosen)}）", f"ダウンロード（{len(chosen)}）"),
                icon=AppIcon.DOWNLOAD, disabled=not chosen or state.work is None,
                on_click=lambda _e: shell.page.run_task(download)),
            ft.PopupMenuButton(icon=AppIcon.SELECT_ALL, tooltip=tr("Select", "选择", "選択"), items=[
                ft.PopupMenuItem(content=tr("Recommended files", "推荐文件", "おすすめのファイル"),
                                 on_click=lambda _e: model.select_default()),
                ft.PopupMenuItem(content=tr("All files", "全部文件", "すべてのファイル"),
                                 on_click=lambda _e: model.select_all(True)),
                ft.PopupMenuItem(content=tr("None", "全不选", "選択解除"), on_click=lambda _e: model.select_all(False)),
            ]),
        ]
    shown = state.choosing and state.nodes
    head = ft.Row(spacing=Space.SM, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
        ft.Text(text.tracks_title(), style=text_style(TYPE.section_title_compact)),
        ft.Text(text.selection_text(len(chosen), sum(max(0, n.size) for n in chosen)) if shown else "",
                style=text_style(TYPE.meta, color=palette.on_surface_variant), expand=True),
        *tools,
    ])
    rows: list[ft.Control] = []
    if state.tree_loading and not state.nodes:
        rows.append(ft.Container(padding=Space.LG, alignment=ft.Alignment.CENTER, content=ft.ProgressRing()))
    elif state.tree_error and not state.nodes:
        rows.append(ft.Row(spacing=Space.SM, controls=[
            ft.Text(detail_info.load_failed_text(state.tree_error), style=text_style(TYPE.body, color=palette.danger.fg),
                    expand=True),
            ft.OutlinedButton(content=tr("Retry", "重试", "再試行"), icon=AppIcon.REFRESH,
                              on_click=lambda _e: shell.page.run_task(model.start)),
        ]))
    else:
        _rows(shell, model, state.nodes, 0, rows, last.part_key if last is not None and last.resumable else "")
        if not rows:
            rows.append(ft.Text(tr("This work lists no files.", "这部作品没有可用文件。", "この作品にはファイルがありません。"),
                                style=text_style(TYPE.body, color=palette.on_surface_variant)))
    return ft.Container(
        padding=Space.MD, border_radius=Radius.CARD, bgcolor=palette.card,
        content=ft.Column(spacing=2, controls=[head, *rows]),
    )


@ft.component
def WorkMarks(model: WorkModel):
    """The moments marked in the work's tracks; one plays the work from there."""
    shell = use_shell()
    palette = palette_for(shell.page)
    state = model.state
    tracks = tuple((node.key(model.work_id), node.title) for node in model.files() if node.is_audio)
    keys = tuple(key for key, _title in tracks)
    marks = use_marks(shell, keys)
    if not marks or state.work is None:
        return ft.Container(visible=False)

    async def seek(mark) -> None:
        await shell.audio.play_from(state.work, state.nodes, mark.key, mark.position_ms)

    return ft.Container(padding=Space.MD, border_radius=Radius.CARD, bgcolor=palette.card, content=ft.Column(
        spacing=Space.XS, controls=[ft.Text(marks_title(), style=text_style(TYPE.section_title_compact)),
                                    MarkList(keys, seek, titles=tracks)]))


def _similar(shell, model: WorkModel, width: float) -> ft.Control | None:
    cards = model.state.similar
    if not cards:
        return None
    view = shell.state.layout

    def open_work(card: CardView) -> None:
        shell.details.remember(model.similar.get(card.key))
        shell.open(routes.route(routes.DETAIL, "video", card.cover_key))

    metrics = layout.grid_metrics(width, view.width_class, text_height=text_height(), cover_size=cover_size_for(shell))
    rows = [
        ft.Row(spacing=metrics.gap, vertical_alignment=ft.CrossAxisAlignment.START, controls=[
            VideoCard(item, metrics.tile_width, shell.page, touch=view.is_touch, on_open=open_work, key=item.key)
            for item in cards[start:start + metrics.columns]])
        for start in range(0, len(cards), metrics.columns)
    ]
    return ft.Column(spacing=metrics.gap, controls=[
        ft.Text(text.similar_title() if model.site.downloads else text.related_title(),
                style=text_style(TYPE.section_title_compact)), *rows])


@ft.component
def WorkBody(model: WorkModel):
    shell = use_shell()
    state = model.state
    subscribe(state)
    local = shell.bookmarks.current
    subscribe(local.state)
    subscribe(shell.audio.now)
    subscribe(shell.asmr_account.state)  # the marks row comes and goes with the sign-in
    ft.use_effect(lambda: shell.page.run_task(local.prepare), [local])
    use_back_step(shell, bool(state.choosing), lambda: model.set_choosing(False))
    view = shell.state.layout
    width = view.body_width(CONTENT_MAX_WIDTH)

    async def start() -> None:
        await model.start(shell.details.previews.get(model.key))

    ft.use_effect(start, [model.work_id])

    async def recheck() -> None:
        await model.check_downloaded()

    ft.use_effect(recheck, [shell.state.download_marks_revision])
    history = shell.play_history
    subscribe(history.state)
    if state.work is not None:
        note_place(shell, state.work.title)
    last, set_last = ft.use_state(None)

    async def read_history() -> None:
        set_last(await history.get(model.key))

    ft.use_effect(lambda: shell.page.run_task(read_history), [model.key, history.state.revision])
    if shell.state.rating == "general" and state.work is None:
        # SFW: nothing of the work (files, a cover from the card) shows before it is known all-ages.
        failed = getattr(state, "error", "")
        return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.Text(
            failed, text_align=ft.TextAlign.CENTER) if failed else ft.ProgressRing())
    if state.work is not None and state.work.adult and shell.state.rating == "general":
        # A link opens the page directly: it keeps to the content rating like the lists do.
        return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.Text(
            tr("This work is not shown under the SFW rating.", "SFW 分级下不显示该作品。",
               "SFW ではこの作品を表示しません。"), text_align=ft.TextAlign.CENTER))
    controls: list[ft.Control] = [_header(shell, model, width, last)]
    tags = _tags(shell, model)
    if tags is not None:
        controls.append(tags)
    controls.append(_tracks(shell, model, last))
    if state.nodes:
        controls.append(WorkMarks(model, key=f"moments:{model.work_id}"))
    similar = _similar(shell, model, width)
    if similar is not None:
        controls += [ft.Divider(), similar]
    compact = view.width_class == layout.WIDTH_COMPACT
    clearance = 72 if shell.audio.now.work_key else 0  # the audio bar sits over the page's end
    return ft.ListView(expand=True, padding=ft.Padding.only(bottom=Space.XL + clearance), key="work", controls=[
        ft.Column(spacing=Space.MD if compact else Space.LG, controls=controls),
    ])


@ft.component
def WorkPage(key_text: str):
    shell = use_shell()
    site = works.site_of(key_text)
    # A sign-in coming or going drops the loaded works (a self-hosted server's, DLsite Play's).
    subscribe(shell.asmr_account.state)
    subscribe(shell.dlsite_account.state)
    if not site.enabled():
        return PageFrame(title=site.label, body=ft.Container(
            expand=True, alignment=ft.Alignment.CENTER,
            content=ft.Text(site.disabled_message(), text_align=ft.TextAlign.CENTER)))
    if site.key == dlsite.SOURCE and not shell.dlsite_account.signed_in:
        from ...components.dlsite_account import SignInPrompt

        return PageFrame(title=site.label, body=SignInPrompt())
    model = shell.works.model(key_text)
    return PageFrame(title=tr("Work", "作品", "作品"),
                     body=WorkBody(model, key=f"work:{model.key}:{shell.works.generation}"),
                     max_width=CONTENT_MAX_WIDTH, compact_header=shell.state.layout.is_mobile)
