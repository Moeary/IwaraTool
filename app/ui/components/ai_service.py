"""Setting up the AI service that translates: its address, a key, and the model picked from the service's own list."""
from __future__ import annotations

from collections.abc import Callable

import flet as ft

from ...core.openai_api import OPENAI, REFUSED, ServiceError, server_of
from ...i18n import tr
from ..icons import AppIcon
from ..services.dialogs import confirm
from ..services.notify import notice
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space

MANY = 40  # models: from here on the list is searched by typing
MENU_HEIGHT = 320


def translation_name() -> str:
    return tr("Translate subtitles", "翻译字幕", "字幕を翻訳")


def service_name() -> str:
    return tr("Translation service", "翻译服务", "翻訳サービス")


def set_up_label() -> str:
    return tr("Set up a service…", "设置翻译服务…", "サービスを設定…")


def service_text(ai) -> str:
    """Which model translates, and where."""
    return f"{ai.state.model} · {ai.state.address.partition('://')[2].partition('/')[0]}"


def transport_text() -> str:
    return tr("To enter a key, open this page over HTTPS or on the server itself: it would travel unprotected otherwise.",
              "请通过 HTTPS 或在服务器本机打开本页再填写密钥，否则密钥会以明文传输。",
              "キーを入力するには、HTTPS かサーバー本体でこのページを開いてください。そのままでは暗号化されずに送られます。")


def explanation() -> str:
    """What the listener should know before entering a key."""
    return tr("OpenAI, or any other service with its Responses API and tool calls. When you press Translate, the text of "
              "the subtitle and the language you want are sent there: no title, work number, account or history. The "
              "service's prices and rules apply.",
              "OpenAI 或其他支持 Responses API 和工具调用的服务都可以用。点「翻译」时，字幕文字和目标语言会发到这个服务，"
              "不含标题、作品编号、账号或播放记录。费用和使用规则以该服务为准。",
              "OpenAI のほか、Responses API とツール呼び出しに対応したサービスを使えます。「翻訳」を押すと、字幕の文字と訳す言語が"
              "そのサービスに送られます。タイトル・作品番号・アカウント・履歴は送りません。料金と規約はそのサービスのものです。")


def open_service(shell, then: Callable[[], None] | None = None) -> None:
    """Take an address and a key, list the models, and try the one picked; ``then`` runs once it works."""
    ai, page = shell.audio.translation.ai, shell.page
    if not ai.offered:
        notice(page, "warning", transport_text())
        return
    palette = palette_for(page)
    quiet = text_style(TYPE.meta, color=palette.on_surface_variant)
    address = ft.TextField(label=tr("Address", "接口地址", "アドレス"), value=ai.state.address or OPENAI,
                           keyboard_type=ft.KeyboardType.URL, enable_suggestions=False, autocorrect=False)
    insecure = ft.Text(tr("Over plain http the key and the text cross the network unencrypted; use https outside your home "
                          "network.",
                          "使用 http 时密钥和字幕以明文经过网络；在家庭网络之外请使用 https。",
                          "http ではキーも字幕も暗号化されずに送られます。家庭内ネットワークの外では https を使ってください。"),
                       style=text_style(TYPE.meta, color=palette.warning.fg), visible=False)
    key = ft.TextField(label=tr("API key", "API 密钥", "API キー"), password=True, enable_suggestions=False, autocorrect=False,
                       helper=tr("Leave it empty to go on with the one entered before", "留空则继续使用已填写的密钥",
                                 "空のままなら入力済みのキーを使います") if ai.has_key and not ai.keyless else tr(
                           "Can stay empty when the service asks for none", "服务不需要密钥时可以留空",
                           "キーが不要なサービスなら空のままで構いません"))
    load = ft.OutlinedButton(content=tr("List the models", "读取模型列表", "モデル一覧を取得"), icon=AppIcon.REFRESH)
    listed = ft.Dropdown(label=tr("Model", "模型", "モデル"), expand=True, menu_height=MENU_HEIGHT)
    listed_row = ft.Row(visible=False, controls=[listed])  # (over the whole width)
    typed = ft.TextField(label=tr("Name of the model", "模型名称", "モデル名"), value=ai.state.model, visible=False,
                         enable_suggestions=False, autocorrect=False)
    # Kept from the start; when changing only the model, as it is.
    keep = ft.Checkbox(value=ai.state.kept or not ai.has_key, visible=ai.can_keep, label=tr(
        "Keep the key on this device, in the system's secure storage", "把密钥保存在本机的系统安全存储中",
        "キーをこの端末の安全なストレージに保存"))
    unkept = ft.Text(tr("The key is not saved: it is forgotten when this window closes.", "密钥不会保存，关闭此窗口后需要重新填写。",
                        "キーは保存されません。このウィンドウを閉じると消えます。"), style=quiet, visible=not ai.can_keep)
    status = ft.Text("", visible=False, style=text_style(TYPE.meta, color=palette.danger.fg))
    progress = ft.ProgressBar(visible=False)
    submit = ft.FilledButton(content=tr("Try and use", "验证并启用", "確認して使う"), disabled=True)
    cancel = ft.TextButton(content=tr("Cancel", "取消", "キャンセル"))
    key_at = ""  # the server the key in the field was sent to

    def chosen() -> str:
        if typed.visible:
            return (typed.value or "").strip()
        return ((listed.text if listed.editable else listed.value) or "").strip() if listed_row.visible else ""

    def show(*, busy: bool, problem: str = "") -> None:
        progress.visible = busy
        for control in (address, key, load, listed, typed, keep):
            control.disabled = busy
        submit.disabled = busy or not (listed_row.visible or typed.visible)
        status.value, status.visible = problem, bool(problem)
        insecure.visible = (address.value or "").strip().lower().startswith("http://")
        dialog.update()

    def close(_e=None) -> None:
        key.value = ""
        dialog.open = False
        dialog.update()

    def key_changed(_e) -> None:
        """The list was the other one's."""
        nonlocal key_at
        key_at = ""
        listed_row.visible = typed.visible = False
        show(busy=False)

    def address_changed(_e) -> None:
        """The same; and a key that went to one server goes to no other."""
        elsewhere = bool(key_at and server_of(address.value) != key_at)
        if elsewhere:
            key.value = ""
        listed_row.visible = typed.visible = False
        show(busy=False, problem=tr("This is another server: enter the key for it.", "服务器已更换，请填写它的密钥。",
                                    "別のサーバーになりました。そのキーを入力してください。") if elsewhere else "")

    async def list_models(_e=None) -> None:
        nonlocal key_at
        if progress.visible or not dialog.open:
            return
        key_at = server_of(address.value) if key.value else ""
        before = chosen() or ai.state.model
        listed_row.visible = typed.visible = False
        show(busy=True)
        try:
            names = await ai.models(address.value or "", key.value or "")
        except ServiceError as error:
            if dialog.open:
                typed.visible = error.kind == REFUSED
                show(busy=False, problem=str(error) + (tr(
                    " If the key only lacks the right to list the models, enter the name of one.",
                    "如果只是这个密钥无权读取列表，可以手动填写模型名称。",
                    "キーに一覧を取得する権限がないだけなら、モデル名を入力してください。") if typed.visible else ""))
            return
        if not dialog.open:
            return
        listed.options = [ft.DropdownOption(key=name, text=name) for name in names]
        listed.value = before if before in names else None
        listed.text = listed.value or ""  # (what it showed is kept apart from its value)
        listed.editable = listed.enable_filter = len(names) > MANY
        listed_row.visible, typed.visible = bool(names), not names
        show(busy=False, problem="" if names else tr(
            "This service lists no models. If its address is right (it usually ends in /v1), enter the model's name.",
            "这个服务没有提供模型列表。如果地址无误（通常以 /v1 结尾），请手动填写模型名称。",
            "このサービスにはモデル一覧がありません。アドレスが正しければ（通常は /v1 で終わります）、モデル名を入力してください。"))

    async def use(_e) -> None:
        if progress.visible or not dialog.open:
            return
        model = chosen()
        if not model:
            show(busy=False, problem=tr("Pick a model first.", "请先选择模型。", "先にモデルを選んでください。"))
            return
        show(busy=True)
        try:
            taken = await ai.use(address.value or "", key.value or "", model, keep=bool(keep.value),
                                 still=lambda: dialog.open)
        except ServiceError as error:
            if dialog.open:
                show(busy=False, problem=str(error))
            return
        if taken:
            close()
            if then is not None:
                then()
            else:
                notice(page, "success", tr("The service works", "翻译服务可用", "サービスを確認しました"), service_text(ai))

    def answered(_e) -> None:
        """A model is there now: what was wrong before needs no showing."""
        if status.visible:
            show(busy=False)

    address.on_change, key.on_change = address_changed, key_changed
    listed.on_select = typed.on_change = answered
    load.on_click = address.on_submit = key.on_submit = list_models
    submit.on_click = typed.on_submit = use
    cancel.on_click = close
    dialog = ft.AlertDialog(
        modal=True, scrollable=True, on_dismiss=lambda _e: setattr(key, "value", ""), actions=[cancel, submit],
        title=ft.Text(service_name(), style=text_style(TYPE.section_title_compact)),
        content=ft.Container(width=Size.DIALOG_MAX_WIDTH, content=ft.Column(tight=True, spacing=Space.MD, controls=[
            ft.Text(explanation(), style=quiet), address, insecure, key, load, listed_row, typed, keep, unkept, status, progress])))
    page.show_dialog(dialog)
    if ai.has_key and ai.state.address:
        page.run_task(list_models)


async def remove_service(shell) -> None:
    if await confirm(shell.page, tr("Remove the translation service?", "移除翻译服务？", "翻訳サービスを削除しますか？"),
                     tr("The app forgets its address and key. The key itself stays valid until you delete it at the service. "
                        "Translations made so far are kept.",
                        "应用会忘记它的地址和密钥。密钥本身仍然有效，直到你在该服务处删除。已有的译文会保留。",
                        "アプリからアドレスとキーを消します。キー自体は、サービス側で削除するまで有効です。これまでの翻訳は残ります。"),
                     confirm_label=tr("Remove", "移除", "削除")):
        await shell.audio.translation.ai.remove()
