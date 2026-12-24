"""Settings → Browsing → Subtitle translation: the listener's API key, language and model, and what is saved."""
from __future__ import annotations

import flet as ft

from ....core.translation import LANGUAGES, MODELS
from ....i18n import tr
from ...components.translation_key import key_name, open_key, remove_key, transport_text, usual_price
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
    state, key = translation.state, translation.key
    subscribe(state)
    subscribe(key.state)
    tick, refresh = use_refresh()
    saved, set_saved = ft.use_state(0)
    compact = is_compact(shell)

    async def count() -> None:
        set_saved(await translation.kept())

    ft.use_effect(lambda: page.run_task(count), [tick, state.running])

    async def clear() -> None:
        if await confirm(page, tr("Delete every translation?", "删除全部译文？", "すべての翻訳を削除しますか？"),
                         tr("Making them again costs as much again.", "重新翻译会再次产生费用。",
                            "もう一度翻訳すると、また料金がかかります。"),
                         confirm_label=tr("Delete", "删除", "削除"), danger=True):
            await translation.clear()
            refresh()

    if key.ready:
        status = tr("Set up", "已设置", "設定済み") if key.state.kept and key.can_keep else tr(
            "Set up until this window closes", "已设置，关闭窗口后失效", "設定済み（ウィンドウを閉じるまで）")
        actions = [ft.OutlinedButton(content=tr("Change…", "更换…", "変更…"), icon=AppIcon.KEY, on_click=lambda _e: open_key(shell)),
                   ft.TextButton(content=tr("Remove…", "移除…", "削除…"), icon=AppIcon.DELETE,
                                 on_click=lambda _e: page.run_task(remove_key, shell))]
    else:
        status = tr("Not set up: nothing is sent", "未设置，不会发送任何内容", "未設定（何も送信しません）")
        actions = [ft.FilledButton(content=tr("What it does and set-up…", "了解详情并设置…", "詳細と設定…"), icon=AppIcon.KEY,
                                   disabled=not key.offered, on_click=lambda _e: open_key(shell))]
    model = translation.model
    price = usual_price(model)
    rows = [
        row(page, key_name(), buttons(*actions), help=status, compact=True),
        None if key.offered else hint(page, transport_text(), danger=True),
        hint(page, key.state.error, danger=True) if key.state.error else None,
    ]
    rows += [
        row(page, tr("Translate into", "译为", "訳す言語"),
            dropdown(translation.language.key, [(item.key, item.name) for item in LANGUAGES], translation.set_language,
                     disabled=state.running), compact=compact),
        row(page, tr("Model", "模型", "モデル"),
            dropdown(model.id, [(item.id, item.name) for item in MODELS], translation.set_model, disabled=state.running),
            help=tr(f"About {price} for a thousand lines.", f"每 1000 行约 {price}。", f"1000 行あたり約 {price}。"),
            compact=compact),
    ] if key.ready else []
    if saved:
        rows.append(row(
            page, tr("Saved translations", "已保存的译文", "保存した翻訳"),
            buttons(ft.OutlinedButton(content=tr("Delete all…", "全部删除…", "すべて削除…"), icon=AppIcon.DELETE,
                                      disabled=state.running, on_click=lambda _e: page.run_task(clear))),
            help=tr(f"{saved} subtitles. They show again at no cost.", f"共 {saved} 份字幕，再次播放时直接显示，不再收费。",
                    f"{saved} 件の字幕。次からは料金なしで表示されます。"), compact=True))
    return card(page, tr("Subtitle translation", "字幕翻译", "字幕の翻訳"), rows, description=tr(
        "Claude translates the subtitles of audio works, with an API key of your own.",
        "由 Claude 翻译音声作品的字幕，使用你自己的 API 密钥。", "音声作品の字幕を、自分の API キーで Claude が翻訳します。"))
