"""A downloaded ASMR.one work in the library: its cover, files and the audio player (no site needed)."""
from __future__ import annotations

from dataclasses import replace

import flet as ft

from ....core import asmr
from ....core.asmr.models import IMAGE, Node
from ....core.image_size import EXTENSIONS as PICTURES
from ....core.media_identity import site_label
from ....core.sqlite_utils import local_time
from ....i18n import tr
from ....presentation import asmr as asmr_text
from ....presentation.history import asmr_works
from ....presentation.history import library_text
from ... import layout, routes
from ...components.cover import Cover
from ...icons import AppIcon
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from ..detail.asmr_preview import look_at, opens
from ..detail.asmr_watch import EXTENSIONS as VIDEOS
from ..detail.asmr_watch import watch, watch_button


def _playable(states: dict, key: str) -> bool:
    """A file this machine can read: still there (even after the download folder moved) or on the NAS."""
    state = states.get(key)
    return not state or state[1] == "remote" or bool(state[3])


def _readable(states: dict, key: str) -> bool:
    """A file the previews can read: a copy that only plays, from an aria2 host over HTTP, is none."""
    state = states.get(key)
    return not state or bool(state[3])


def play_work(shell, record: dict, file_key: str = "") -> None:
    """The work's downloaded tracks in the audio player, from ``file_key`` when given."""
    states = shell.library.states
    work, nodes = asmr_works.work_and_nodes(record, lambda key: _playable(states, key))
    _work, file_id = asmr.parse_key(file_key)
    start = next((node for node in nodes if file_id and node.file_id == str(file_id)), None)

    async def play() -> None:
        await shell.audio.play(work, nodes, start, offline=True)
        # Heard once it actually plays (not refused under SFW, not a work of subtitles only).
        audio = shell.audio.state
        if audio.work_key == work.key and audio.tracks and not str(record.get("watched_at", "") or ""):
            await shell.library.set_watched([str(record.get("video_id", "") or "")], True)

    shell.page.run_task(play)


def _shown(node: Node) -> Node:
    """A file known by its name alone, as the previews want it."""
    return replace(node, kind=IMAGE) if node.ext in PICTURES else node


def look_at_file(shell, record: dict, file_key: str) -> None:
    """A picture, script or document of the work, from its downloaded copy."""
    states = shell.library.states
    work, nodes = asmr_works.work_and_nodes(record, lambda key: _readable(states, key))
    nodes = tuple(map(_shown, nodes))
    node = next((node for node in nodes if node.key(work.work_id) == file_key), None)
    if work.adult and shell.state.rating == "general":
        notice(shell.page, "info", asmr_text.hidden_text())  # as the work's page and the players keep to it
    elif node is not None:
        look_at(shell, work, work.work_id, node, nodes)


def _file_icon(name: str):
    ext = asmr.extension(name)
    if ext in asmr.AUDIO_EXTENSIONS:
        return AppIcon.AUDIO
    if ext in asmr.SUBTITLE_EXTENSIONS:
        return AppIcon.SUBTITLES
    if ext in PICTURES:
        return AppIcon.IMAGE
    if ext in VIDEOS:
        return AppIcon.VIDEO
    return AppIcon.TEXT


@ft.component
def WorkRecordPanel(video_id: str, *, wide: bool = True):
    from .record import SIDE_PANEL, remove_records, toggle_watched

    shell = use_shell()
    store = shell.library
    subscribe(store.state)
    subscribe(shell.audio.now)
    page = shell.page
    palette = palette_for(page)
    record = store.record(video_id)
    if record is None:
        return ft.Container(expand=True, alignment=ft.Alignment.CENTER,
                            content=ft.Text(library_text.missing_record_text(), style=text_style(TYPE.body)))
    label, key, detail = store.state_of(record)
    width = SIDE_PANEL - 2 * Space.MD if wide else min(shell.state.layout.body_width(layout.MAX_WIDTH_FORM), 720)
    watched = bool(str(record.get("watched_at", "") or ""))
    info = record.get(asmr_works.WORK) if isinstance(record.get(asmr_works.WORK), dict) else {}
    folder = asmr_works.info_folder(record)
    now = shell.audio.now
    playing_here = now.work_key == video_id

    def line(name: str, value: str) -> ft.Control | None:
        if not value:
            return None
        return ft.Column(spacing=0, controls=[
            ft.Text(name, style=text_style(TYPE.meta, color=palette.on_surface_variant)),
            ft.Text(value, style=text_style(TYPE.body), selectable=True),
        ])

    labels = library_text.column_labels()
    vas = "、".join(str(v) for v in info.get("vas") or () if v)
    rows = [line(labels["state"], f"{label} — {detail}"),
            line(tr("Source site", "来源站点", "配信サイト"), site_label(asmr.SOURCE)),
            line(tr("Circle", "社团", "サークル"), str(record.get("author", "") or "")),
            line(tr("Voice actors", "声优", "声優"), vas),
            line(labels["published"], str(record.get("published_at", "") or "")[:10]),
            line(labels["downloaded"], local_time(record.get("downloaded_at"))),
            line(labels["path"], folder or str(record.get("file_path", "") or "")),
            line("RJ", str(info.get("code", "") or asmr.rj_code(record.get("native_id"))))]

    def file_row(file: dict) -> ft.Control:
        path = str(file.get("path", "") or file.get("title", ""))
        name = path.rsplit("/", 1)[-1]
        file_key = str(file.get("video_id", "") or "")
        state = store.states.get(file_key)
        present = _playable(store.states, file_key)
        audio = asmr.extension(name) in asmr.AUDIO_EXTENSIONS
        pictured = present and asmr.extension(name) in VIDEOS
        click = None
        if present and audio:
            click = lambda _e: play_work(shell, record, file_key)  # noqa: E731
        elif pictured:
            click = lambda _e: watch(shell, file_key)  # noqa: E731
        elif _readable(store.states, file_key) and opens(_shown(Node("", name))):
            click = lambda _e: look_at_file(shell, record, file_key)  # noqa: E731
        current = now.track_key == file_key
        return ft.ListTile(
            dense=True, content_padding=ft.Padding.symmetric(horizontal=Space.XS),
            leading=ft.Icon(AppIcon.NOW_PLAYING if current else _file_icon(name), size=Size.ICON_SM,
                            color=palette.primary if current else palette.on_surface_variant),
            title=ft.Text(name, style=text_style(TYPE.body, color=None if present else palette.on_surface_variant),
                          max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
            subtitle=ft.Text("/".join(path.split("/")[:-1]) + ("" if present else f"  ·  {state[0]}"),
                             style=text_style(TYPE.meta, color=palette.on_surface_variant)) if "/" in path or not present else None,
            trailing=watch_button(shell, file_key) if pictured else None,
            on_click=click,
        )

    buttons: list[ft.Control] = [
        ft.FilledButton(content=tr("Now playing", "正在播放", "再生中") if playing_here else tr("Play", "播放", "再生"),
                        icon=AppIcon.AUDIO if playing_here else AppIcon.PLAY,
                        disabled=not any(_playable(store.states, str(f.get("video_id", "") or ""))
                                         and asmr.extension(str(f.get("path", "") or "")) in asmr.AUDIO_EXTENSIONS
                                         for f in record.get(asmr_works.FILES) or ()),
                        on_click=lambda _e: (shell.audio.set_expanded(True) if playing_here else play_work(shell, record))),
        ft.OutlinedButton(content=tr("Work page", "作品页", "作品ページ"), icon=AppIcon.INFO,
                          on_click=lambda _e: shell.open(routes.route(routes.DETAIL, "video", video_id))),
    ]
    if folder and shell.caps.open_folder and not shell.caps.remote:
        from ..settings.common import open_folder

        buttons.append(ft.IconButton(icon=AppIcon.FOLDER, tooltip=tr("Open folder", "打开文件夹", "フォルダーを開く"),
                                     on_click=lambda _e: page.run_task(open_folder, folder)))
    buttons.append(ft.PopupMenuButton(icon=AppIcon.MORE, tooltip=library_text.manage_text(), items=[
        ft.PopupMenuItem(content=library_text.watched_texts(watched), icon=AppIcon.WATCHED,
                         on_click=lambda _e: page.run_task(toggle_watched, shell, [video_id], not watched)),
        ft.PopupMenuItem(content=library_text.remove_button(), icon=AppIcon.DELETE,
                         on_click=lambda _e: page.run_task(remove_records, shell, [video_id])),
    ]))
    files = list(record.get(asmr_works.FILES) or ())
    content = ft.Column(spacing=Space.MD, scroll=ft.ScrollMode.AUTO, expand=True, controls=[c for c in (
        ft.Container(width=width, content=Cover("video", video_id, str(info.get("cover", "") or ""), width,
                                                 str(record.get("thumbnail_path", "") or ""), aspect=4 / 3,
                                                 icon=AppIcon.AUDIO, radius=Radius.CARD)),
        ft.Text(str(record.get("title", "") or video_id), style=text_style(TYPE.section_title_compact), selectable=True),
        ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=buttons),
        ft.Text(str(record.get("quality", "") or ""), style=text_style(TYPE.label)),
        ft.Column(spacing=0, controls=[file_row(f) for f in files]),
        *[row for row in rows if row is not None],
        ft.Container(height=72) if now.work_key else None,  # room for the audio bar
    ) if c is not None])
    if not wide:
        return content
    return ft.Container(width=SIDE_PANEL, padding=Space.MD, border_radius=Radius.CARD, bgcolor=palette.card,
                        content=content)

