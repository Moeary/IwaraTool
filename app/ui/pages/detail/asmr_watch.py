"""A work's video file with its picture: ``/detail/video/<the file's key>/watch``.

The audio player plays such a file (an animated cover, a filmed session) for its sound.  Here the video
page's player shows it, from the second the audio queue is at, which goes on from there afterwards.  The
play history keeps the work, at this track; a video that is none of the audio player's tracks has its resume
point only.  A downloaded work needs no site.
"""
from __future__ import annotations

import flet as ft

from ....core import works
from ....core.asmr.models import Node, Work, files
from ....core.asmr.playback import queue
from ....i18n import tr
from ....presentation import asmr as text
from ....presentation.history import asmr_works
from ....presentation.media.detail_metrics import CONTENT_MAX_WIDTH, video_stage_width
from ... import routes
from ...components.page_frame import PageFrame
from ...components.player import InlinePlayer
from ...icons import AppIcon
from ...stores.app_state import subscribe, use_shell
from ...tokens import Size, Space

EXTENSIONS = ("mp4", "webm", "mkv", "mov", "m4v", "avi", "wmv")


def has_picture(node: Node) -> bool:
    return not node.is_folder and node.ext in EXTENSIONS


def watch(shell, key: str) -> None:
    shell.open(routes.route(routes.DETAIL, "video", key, "watch"))


def watch_button(shell, key: str) -> ft.Control:
    return ft.IconButton(icon=AppIcon.VIDEO, icon_size=Size.ICON, tooltip=tr("Watch the picture", "看画面", "映像を見る"),
                         style=ft.ButtonStyle(padding=0), width=Size.ICON + Space.SM, height=Size.ICON + Space.SM,
                         on_click=lambda _e: watch(shell, key))


def _middle(content: ft.Control) -> ft.Control:
    return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=content)


def _said(words: str) -> ft.Control:
    return _middle(ft.Text(words, text_align=ft.TextAlign.CENTER))


def downloaded(shell, key: str) -> tuple[Work, tuple[Node, ...]] | None:
    """The work as the library has it, when the file is among its downloads."""
    record = shell.library.record(works.work_of(key))
    if record is None or not record.get(asmr_works.FILES):
        return None
    states = shell.library.states
    work, nodes = asmr_works.work_and_nodes(
        record, lambda file: not (state := states.get(file)) or state[1] == "remote" or bool(state[3]))
    return (work, nodes) if any(node.key(work.work_id) == key for node in nodes) else None


def part_of(work: Work, nodes: tuple[Node, ...], node: Node) -> tuple[str, str, int, int] | None:
    """The file as the play history knows a work's track: as when the audio player is started on it.
    None: the audio player does not play it, and could not continue there."""
    key = node.key(work.work_id)
    tracks, _start = queue(work.work_id, nodes, node)
    index = next((i for i, track in enumerate(tracks) if track.key == key), -1)
    return (key, tracks[index].name, index, len(tracks)) if index >= 0 else None


@ft.component
def _Stage(work: Work, nodes: tuple[Node, ...], first: str):
    shell = use_shell()
    view = shell.state.layout
    key, set_key = ft.use_state(first)
    ready = ft.use_ref("")  # the file the player was told about
    reached = ft.use_ref(dict)  # where each file was left (ms): the effect below ends once the next one is shown
    shown = [node for node in files(nodes) if has_picture(node)]
    index = next((i for i, node in enumerate(shown) if node.key(work.work_id) == key), 0)
    node = shown[index]
    audio = shell.audio

    def left():
        def leave() -> None:
            track = audio.track
            if reached.current.get(key) and track is not None and track.key == key:
                shell.page.run_task(audio.seek_to, reached.current[key])

        return leave

    ft.use_effect(left, [key])
    if work.adult and shell.state.rating == "general":
        return _said(text.hidden_text())
    if ready.current != key:  # before the player below looks either of them up
        ready.current = key
        shell.play_history.as_part(key, work.key, part_of(work, nodes, node))
        track = audio.track
        if track is not None and track.key == key and (at := reached.current.get(key) or audio.state.position):
            shell.handoff_positions[key] = at

    def go(step: int):
        return (lambda: set_key(shown[index + step].key(work.work_id))) if 0 <= index + step < len(shown) else None

    def reach(position_ms: int) -> None:
        reached.current[key] = position_ms

    before, after = go(-1), go(1)
    width = video_stage_width(view.body_width(CONTENT_MAX_WIDTH), view.usable_height)
    others = [ft.Row(alignment=ft.MainAxisAlignment.CENTER, controls=[
        ft.IconButton(icon=AppIcon.SKIP_PREVIOUS, tooltip=tr("Previous", "上一个", "前へ"), disabled=before is None,
                      on_click=lambda _e: before()),
        ft.Text(f"{index + 1} / {len(shown)}"),
        ft.IconButton(icon=AppIcon.SKIP_NEXT, tooltip=tr("Next", "下一个", "次へ"), disabled=after is None,
                      on_click=lambda _e: after()),
    ])] if len(shown) > 1 else []
    return ft.ListView(expand=True, padding=ft.Padding.only(bottom=Space.XL + 72), controls=[ft.Column(
        spacing=Space.MD, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            InlinePlayer(key, work.title, "", width, author=work.circle.name if work.circle else "", cover=work.cover,
                         media_line=node.title, on_position=reach, on_previous=before, on_next=after, key=f"player:{key}"),
            ft.Text(node.title, text_align=ft.TextAlign.CENTER),
            *others])])


@ft.component
def _Online(key: str):
    shell = use_shell()
    model = shell.works.model(key)
    state = model.state
    subscribe(state)

    async def start() -> None:
        await model.start(shell.details.previews.get(model.key))

    ft.use_effect(start, [model.work_id])
    if state.work is not None and any(node.key(model.work_id) == key and has_picture(node) for node in model.files()):
        return _Stage(state.work, state.nodes, key)
    if state.loading or state.tree_loading:
        return _middle(ft.ProgressRing())
    return _said(state.error or state.tree_error or tr("The work no longer has this file.", "作品里已没有这个文件。",
                                                       "作品にこのファイルはもうありません。"))


@ft.component
def WatchPage(key: str):
    shell = use_shell()
    saved, _ = ft.use_state(lambda: downloaded(shell, key))  # as it was when the page opened: the player stays
    site = works.site_of(key)
    if saved is not None:
        body = _Stage(*saved, key)
    elif not site.enabled():
        body = _said(site.disabled_message())
    else:
        body = _Online(key)
    return PageFrame(title=tr("Video", "视频", "動画"), body=body, max_width=CONTENT_MAX_WIDTH,
                     compact_header=shell.state.layout.is_mobile)
