"""A Jellyfin or Emby item: ``/detail/video/<kind>-<id>`` (or a tag's or year's key).

A container (a library, folder, series, season, album, collection, playlist, person, genre,
studio, tag or year) lists what it holds in the cover grid, with its view (titles, folders or
every video below), sort, watched state and genre / tag / studio / year filters, and the path
of folders above it. A playable item shows its record: pictures, the line of facts, the story,
genres, tags, studios and people (each opens its own list), the series or album it belongs to,
its files and streams, and similar items.
"""
from __future__ import annotations

from dataclasses import replace

import flet as ft

from ....core import mediaserver
from ....core.mediaserver import browse, home_layout, segments
from ....core.rating import RATINGS, rating_label
from ....core.mediaserver.models import Item, Source, collection_label, type_label
from ....i18n import tr
from ....presentation.formatting import _format_duration
from ....presentation.media.detail_metrics import CONTENT_MAX_WIDTH, video_stage_width
from ... import layout, routes
from ...components.cover import Cover
from ...components.cover_size import CoverSizeSlider
from ...components.media_filters import open_media_filters
from ...components.media_items import ItemGrid, MediaMenu, SignInPrompt, open_card, open_item, play_item
from ...components import player_extras
from ...components.page_frame import PageFrame
from ...components.season_download import open_season_download
from ...components.video_card import VideoCard, text_height
from ...components.video_grid import cover_size_for
from ...icons import AppIcon, StateIcon
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...stores.media_browse import ItemList
from ...stores.provenance import note_place
from ...stores.media_views import ContainerView, starting_view
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space

# ── loading the item ─────────────────────────────────────────────────────────


@ft.component
def MediaPage(key: str, play: bool = False, sort: str = ""):
    """``play``: start the item at once (``/detail/video/<key>/play``); ``sort``: a library opened from a
    Home library row in that row's order (``/detail/video/<key>/sort-<Sort>``)."""
    shell = use_shell()
    kind = mediaserver.kind_of(key)
    session = shell.media_accounts[kind]
    subscribe(session.state)
    item, set_item = ft.use_state(None)
    error, set_error = ft.use_state("")
    epoch = session.state.epoch

    async def load() -> None:
        set_error("")
        if not mediaserver.enabled(kind):
            set_error(mediaserver.disabled_message(kind))
            return
        await session.restore()
        if not session.signed_in:
            return
        try:
            found = await session.call(browse.resolve, key)
        except Exception as exc:
            set_error(str(exc) if isinstance(exc, mediaserver.MediaServerError) else
                      tr("Could not load the item.", "条目加载失败。", "項目を読み込めません。"))
            return
        set_item(found)

    def start() -> None:
        shell.page.run_task(load)

    ft.use_effect(start, [key, epoch])
    name = mediaserver.label(kind)
    if not mediaserver.enabled(kind) or (not session.signed_in and not session.state.busy and not error):
        return PageFrame(title=name, body=SignInPrompt(kind))
    if item is None:
        palette = palette_for(shell.page)
        body = ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.Column(
            tight=True, spacing=Space.MD, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                ft.Icon(AppIcon.ERROR, color=palette.danger.fg, size=Size.ICON_LG),
                ft.Text(error, style=text_style(TYPE.body), text_align=ft.TextAlign.CENTER, selectable=True),
                ft.OutlinedButton(content=tr("Try again", "重试", "再試行"), icon=AppIcon.REFRESH,
                                  on_click=lambda _e: start()),
            ]) if error else ft.ProgressRing())
        return PageFrame(title=name, body=body)
    if item.is_container:
        return ContainerPage(item, sort, key=f"list:{key}:{sort}:{epoch}")
    return ItemPage(item, autoplay=play, key=f"item:{key}:{epoch}")


# ── a container: the grid with its tools ─────────────────────────────────────


def _title(item: Item) -> str:
    if item.type == "Tag":
        return f"#{item.name}"
    if item.type == "Season" and item.series_name:
        return f"{item.series_name} · {item.name}"
    return item.name or type_label(item.type, item.collection_type)


def _breadcrumbs(shell, item: Item, trail: tuple[Item, ...]) -> ft.Control | None:
    if not trail:
        return None
    palette = palette_for(shell.page)
    controls: list[ft.Control] = []
    for step in trail:
        controls += [
            ft.TextButton(content=step.name, on_click=lambda _e, key=step.key: open_item(shell, key),
                          style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=Space.XS))),
            ft.Icon(AppIcon.CHEVRON_RIGHT, size=Size.ICON_SM, color=palette.on_surface_variant),
        ]
    controls.append(ft.Text(item.name, style=text_style(TYPE.label), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS))
    return ft.Row(spacing=0, scroll=ft.ScrollMode.AUTO, vertical_alignment=ft.CrossAxisAlignment.CENTER,
                  controls=controls)


def _summary(item: Item, total: int) -> str:
    parts = []
    if item.type == "CollectionFolder":
        parts.append(collection_label(item.collection_type))
    elif item.type not in ("Tag", "Year"):
        parts.append(type_label(item.type))
    if item.year and item.type in ("Series", "BoxSet", "MusicAlbum"):
        parts.append(str(item.year))
    if total:
        parts.append(tr(f"{total} items", f"{total} 项", f"{total} 件"))
    return " · ".join(parts)


@ft.component
def ContainerPage(item: Item, sort: str = ""):
    shell = use_shell()
    kind = item.kind
    session = shell.media_accounts[kind]
    palette = palette_for(shell.page)
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT
    epoch = session.state.epoch
    library = item.type == "CollectionFolder"
    # A library opened from a Home library row shows that row's items in its order, kept apart from
    # the library's own saved view.
    row_order = sort if library and sort in home_layout.ROW_SORTS else ""
    view_key = f"{item.key}#{row_order}" if row_order else item.key
    note_place(shell, _title(item))

    def opening() -> ContainerView:
        # Back from an item: the page as it was left (its view, order, filters and loaded cards).
        found = shell.media_views.get(view_key, epoch)
        if found is not None:
            return found
        if row_order:
            # (a library of titles lists them; one of folders, every video below: as the row did)
            start_mode = browse.MODE_TITLES if browse.library_title_types(item.collection_type) else browse.MODE_ALL
            return ContainerView(epoch, start_mode, home_layout.row_query(item.id, item.collection_type, row_order),
                                 ItemList(shell, kind))
        start_mode, start_query = starting_view(lambda value: browse.listing(item, value), item.key, library)
        return ContainerView(epoch, start_mode, start_query, ItemList(shell, kind))

    view, _ = ft.use_state(opening)
    items = view.items
    subscribe(items.state)
    mode, set_mode = ft.use_state(view.mode)
    listing = browse.listing(item, mode)
    query, set_query = ft.use_state(view.query)
    trail, set_trail = ft.use_state(())
    values, set_values = ft.use_state(None)

    def reload(force: bool = False) -> None:
        if not force and items.source == query and (items.state.loaded or items.state.loading):
            return  # the cards kept from the last visit
        items.source = query
        shell.page.run_task(items.load, lambda start, limit: browse.items(kind, query, start, limit))

    def keep() -> None:
        shell.media_views.put(view_key, ContainerView(epoch, listing.mode, query, items))
        if library and not row_order:
            shell.media_views.remember(item.key, listing.mode, query)

    ft.use_effect(reload, [query])
    ft.use_effect(keep, [listing.mode, query])

    async def load_trail() -> None:
        if item.type in ("Tag", "Year", "Person", "Genre", "MusicGenre", "Studio", "CollectionFolder"):
            return
        try:
            set_trail(await session.call(browse.ancestors, kind, item.id))
        except Exception:
            pass  # the page works without its path

    ft.use_effect(lambda: shell.page.run_task(load_trail), [item.key])

    def choose_mode(value: str) -> None:
        set_mode(value)
        set_query(browse.listing(item, value).query)

    def set_sort(sort: str) -> None:
        descending = sort in ("DateCreated", "PremiereDate", "ProductionYear", "CommunityRating", "PlayCount",
                              "DatePlayed")
        set_query(replace(query, sort=sort, descending=descending))

    async def filters() -> None:
        found = values
        if found is None:
            try:
                found = await session.call(browse.filter_values, kind, query)
            except Exception as exc:
                notice(shell.page, "error", tr("Could not read the filters", "无法读取筛选项", "絞り込み項目を読めません"),
                       str(exc) if isinstance(exc, mediaserver.MediaServerError) else "")
                return
            set_values(found)
        open_media_filters(shell, query, found, set_query, base=listing.query)

    tools: list[ft.Control] = []
    if listing.modes:
        tools.append(ft.SegmentedButton(
            selected=[listing.mode], show_selected_icon=False,
            segments=[ft.Segment(value=value, label=browse.mode_label(value)) for value in listing.modes],
            on_change=lambda e: choose_mode((list(e.control.selected or []) or [listing.mode])[0]),
        ))
    if listing.sorts:
        tools.append(ft.PopupMenuButton(
            tooltip=tr("Sort", "排序", "並べ替え"),
            content=ft.Row(tight=True, spacing=Space.XS, controls=[
                ft.Icon(AppIcon.SORT, size=Size.ICON_SM),
                ft.Text(browse.sort_label(query.sort), style=text_style(TYPE.label)),
            ]),
            items=[ft.PopupMenuItem(content=browse.sort_label(sort), checked=sort == query.sort,
                                    on_click=lambda _e, sort=sort: set_sort(sort)) for sort in listing.sorts],
        ))
        if query.sort != "Random":
            tools.append(ft.IconButton(
                icon=AppIcon.SORT_DESC if query.descending else AppIcon.SORT_ASC,
                tooltip=tr("Descending", "降序", "降順") if query.descending else tr("Ascending", "升序", "昇順"),
                on_click=lambda _e: set_query(replace(query, descending=not query.descending))))
        else:
            tools.append(ft.IconButton(icon=AppIcon.RANDOM, tooltip=tr("Shuffle again", "重新随机", "もう一度シャッフル"),
                                       on_click=lambda _e: reload(force=True)))
    if listing.filters:
        active = query.filtered(listing.query)
        tools.append(ft.IconButton(
            icon=AppIcon.FILTER,
            icon_color=palette.primary if active else None,
            tooltip=tr("Filter", "筛选", "絞り込み"), on_click=lambda _e: shell.page.run_task(filters)))
        if active:
            tools.append(ft.TextButton(content=tr("Clear filters", "清除筛选", "絞り込みを解除"),
                                       on_click=lambda _e: set_query(query.cleared(listing.query))))
    summary = _summary(item, items.state.total)
    header: list[ft.Control] = []
    crumbs = _breadcrumbs(shell, item, trail)
    if crumbs is not None:
        header.append(crumbs)
    if item.type in ("Series", "BoxSet", "MusicAlbum", "Person", "MusicArtist", "Season") and (item.overview or item.poster()):
        header.append(_container_intro(shell, item, compact))
    header.append(ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.XS,
                         vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                             ft.Text(summary, style=text_style(TYPE.meta, color=palette.on_surface_variant)),
                             *tools]))
    body = ft.Column(expand=True, spacing=Space.SM, controls=[
        *header,
        ft.Container(expand=True, content=ItemGrid(items, scroll_key=f"{item.kind}:{item.id}:{mode}:{query.sort}",
                                                   empty=_empty_text(query.filtered(listing.query)))),
    ])
    download = ft.IconButton(
        icon=AppIcon.DOWNLOAD, tooltip=tr("Download the season", "下载本季", "シーズンをダウンロード") if item.type == "Season" else
        tr("Download the series", "下载全剧", "シリーズをダウンロード"),
        on_click=lambda _e: open_season_download(shell, item),
    ) if shell.caps.downloads and (item.type == "Series" or item.type == "Season" and item.series_id) else None
    actions = [CoverSizeSlider(), download, _web_button(shell, item)]
    return PageFrame(title=_title(item), body=body, actions=[a for a in actions if a is not None])


def _empty_text(filtered: bool) -> str:
    if filtered:
        return tr("Nothing matches these filters.", "没有符合筛选条件的内容。", "絞り込み条件に合うものはありません。")
    return tr("Nothing here.", "这里什么都没有。", "何もありません。")


def _container_intro(shell, item: Item, compact: bool) -> ft.Control:
    palette = palette_for(shell.page)
    poster = item.poster()
    facts = [part for part in (
        str(item.year) if item.year else "", item.official_rating,
        f"★ {item.community_rating:.1f}" if item.community_rating else "",
        ", ".join(name for _id, name in item.genres[:4]),
    ) if part]
    texts: list[ft.Control] = []
    if facts:
        texts.append(ft.Text(" · ".join(facts), style=text_style(TYPE.meta, color=palette.on_surface_variant)))
    if item.overview:
        texts.append(ft.Text(item.overview, style=text_style(TYPE.body), max_lines=3 if compact else 4,
                             overflow=ft.TextOverflow.ELLIPSIS, selectable=True))
    controls: list[ft.Control] = []
    if poster:
        width = 72 if compact else 96
        aspect = 1.0 if item.type in ("MusicAlbum", "MusicArtist") else 2 / 3
        controls.append(Cover("ms_poster", item.key, poster, width, aspect=aspect, radius=Radius.CHIP))
    controls.append(ft.Column(expand=True, spacing=Space.XS, controls=texts))
    return ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.START, controls=controls)


def _web_button(shell, item: Item) -> ft.Control | None:
    if not mediaserver.parse_key(item.key)[0]:
        return None
    menu = MediaMenu(shell)
    link = menu._link(item.key)
    if not link:
        return None
    return ft.IconButton(icon=AppIcon.BROWSER, tooltip=tr("Open in the web client", "在网页端打开", "Web クライアントで開く"),
                         on_click=lambda _e: shell.page.run_task(ft.UrlLauncher().launch_url, link))


# ── a playable item ──────────────────────────────────────────────────────────


def _facts(item: Item) -> str:
    parts = [type_label(item.type)]
    if item.episode_code:
        parts.append(item.episode_code)
    if item.year:
        parts.append(str(item.year))
    elif item.date:
        parts.append(item.date)
    if item.duration:
        parts.append(_format_duration(item.duration))
    if item.official_rating:
        # IwaraTool's NFO writes the app's own content ratings (general / ecchi): their names here.
        parts.append(rating_label(item.official_rating) if item.official_rating in RATINGS else item.official_rating)
    if item.community_rating:
        parts.append(f"★ {item.community_rating:.1f}")
    if item.critic_rating:
        parts.append(tr(f"Critics {item.critic_rating:.0f}%", f"影评 {item.critic_rating:.0f}%",
                        f"批評家 {item.critic_rating:.0f}%"))
    return " · ".join(parts)


def _status(shell, item: Item) -> ft.Control | None:
    palette = palette_for(shell.page)
    chips: list[ft.Control] = []
    user = item.user
    if user.played:
        chips.append((AppIcon.WATCHED, tr("Watched", "已看", "視聴済み")
                      + (f" ×{user.play_count}" if user.play_count > 1 else "")))
    elif user.position_ticks and item.runtime_ticks:
        stamp = _format_duration(user.position_ticks / 10_000_000)
        chips.append((AppIcon.HISTORY, tr(f"Watched to {stamp}", f"已看至 {stamp}", f"{stamp} まで視聴")))
    if not chips:  # (a favorite shows on its button)
        return None
    return ft.Row(wrap=True, spacing=Space.MD, controls=[
        ft.Row(tight=True, spacing=Space.XS, controls=[
            ft.Icon(icon, size=Size.ICON_SM, color=palette.primary),
            ft.Text(text, style=text_style(TYPE.meta, color=palette.primary))])
        for icon, text in chips])


def _section(title: str, *controls: ft.Control) -> ft.Control:
    return ft.Column(spacing=Space.SM, controls=[ft.Text(title, style=text_style(TYPE.subtitle)), *controls])


def _chips(shell, entries: list[tuple[str, str, object]]) -> ft.Control:
    """``(label, key, icon)``: a chip that opens the key's list (a chip without a key only shows)."""
    return ft.Row(wrap=True, spacing=Space.XS, run_spacing=Space.XS, controls=[
        ft.Chip(label=label, leading=ft.Icon(icon, size=Size.ICON_SM) if icon else None,
                on_click=(lambda _e, key=key: open_item(shell, key)) if key else None)
        for label, key, icon in entries])


def _taxonomy(shell, item: Item) -> list[ft.Control]:
    kind = item.kind
    blocks: list[ft.Control] = []
    genres = [(name, mediaserver.key(kind, ident), None) for ident, name in item.genres]
    tags = [(f"#{name}", mediaserver.tag_key(kind, name), AppIcon.TAG) for name in item.tags]
    studios = [(name, mediaserver.key(kind, ident), AppIcon.AUTHORS) for ident, name in item.studios]
    if genres or tags:
        blocks.append(_section(tr("Genres and tags", "类型与标签", "ジャンルとタグ"), _chips(shell, genres + tags)))
    if studios:
        blocks.append(_section(tr("Studios", "工作室", "スタジオ"), _chips(shell, studios)))
    return blocks


def _people(shell, item: Item, width: float) -> ft.Control | None:
    if not item.people:
        return None
    palette = palette_for(shell.page)
    size = 72

    def person(entry) -> ft.Control:
        key = mediaserver.key(item.kind, entry.id)
        from ....core.mediaserver.client import image_url

        picture = image_url(item.kind, entry.id, "Primary", entry.image_tag, width=200) if entry.image_tag else ""
        role = entry.role or {"Director": tr("Director", "导演", "監督"), "Writer": tr("Writer", "编剧", "脚本"),
                              "Producer": tr("Producer", "制片", "プロデューサー"),
                              "Composer": tr("Composer", "作曲", "作曲")}.get(entry.type, "")
        return ft.Container(
            width=size + Space.XL, ink=True, border_radius=Radius.CHIP, padding=Space.XS,
            on_click=(lambda _e: open_item(shell, key)) if key else None,
            content=ft.Column(tight=True, spacing=Space.XS, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                Cover("ms_person", key or entry.name, picture, size, aspect=1.0, round=True, icon=AppIcon.AUTHOR),
                ft.Text(entry.name, style=text_style(TYPE.label), max_lines=2, text_align=ft.TextAlign.CENTER,
                        overflow=ft.TextOverflow.ELLIPSIS),
                ft.Text(role, style=text_style(TYPE.meta, color=palette.on_surface_variant), max_lines=1,
                        text_align=ft.TextAlign.CENTER, overflow=ft.TextOverflow.ELLIPSIS),
            ]))

    return _section(tr("Cast and crew", "演职人员", "キャストとスタッフ"), ft.Row(
        scroll=ft.ScrollMode.AUTO, spacing=Space.XS, vertical_alignment=ft.CrossAxisAlignment.START,
        controls=[person(entry) for entry in item.people[:40]]))


def _size_text(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return ""


def _source_lines(source: Source) -> list[str]:
    lines = []
    head = [part for part in (source.container.upper(), _size_text(source.size) if source.size else "",
                              f"{source.bitrate / 1_000_000:.1f} Mbps" if source.bitrate else "") if part]
    if head:
        lines.append(" · ".join(head))
    for stream in source.streams:
        if stream.type == "Video":
            label = tr("Video", "视频", "映像")
            detail = " ".join(part for part in (stream.codec.upper(), f"{stream.width}×{stream.height}"
                                                if stream.width else "") if part)
        elif stream.type == "Audio":
            label = tr("Audio", "音频", "音声")
            detail = stream.title or " ".join(part for part in (stream.codec.upper(), stream.language,
                                                                f"{stream.channels}ch" if stream.channels else "") if part)
        else:
            label = tr("Subtitles", "字幕", "字幕")
            detail = stream.title or " ".join(part for part in (stream.codec.upper(), stream.language) if part)
        lines.append(f"{label}: {detail}")
    return lines


def _files(shell, item: Item) -> ft.Control | None:
    if not item.sources:
        return None
    palette = palette_for(shell.page)
    blocks: list[ft.Control] = []
    for source in item.sources:
        texts: list[ft.Control] = []
        if len(item.sources) > 1 and source.name:
            texts.append(ft.Text(source.name, style=text_style(TYPE.label)))
        texts += [ft.Text(line, style=text_style(TYPE.meta, color=palette.on_surface_variant)) for line in
                  _source_lines(source)]
        if source.path:
            texts.append(ft.Text(source.path, style=text_style(TYPE.meta, color=palette.on_surface_variant),
                                 selectable=True, max_lines=3, overflow=ft.TextOverflow.ELLIPSIS))
        blocks.append(ft.Container(padding=Space.MD, border_radius=Radius.CARD, bgcolor=palette.card,
                                   content=ft.Column(spacing=Space.XXS, controls=texts)))
    return _section(tr("Files", "文件", "ファイル"), *blocks)


def _belongs(shell, item: Item) -> ft.Control | None:
    """The series and season of an episode, the album and artists of a track."""
    kind = item.kind
    entries: list[tuple[str, str, object]] = []
    if item.series_id and item.series_name:
        entries.append((item.series_name, mediaserver.key(kind, item.series_id), AppIcon.PLAYLIST))
    if item.season_id and item.season_name:
        entries.append((item.season_name, mediaserver.key(kind, item.season_id), AppIcon.FOLDER))
    if item.album_id and item.album:
        entries.append((item.album, mediaserver.key(kind, item.album_id), AppIcon.AUDIO))
    entries += [(name, mediaserver.key(kind, ident), AppIcon.AUTHOR) for ident, name in item.artists if ident]
    if item.parent_id and not entries:
        entries.append((tr("Folder", "所在文件夹", "フォルダー"), mediaserver.key(kind, item.parent_id), AppIcon.FOLDER_UP))
    return _chips(shell, entries) if entries else None


def _episodes(shell, previous: Item | None, following: Item | None) -> ft.Control | None:
    """Step to the episode before or after (and start it)."""
    if previous is None and following is None:
        return None
    buttons = []
    if previous is not None:
        buttons.append(ft.TextButton(content=tr("Previous episode", "上一集", "前のエピソード"), icon=AppIcon.SKIP_PREVIOUS,
                                     tooltip=previous.search_video().title,
                                     on_click=lambda _e: play_item(shell, previous.key)))
    if following is not None:
        buttons.append(ft.TextButton(content=tr("Next episode", "下一集", "次のエピソード"), icon=AppIcon.SKIP_NEXT,
                                     tooltip=following.search_video().title,
                                     on_click=lambda _e: play_item(shell, following.key)))
    return ft.Row(wrap=True, spacing=Space.XS, controls=buttons)


def _origin(shell, item: Item) -> ft.Control | None:
    """A file IwaraTool downloaded (its NFO names the post): open that post here."""
    site, key = item.origin()
    if not key:
        return None
    name = "Iwara" if site == "iwara" else "Hanime1"
    return ft.OutlinedButton(content=tr(f"Original post on {name}", f"{name} 原帖", f"{name} の元の投稿"),
                             icon=AppIcon.LINK, tooltip=key,
                             on_click=lambda _e: shell.open(routes.route(routes.DETAIL, "video", key)))


def _links(shell, item: Item) -> ft.Control | None:
    if not item.external_urls:
        return None
    return ft.Row(wrap=True, spacing=Space.XS, controls=[
        ft.TextButton(content=name or url, icon=AppIcon.LINK,
                      on_click=lambda _e, url=url: shell.page.run_task(ft.UrlLauncher().launch_url, url))
        for name, url in item.external_urls])


@ft.component
def SimilarRow(item: Item, width: float):
    shell = use_shell()
    session = shell.media_accounts[item.kind]
    found, set_found = ft.use_state(None)

    async def load() -> None:
        try:
            set_found(await session.call(browse.similar, item.kind, item.id, 12))
        except Exception:
            set_found(())

    ft.use_effect(lambda: shell.page.run_task(load), [item.key])
    if not found:
        return ft.Container()
    metrics = layout.grid_metrics(width, shell.state.layout.width_class, text_height=text_height(),
                                  cover_size=cover_size_for(shell))
    tile = min(metrics.tile_width, 220)
    menu = MediaMenu(shell)
    from ....presentation.media.cards import video_card

    cards = [video_card(entry.search_video()) for entry in found]
    return _section(tr("Similar", "相似内容", "似ている作品"), ft.ListView(
        horizontal=True, height=tile * 9 / 16 + text_height(), spacing=Space.MD, build_controls_on_demand=True,
        controls=[VideoCard(card, tile, shell.page, touch=shell.state.layout.is_touch, menu=menu,
                            on_open=lambda c: open_card(shell, c), key=card.key) for card in cards]))


def _next_title(following: Item | None) -> str:
    if following is None:
        return ""
    code = following.episode_code
    return f"{code} · {following.name}" if code else following.name


def _play_overlay(shell, width: float, on_play) -> ft.Control:
    palette = palette_for(shell.page)
    return ft.Container(
        width=width, height=width * 9 / 16, alignment=ft.Alignment.CENTER, on_click=lambda _e: on_play(),
        content=ft.Container(
            width=Size.ICON_LG * 3, height=Size.ICON_LG * 3, border_radius=Radius.FULL,
            bgcolor=palette.cover_scrim, alignment=ft.Alignment.CENTER,
            content=ft.Icon(AppIcon.PLAY, color=palette.on_cover_scrim, size=Size.ICON_LG * 1.6)))


def _actions(shell, item: Item, on_play, on_mark, busy: str, on_download=None, resume_ms: int | None = None) -> ft.Control:
    """Play (or go on from where the server says, or ``resume_ms`` once a play here wrote its own), favorite,
    watched."""
    user = item.user
    if resume_ms is None:
        resume_ms = user.position_ticks // 10_000 if user.position_ticks and not user.played else 0
    resume = resume_ms and item.runtime_ticks
    label = (tr(f"Continue from {_format_duration(resume_ms / 1000)}",
                f"从 {_format_duration(resume_ms / 1000)} 继续",
                f"{_format_duration(resume_ms / 1000)} から再生") if resume
             else tr("Play", "播放", "再生"))
    favorite = ft.OutlinedButton(
        content=tr("Favorite", "已收藏", "お気に入り") if user.favorite else tr("Add to favorites", "收藏", "お気に入りに追加"),
        icon=StateIcon.SAVED.pick(user.favorite), disabled=bool(busy),
        on_click=lambda _e: on_mark("favorite", not user.favorite))
    played = ft.OutlinedButton(
        content=tr("Mark unwatched", "标为未看", "未視聴にする") if user.played else tr("Mark watched", "标为已看", "視聴済みにする"),
        icon=AppIcon.WATCHED, disabled=bool(busy), on_click=lambda _e: on_mark("played", not user.played))
    download = [ft.OutlinedButton(content=tr("Download", "下载", "ダウンロード"), icon=AppIcon.DOWNLOAD,
                                  on_click=lambda _e: on_download())] if on_download is not None else []
    return ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.XS, controls=[
        ft.FilledButton(content=label, icon=AppIcon.PLAY, on_click=lambda _e: on_play()), favorite, played, *download])


@ft.component
def ItemPage(item: Item, autoplay: bool = False):
    from dataclasses import replace as changed

    from ...components.player import InlinePlayer
    from ...stores.media_playback import set_mark

    shell = use_shell()
    palette = palette_for(shell.page)
    view = shell.state.layout
    compact = view.width_class == layout.WIDTH_COMPACT
    width = min(view.body_width(CONTENT_MAX_WIDTH), CONTENT_MAX_WIDTH)
    playing, set_playing = ft.use_state(False)
    marks, set_marks = ft.use_state(lambda: (item.user.favorite, item.user.played))
    busy, set_busy = ft.use_state("")
    neighbours, set_neighbours = ft.use_state((None, None))  # an episode's previous and next
    skippable, set_skippable = ft.use_state(())  # intro, credits… (segments.py)
    item = changed(item, user=changed(item.user, favorite=marks[0], played=marks[1]))
    note_place(shell, item.name)

    async def load_neighbours() -> None:
        if item.type != "Episode":
            return
        try:
            set_neighbours(await shell.media_accounts[item.kind].call(browse.adjacent_episodes, item))
        except Exception:
            pass  # the page works without them

    ft.use_effect(lambda: shell.page.run_task(load_neighbours), [item.key])

    async def load_segments() -> None:
        if not item.playable or item.is_audio:
            return
        try:
            set_skippable(await shell.media_accounts[item.kind].call(segments.segments, item))
        except Exception:
            pass  # nothing to skip

    ft.use_effect(lambda: shell.page.run_task(load_segments), [item.key])

    synced = ft.use_ref(False)
    subscribe(shell.progress.state)  # the resume point a closed player wrote

    def play() -> None:
        if not item.playable:
            return
        user = item.user
        if not synced.current and item.runtime_ticks:
            # The server's position for this account comes first (another device may have moved it on, or
            # marked it watched); once only: a later play on this page goes on from where this one stopped.
            synced.current = True
            position = user.position_ticks // 10_000 if user.position_ticks and not user.played else 0
            shell.progress.remember(item.key, position, item.runtime_ticks // 10_000)
        shell.media_reports.register(item)
        set_playing(True)

    def play_pressed() -> None:
        player_extras.count_run(shell, False)  # the viewer is here: "Still watching?" counts again
        play()

    def start() -> None:
        if autoplay and item.playable:
            play()

    ft.use_effect(start, [])

    def closed() -> None:
        set_playing(False)

    def ended() -> None:
        set_marks((marks[0], True))  # (the player told the server it played to the end; the player offers the next)

    async def mark(what: str, on: bool) -> None:
        set_busy(what)
        try:
            if await set_mark(shell, item, what, on):
                set_marks((on, marks[1]) if what == "favorite" else (marks[0], on))
        finally:
            set_busy("")

    side = width >= 760 and not playing  # the picture beside the record (the player takes the full width)
    picture_width = min(width * 0.45, 560) if side else width
    picture_width = min(picture_width, max(240.0, (view.usable_height - 220) * 16 / 9))
    if playing:
        stage_width = video_stage_width(width, view.usable_height)
        stage: ft.Control = ft.Container(alignment=ft.Alignment.TOP_CENTER, content=InlinePlayer(
            item.key, item.name, shell.state.site, stage_width, on_close=closed, on_complete=ended, handoff=True,
            media_line=item.series_name or item.album,
            segments=skippable, chapters=segments.chapter_list(item),
            next_title=_next_title(neighbours[1]),
            subtitle_memory=f"{item.kind}:{item.series_id}" if item.series_id else "",
            author=item.series_name or item.album or ", ".join(name for _id, name in item.artists[:2]),
            cover=item.picture(width=480),
            on_previous=(lambda: play_item(shell, neighbours[0].key)) if neighbours[0] is not None else None,
            on_next=(lambda: play_item(shell, neighbours[1].key)) if neighbours[1] is not None else None,
            key=f"player:{item.key}"))
    else:
        picture = item.backdrop() if item.type == "Movie" and item.backdrop() else item.picture(width=1280)
        stage = ft.Stack(width=picture_width, height=picture_width * 9 / 16, controls=[
            Cover("ms_backdrop", item.key, picture, picture_width, radius=Radius.CARD,
                  icon=AppIcon.AUDIO if item.is_audio else AppIcon.VIDEO),
            *([_play_overlay(shell, picture_width, play_pressed)] if item.playable else []),
        ])
    record: list[ft.Control] = [
        ft.Text(item.name, style=text_style(TYPE.section_title_compact if compact else TYPE.section_title), selectable=True),
        *([ft.Text(item.original_title, style=text_style(TYPE.body, color=palette.on_surface_variant), selectable=True)]
          if item.original_title and item.original_title != item.name else []),
        ft.Text(_facts(item), style=text_style(TYPE.meta, color=palette.on_surface_variant)),
    ]
    for block in (_status(shell, item), _belongs(shell, item), _episodes(shell, *neighbours), _origin(shell, item)):
        if block is not None:
            record.append(block)

    async def download() -> None:
        await shell.downloads.stage_videos([item.search_video()], rule_id=shell.downloads.page_rule("detail"),
                                           label=item.name)

    resume_ms = None  # the Play button names where a play would start: after a play here, where that one stopped
    if synced.current:
        point = shell.progress.get(item.key)
        resume_ms = point.position_ms if point else 0
    record.append(_actions(shell, item, play_pressed, lambda what, on: shell.page.run_task(mark, what, on), busy,
                           (lambda: shell.page.run_task(download)) if shell.caps.downloads and item.playable and item.can_download else None,
                           resume_ms))
    if item.taglines:
        record.append(ft.Text(item.taglines[0], style=text_style(TYPE.body, color=palette.on_surface_variant),
                              italic=True))
    long_story = side and len(item.overview) > 600
    if item.overview and not long_story:
        # (Selectable text with a line cap reserves the room of every line it may hold: none here.)
        record.append(ft.Text(item.overview, style=text_style(TYPE.body), selectable=True))
    if side:
        main: list[ft.Control] = [ft.Row(spacing=Space.XL, vertical_alignment=ft.CrossAxisAlignment.START, controls=[
            stage, ft.Column(expand=True, spacing=Space.SM, controls=record)])]
        if long_story:  # the whole story below the picture and the record
            main.append(ft.Text(item.overview, style=text_style(TYPE.body), selectable=True))
    else:
        main = [ft.Container(alignment=ft.Alignment.TOP_CENTER, content=stage),
                ft.Column(spacing=Space.SM, controls=record)]
    main += _taxonomy(shell, item)
    for block in (_people(shell, item, width), _files(shell, item), _links(shell, item)):
        if block is not None:
            main.append(block)
    main.append(SimilarRow(item, width))
    body = ft.ListView(expand=True, padding=ft.Padding.only(bottom=Space.XL), controls=[
        ft.Column(spacing=Space.MD if compact else Space.LG, controls=main)])
    actions = [_web_button(shell, item)]
    # An episode or a track is named by what holds it (the item's own name is right below).
    heading = item.series_name if item.type == "Episode" and item.series_name else (
        item.album if item.type == "Audio" and item.album else type_label(item.type))
    return PageFrame(title=heading, body=body, actions=[a for a in actions if a is not None],
                     max_width=CONTENT_MAX_WIDTH, compact_header=view.is_mobile)
