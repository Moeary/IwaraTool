"""The audio player's translation sheet: into which language, how much, by which service, and which text shows."""
from __future__ import annotations

import flet as ft

from ...core.translation import LANGUAGES, lines
from ...i18n import tr
from ..icons import AppIcon
from ..services.dialogs import component_content, confirm
from ..stores.app_state import subscribe, use_shell
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space
from .ai_service import open_service, service_text, set_up_label, translation_name

RING = 34  # around the button while a translation is made


def view_name(view: str) -> str:
    return {lines.TRANSLATED: tr("Translation", "译文", "翻訳"), lines.BOTH: tr("Both", "双语", "両方"),
            lines.ORIGINAL: tr("Original", "原文", "原文")}[view]


def ahead_text(state) -> str:
    """What a start would send."""
    if state.counting:
        return tr("Counting the lines…", "正在统计行数…", "行数を確認中…")
    if not state.ahead:
        return tr("Nothing is left to translate.", "没有需要翻译的内容。", "翻訳する行はありません。")
    if state.whole:
        return tr(f"{state.ahead} lines in {state.subtitles} subtitles", f"{state.subtitles} 份字幕，共 {state.ahead} 行",
                  f"{state.subtitles} 件の字幕、{state.ahead} 行")
    return tr(f"{state.ahead} lines to translate", f"待翻译 {state.ahead} 行", f"翻訳する行：{state.ahead}")


def found_text(state, language) -> str:
    """How much of the subtitle shown is translated."""
    if state.found < state.words:
        return tr(f"{state.found} of {state.words} lines are translated into {language.name}.",
                  f"{state.words} 行中已有 {state.found} 行译为{language.name}。",
                  f"{state.words} 行のうち {state.found} 行を{language.name}に翻訳済みです。")
    return tr(f"Translated into {language.name} by {state.made_by}.", f"已由 {state.made_by} 译为{language.name}。",
              f"{state.made_by} が{language.name}に翻訳しました。")


def running_text(state) -> str:
    if state.stopping:
        return tr("Stopping…", "正在停止…", "停止しています…")
    if not state.total:
        return tr("Starting…", "正在开始…", "開始しています…")
    return tr(f"{state.done} of {state.total} lines", f"已译 {state.done} / {state.total} 行", f"{state.done} / {state.total} 行")


@ft.component
def TranslationSheet():
    shell = use_shell()
    session = shell.audio
    translation = session.translation
    state, ai = translation.state, translation.ai
    subscribe(state)
    subscribe(ai.state)
    palette = palette_for(shell.page)
    run = shell.page.run_task
    quiet = text_style(TYPE.meta, color=palette.on_surface_variant)
    ready, language = ai.ready, translation.language
    tracks = len(session.state.tracks)

    def count_again() -> None:
        if ready and not state.running:
            run(translation.count)

    ft.use_effect(count_again, [ready, state.running, language.key, state.whole, state.words, state.found])

    def set_up() -> None:
        shell.page.pop_dialog()
        open_service(shell, lambda: open_translation(shell))

    async def forget() -> None:
        if await confirm(shell.page, tr("Delete this translation?", "删除这份译文？", "この翻訳を削除しますか？"),
                         tr("Making it again asks the service again, which may cost again.",
                            "重新翻译会再次请求翻译服务，可能再次产生费用。",
                            "もう一度翻訳するとサービスに再度送信され、料金がかかることがあります。"),
                         confirm_label=tr("Delete", "删除", "削除"), danger=True):
            await translation.drop()

    rows: list[ft.Control] = [ft.Text(translation_name(), style=text_style(TYPE.section_title_compact))]
    if state.found:
        rows.append(ft.SegmentedButton(
            selected=[state.view], show_selected_icon=False,
            segments=[ft.Segment(value=view, label=view_name(view)) for view in lines.VIEWS],
            on_change=lambda e: translation.set_view((list(e.control.selected or []) or [state.view])[0])))
        rows.append(ft.Text(found_text(state, language), style=quiet))
    if not ready:
        rows += [
            ft.Text(tr("An AI service of your choice can translate the lines, with your own key for it. No line is sent "
                       "before you press Translate.",
                       "设置一个 AI 服务（使用你自己的密钥）后，就能翻译这些字幕。点「翻译」之前不会发送任何字幕。",
                       "AI サービスを自分のキーで設定すると、この字幕を翻訳できます。「翻訳」を押すまで字幕は送信しません。"),
                    style=text_style(TYPE.body)),
            *([ft.Text(ai.state.error, style=text_style(TYPE.meta, color=palette.danger.fg))] if ai.state.error else []),
            ft.FilledButton(content=set_up_label(), icon=AppIcon.KEY, on_click=lambda _e: set_up())]
    else:
        rows.append(ft.Row(controls=[ft.Dropdown(
            label=tr("Into", "译为", "訳す言語"), value=language.key, expand=True, dense=True, disabled=state.running,
            options=[ft.DropdownOption(key=item.key, text=item.name) for item in LANGUAGES],
            on_select=lambda e: translation.set_language(str(e.control.value or "")))]))
        rows.append(ft.Row(spacing=Space.SM, controls=[
            ft.Text(service_text(ai), style=quiet, expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ft.TextButton(content=tr("Change…", "更换…", "変更…"), disabled=state.running, on_click=lambda _e: set_up())]))
        if tracks > 1:
            rows.append(ft.SegmentedButton(
                selected=["all" if state.whole else "one"], show_selected_icon=False, disabled=state.running,
                segments=[ft.Segment(value="one", label=tr("This track", "这条音轨", "このトラック")),
                          ft.Segment(value="all", label=tr(f"All {tracks} tracks", f"全部 {tracks} 条", f"全 {tracks} トラック"))],
                on_change=lambda e: translation.set_whole("all" in (e.control.selected or []))))
        if not state.found and translation.already_there():
            rows.append(ft.Text(tr("These lines seem to be in this language already.", "这份字幕似乎已经是该语言。",
                                   "この字幕はすでにこの言語のようです。"), style=quiet))
        if state.running:
            rows += [
                ft.ProgressBar(value=state.done / state.total if state.done and state.total else None),
                ft.Text(" · ".join(filter(None, (running_text(state), state.name))), style=quiet, max_lines=2,
                        overflow=ft.TextOverflow.ELLIPSIS),
                ft.OutlinedButton(content=tr("Stop", "停止", "停止"), icon=AppIcon.STOP, disabled=state.stopping,
                                  on_click=lambda _e: translation.stop())]
        else:
            if state.report:
                rows.append(ft.Text(state.report, style=text_style(
                    TYPE.body, color=palette.danger.fg if state.failed else palette.on_surface)))
            if state.counting or state.ahead or not (state.report or state.found):
                rows.append(ft.Text(ahead_text(state), style=text_style(TYPE.label)))
            if state.counting or state.ahead:
                rows.append(ft.FilledButton(
                    content=tr("Translate the rest", "继续翻译", "残りを翻訳") if state.found and not state.whole
                    else tr("Translate", "翻译", "翻訳"),
                    icon=AppIcon.TRANSLATE, disabled=state.counting, on_click=lambda _e: run(translation.start)))
    if state.found and not state.running:
        rows.append(ft.TextButton(content=tr("Delete this translation…", "删除这份译文…", "この翻訳を削除…"), icon=AppIcon.DELETE,
                                  on_click=lambda _e: run(forget)))
    return ft.Column(tight=True, spacing=Space.MD, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, controls=rows)


@ft.component
def TranslationButton(color):
    """In the corner of the lines, once a service is set up: how far a translation is, and the way to the sheet."""
    shell = use_shell()
    translation = shell.audio.translation
    state = translation.state
    subscribe(state)
    subscribe(translation.ai.state)
    if not in_use(shell):
        return ft.Container(width=0, height=0)
    shown = bool(state.found) and state.view != lines.ORIGINAL
    button = ft.IconButton(icon=AppIcon.TRANSLATE, icon_color=palette_for(shell.page).primary if shown else color,
                           tooltip=running_text(state) if state.running else translation_name(),
                           on_click=lambda _e: open_translation(shell))
    if not state.running:
        return button
    ring = ft.ProgressRing(width=RING, height=RING, stroke_width=2,
                           value=state.done / state.total if state.done and state.total else None)
    return ft.Stack(alignment=ft.Alignment.CENTER, controls=[ring, button])


def in_use(shell) -> bool:
    """Someone set the translation up, or these lines have one: its ways in show beside the others."""
    translation = shell.audio.translation
    return translation.ai.ready or bool(translation.state.found) or translation.state.running


def offered(shell) -> bool:
    """The subtitle sheet names it (also to someone who has not set it up)."""
    return bool(shell.audio.state.lyrics) and (shell.audio.translation.ai.offered or in_use(shell))


def open_translation(shell) -> None:
    shell.page.show_dialog(ft.BottomSheet(
        show_drag_handle=True, scrollable=True,
        content=ft.Container(width=Size.DIALOG_MAX_WIDTH,
                             padding=ft.Padding.only(left=Space.LG, right=Space.LG, bottom=Space.LG),
                             content=component_content(TranslationSheet))))
