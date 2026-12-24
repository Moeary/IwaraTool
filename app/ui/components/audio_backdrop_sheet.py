"""The audio player's background sheet: which picture is behind the page, how blurred and how dimmed.

Two places to choose for: the work playing, and every work.  The work's own choice goes first.  The page behind
the sheet follows at once, so there is nothing to confirm.
"""
from __future__ import annotations

import flet as ft

from ...core import works
from ...core.backdrop_pictures import DEVICE_LIMIT
from ...core.backdrops import AUTO, COVER, DEFAULT, DEVICE, NONE, WORK, Backdrop
from ...core.image_size import EXTENSIONS, SYSTEM_EXTENSIONS
from ...i18n import tr
from ..icons import AppIcon
from ..services.dialogs import component_content
from ..services.notify import notice
from ..services.pickers import pick_file_data
from ..stores.app_state import subscribe, use_shell
from ..theme import palette_for, text_style
from ..tokens import DARK, TYPE, Size, Space
from . import lyrics_view


def background_name() -> str:
    return tr("Player background", "播放背景", "再生画面の背景")


def source_label(source: str) -> str:
    return {
        "": tr("Same as all works", "跟随所有作品", "全作品と同じ"),
        AUTO: tr("Automatic", "自动", "自動"),
        WORK: tr("A picture of this work…", "作品里的图片…", "作品の画像…"),
        COVER: tr("Cover", "封面", "表紙"),
        DEVICE: tr("From this device…", "本机图片…", "この端末の画像…"),
        NONE: tr("No picture", "不用图片", "画像なし"),
    }[source]


def shown_text(state) -> str:
    """What is behind the page now."""
    picture = state.picture
    if state.loading:
        return tr("Looking for the picture…", "正在载入图片…", "画像を読み込み中…")
    if picture.source == NONE:
        return tr("No picture", "不用图片", "画像なし")
    if picture.source == COVER:
        name = tr("the cover", "封面", "表紙")
    else:
        name = picture.name or (tr("a picture of this device", "本机图片", "この端末の画像") if picture.source == DEVICE
                                else tr("a picture of this work", "作品里的图片", "作品の画像"))
        name += f" · {picture.width} × {picture.height}"
    return tr(f"Showing {name}", f"正在显示：{name}", f"表示中：{name}")


async def pick_from_device(shell, everywhere: bool) -> None:
    backdrop = shell.audio.backdrop
    work_key = backdrop.state.work_key
    kinds = EXTENSIONS + (SYSTEM_EXTENSIONS if lyrics_view.available(shell.caps) else ())
    try:
        picked = await pick_file_data(background_name(), list(kinds), DEVICE_LIMIT, mobile=shell.caps.mobile,
                                      pictures=True, page=shell.page)
        if picked is None or not everywhere and backdrop.state.work_key != work_key:
            return  # cancelled, or another work plays by now: it was chosen for the one before
        await backdrop.use_device_picture(everywhere, picked[1])
    except (OSError, ValueError) as exc:
        notice(shell.page, "error", tr("Could not use the picture", "无法使用这张图片", "この画像は使えませんでした"), str(exc))


def pick_from_work(shell) -> None:
    """The work's pictures one at a time; the one looked at can be taken."""
    from ..pages.detail.asmr_pictures import PictureViewer

    state = shell.audio.backdrop.state
    shown, now = state.pictures, state.picture.file_id
    index = next((i for i, node in enumerate(shown) if node.file_id == now), 0)
    shell.page.pop_dialog()  # the sheet: the viewer takes its place
    PictureViewer(shell, works.site_of(state.work_key).parse(state.work_key)[0], shown, index).open()


@ft.component
def BackdropSheet():
    shell = use_shell()
    backdrop = shell.audio.backdrop
    state = backdrop.state
    subscribe(state)
    everywhere, set_everywhere = ft.use_state(False)
    palette = palette_for(shell.page)
    run = shell.page.run_task
    quiet = text_style(TYPE.meta, color=palette.on_surface_variant)
    chosen = backdrop.chosen(everywhere)

    def pick(source: str) -> None:
        if source == WORK:
            pick_from_work(shell)
        elif source == DEVICE:
            run(pick_from_device, shell, everywhere)
        else:
            run(backdrop.choose, everywhere, source)

    if everywhere:
        sources = [AUTO, COVER, DEVICE, NONE]
        now = chosen.source or AUTO
        hint = tr("For every work without a choice of its own.", "用于没有单独设置的所有作品。", "個別に設定していない全作品に使います。")
    else:
        sources = ["", AUTO, *([WORK] if state.pictures else []), COVER, DEVICE, NONE]
        now = chosen.source
        hint = tr("For this work only, before what is set for all works.", "只用于这部作品，优先于“所有作品”的设置。",
                  "この作品だけに使い、「全作品」の設定より優先します。")
    if now == AUTO:
        hint += tr(" Automatic: its picture with the most pixels, else the cover.", "自动：作品里分辨率最高的图片，没有图片时用封面。",
                   "自動：作品内で最も解像度の高い画像、なければ表紙。")

    def level(label: str, name: str) -> ft.Control:
        value = getattr(chosen, name) if everywhere else getattr(state, name)
        if value < 0:  # nothing chosen
            value = backdrop.dim(palette is DARK, value) if name == "dim" else DEFAULT.blur

        def change(event, keep: bool) -> None:
            run(backdrop.set_level, everywhere, keep=keep, **{name: float(event.control.value or 0)})

        return ft.Row(spacing=Space.SM, controls=[
            ft.Text(label, style=text_style(TYPE.label), width=56),
            ft.Slider(min=0, max=100, value=value, expand=True,
                      padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.MD),
                      inactive_color=ft.Colors.with_opacity(0.2, palette.on_surface),
                      on_change=lambda e: change(e, False), on_change_end=lambda e: change(e, True)),
            ft.Text(f"{value}%", style=quiet, width=40, text_align=ft.TextAlign.END)])

    own = state.own != Backdrop()
    return ft.Column(tight=True, spacing=Space.SM, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, controls=[
        ft.Row(controls=[
            ft.Text(background_name(), style=text_style(TYPE.section_title_compact), expand=True),
            ft.TextButton(content=tr("Reset", "恢复默认", "元に戻す"), icon=AppIcon.UNDO, disabled=chosen == Backdrop(),
                          on_click=lambda _e: run(backdrop.reset, everywhere))]),
        ft.SegmentedButton(
            selected=["all" if everywhere else "work"], show_selected_icon=False,
            segments=[ft.Segment(value="work", label=tr("This work", "这部作品", "この作品")),
                      ft.Segment(value="all", label=tr("All works", "所有作品", "全作品"))],
            on_change=lambda e: set_everywhere("all" in (e.control.selected or []))),
        ft.Text(hint, style=quiet),
        ft.Row(wrap=True, spacing=Space.SM, run_spacing=Space.SM, controls=[
            ft.Chip(label=source_label(source), selected=source == now, show_checkmark=False,
                    on_select=lambda _e, source=source: pick(source)) for source in sources]),
        ft.Text(shown_text(state), style=quiet, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
        level(tr("Blur", "模糊", "ぼかし"), "blur"),
        level(tr("Dim", "压暗", "暗さ") if palette is DARK else tr("Fade", "淡化", "淡さ"), "dim"),
        *([ft.Row(spacing=Space.SM, controls=[
            ft.Text(tr("This work has a choice of its own, shown first.", "这部作品有单独的设置，会优先显示。",
                       "この作品には個別の設定があり、そちらを優先します。"), style=quiet, expand=True),
            ft.TextButton(content=tr("Remove it", "清除单独设置", "個別設定を消す"),
                          on_click=lambda _e: run(backdrop.reset, False))])] if everywhere and own else []),
    ])


def open_backdrop(shell) -> None:
    shell.page.show_dialog(ft.BottomSheet(
        show_drag_handle=True, scrollable=True, barrier_color=ft.Colors.with_opacity(0.12, ft.Colors.BLACK),
        content=ft.Container(width=Size.DIALOG_MAX_WIDTH,
                             padding=ft.Padding.only(left=Space.LG, right=Space.LG, bottom=Space.LG),
                             content=component_content(BackdropSheet))))
