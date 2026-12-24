"""Settings → Browsing → Subtitle translation: the service that translates, the language, and what is saved."""
from __future__ import annotations

import flet as ft

from ....core.translation import LANGUAGES
from ....i18n import tr
from ...components.ai_service import (open_service, remove_service, service_name, service_text, set_up_label,
                                      transport_text)
from ...icons import AppIcon
from ...services.dialogs import confirm
from ...stores.app_state import subscribe, use_shell
from .common import is_compact
from .rows import buttons, card, dropdown, hint, row, use_refresh


@ft.component
def TranslationCard():
    shell = use_shell()
    page = shell.page
    translation = shell.audio.translation
    state, ai = translation.state, translation.ai
    subscribe(state)
    subscribe(ai.state)
    tick, refresh = use_refresh()
    saved, set_saved = ft.use_state(0)
    compact = is_compact(shell)

    async def count() -> None:
        set_saved(await translation.kept())

    ft.use_effect(lambda: page.run_task(count), [tick, state.running])

    async def clear() -> None:
        if await confirm(page, tr("Delete every translation?", "删除全部译文？", "すべての翻訳を削除しますか？"),
                         tr("Making them again asks the service again, which may cost again.",
                            "重新翻译会再次请求翻译服务，可能再次产生费用。",
                            "もう一度翻訳するとサービスに再度送信され、料金がかかることがあります。"),
                         confirm_label=tr("Delete", "删除", "削除"), danger=True):
            await translation.clear()
            refresh()

    def set_up(label: str, *, first: bool) -> ft.Control:
        kind = ft.FilledButton if first else ft.OutlinedButton
        return kind(content=label, icon=AppIcon.KEY, disabled=not ai.offered or state.running,
                    on_click=lambda _e: open_service(shell))

    if ai.ready:
        status = service_text(ai) + ("" if ai.keyless or ai.state.kept and ai.can_keep else tr(
            " · until this window closes", " · 关闭窗口后需要重新填写密钥", " · ウィンドウを閉じるまで"))
        actions = [set_up(tr("Change…", "更换…", "変更…"), first=False),
                   ft.TextButton(content=tr("Remove…", "移除…", "削除…"), icon=AppIcon.DELETE, disabled=state.running,
                                 on_click=lambda _e: page.run_task(remove_service, shell))]
    else:
        status = tr("Not set up: nothing is sent", "未设置，不会发送任何内容", "未設定（何も送信しません）")
        actions = [set_up(set_up_label(), first=True)]
    rows = [
        row(page, service_name(), buttons(*actions), help=status, compact=True),
        None if ai.offered else hint(page, transport_text(), danger=True),
        hint(page, ai.state.error, danger=True) if ai.state.error else None,
        row(page, tr("Translate into", "译为", "訳す言語"),
            dropdown(translation.language.key, [(item.key, item.name) for item in LANGUAGES], translation.set_language,
                     disabled=state.running), compact=compact) if ai.ready else None,
    ]
    if saved:
        rows.append(row(
            page, tr("Saved translations", "已保存的译文", "保存した翻訳"),
            buttons(ft.OutlinedButton(content=tr("Delete all…", "全部删除…", "すべて削除…"), icon=AppIcon.DELETE,
                                      disabled=state.running, on_click=lambda _e: page.run_task(clear))),
            help=tr(f"{saved} subtitles. They show again without asking the service.",
                    f"共 {saved} 份字幕，再次播放时直接显示，不再请求服务。",
                    f"{saved} 件の字幕。次からはサービスに送らずに表示されます。"), compact=True))
    return card(page, tr("Subtitle translation", "字幕翻译", "字幕の翻訳"), rows, description=tr(
        "An AI service of your choice translates the subtitles of audio works: OpenAI, or any other with its Responses API.",
        "由你选择的 AI 服务翻译音声作品的字幕：OpenAI，或其他支持 Responses API 的服务。",
        "音声作品の字幕を、選んだ AI サービス（OpenAI または Responses API に対応したもの）が翻訳します。"))
