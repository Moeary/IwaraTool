"""Setting up the subtitle translation: what leaves the device, who gets it, what it costs, and the key for it."""
from __future__ import annotations

from collections.abc import Callable

import flet as ft

from ...core.translation import MODELS, Model, lines
from ...i18n import tr
from ..icons import AppIcon
from ..services.dialogs import confirm
from ..services.notify import notice
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space

KEYS_PAGE = "https://platform.claude.com/keys/api-keys"
REGIONS_PAGE = "https://www.anthropic.com/supported-countries"
SAMPLE = ("あ" * 16,) * 1000  # a thousand lines of the usual length


def translation_name() -> str:
    return tr("Translate subtitles", "翻译字幕", "字幕を翻訳")


def key_name() -> str:
    return tr("Claude API key", "Claude API 密钥", "Claude API キー")


def money(dollars: float) -> str:
    """A rough or a running amount: ``$0.18``."""
    return "< $0.01" if 0 < dollars < 0.01 else f"${dollars:.2f}"


def usual_price(model: Model) -> str:
    """About what a thousand lines cost with it."""
    return money(lines.estimate(SAMPLE, range(len(SAMPLE)), model))


def adult_text() -> str:
    return tr("Anthropic's rules do not allow sexually explicit content. Such lines are likely to be declined and stay as "
              "they are, and sending them again and again can get the account limited or closed.",
              "Anthropic 的使用政策不允许露骨的性内容。这类台词很可能被拒绝翻译、保留原文；反复提交可能导致账号受限或被停用。",
              "Anthropic の利用規約は露骨な性的表現を認めていません。そのような行は翻訳を断られて原文のまま残ることが多く、"
              "繰り返し送るとアカウントが制限・停止されることがあります。")


def transport_text() -> str:
    return tr("To enter a key, open this page over HTTPS or on the server itself: it would travel unprotected otherwise.",
              "请通过 HTTPS 或在服务器本机打开本页再填写密钥，否则密钥会以明文传输。",
              "キーを入力するには、HTTPS かサーバー本体でこのページを開いてください。そのままでは暗号化されずに送られます。")


def explanation() -> list[tuple[str, str]]:
    """What the listener should know before entering a key: headings with their text."""
    prices = [f"{item.short} {usual_price(item)}" for item in MODELS]
    return [
        (tr("What is sent", "发送什么", "送信する内容"),
         tr("Only when you press Translate: the text of the subtitle and the language you want. No title, work number, "
            "file name, account or history. As on any site, your IP address and kind of system can be seen.",
            "只在你点「翻译」时发送字幕文字和目标语言，不发送标题、作品编号、文件名、账号或播放历史。"
            "与访问任何网站一样，对方能看到你的 IP 地址和系统类型。",
            "「翻訳」を押したときに、字幕の文字と訳す言語だけを送ります。タイトル・作品番号・ファイル名・アカウント・履歴は"
            "送りません。ほかのサイトと同じく、IP アドレスとシステムの種類は相手に伝わります。")),
        (tr("Who gets it", "发给谁", "送信先"),
         tr("Anthropic, the company behind Claude. It normally deletes the text within 30 days; what its systems flag as "
            "breaking its rules can be kept for up to 2 years.",
            "Claude 的开发商 Anthropic。文字通常在 30 天内删除；被其系统判定违规的内容最长可保留 2 年。",
            "Claude の開発元 Anthropic です。文字は通常 30 日以内に削除されますが、規約違反と判定されたものは最長 2 年"
            "保管されることがあります。")),
        (tr("What it costs", "费用", "料金"),
         tr(f"Anthropic bills the account of the key; this app takes nothing. A thousand lines cost about: "
            f"{', '.join(prices)}. You see an estimate before every start.",
            f"由 Anthropic 向密钥所属的账号收费，本应用不收取费用。每 1000 行约：{'、'.join(prices)}（美元）。每次开始前会显示预估。",
            f"料金は Anthropic がキーのアカウントに請求し、本アプリは受け取りません。1000 行あたりの目安：{'、'.join(prices)}。"
            "開始前に毎回見積もりを表示します。")),
        (tr("Adult works", "成人作品", "成人向け作品"), adult_text()),
    ]


def open_key(shell, then: Callable[[], None] | None = None) -> None:
    """Explain, take a key and have Anthropic check it; ``then`` runs once it is accepted."""
    key, page = shell.audio.translation.key, shell.page
    if key.state.busy:
        return
    if not key.offered:
        notice(page, "warning", transport_text())
        return
    palette = palette_for(page)
    quiet = text_style(TYPE.meta, color=palette.on_surface_variant)

    def link(label: str, url: str) -> ft.Control:
        return ft.TextButton(content=label, icon=AppIcon.OPEN_IN_NEW,
                             on_click=lambda _e: page.run_task(ft.UrlLauncher().launch_url, url))

    field = ft.TextField(label=key_name(), password=True, enable_suggestions=False, autocorrect=False)
    keep = ft.Checkbox(value=True, visible=key.can_keep, label=tr(
        "Keep it on this device, in the system's secure storage", "保存在本机的系统安全存储中",
        "この端末の安全なストレージに保存"))
    unkept = ft.Text(tr("It is not saved: it is forgotten when this window closes.", "密钥不会保存，关闭此窗口后需要重新填写。",
                        "キーは保存されません。このウィンドウを閉じると消えます。"), style=quiet, visible=not key.can_keep)
    status = ft.Text(key.state.error, visible=bool(key.state.error), style=text_style(TYPE.meta, color=palette.danger.fg))
    progress = ft.ProgressBar(visible=False)
    submit = ft.FilledButton(content=tr("Check and use", "验证并启用", "確認して使う"))
    cancel = ft.TextButton(content=tr("Cancel", "取消", "キャンセル"))

    def close(_e=None) -> None:
        field.value = ""
        dialog.open = False
        dialog.update()

    def dismissed(_e) -> None:
        field.value = ""

    async def check(_e) -> None:
        if key.state.busy or not dialog.open:
            return
        progress.visible = submit.disabled = field.disabled = keep.disabled = True
        status.visible = False
        dialog.update()
        accepted = await key.enter(field.value or "", keep=bool(keep.value), still=lambda: dialog.open)
        progress.visible = submit.disabled = field.disabled = keep.disabled = False
        if not dialog.open:
            return  # cancelled meanwhile
        if accepted:
            close()
            if then is not None:
                then()
            else:
                notice(page, "success", tr("The key works", "密钥可用", "キーを確認しました"))
            return
        status.value, status.visible = key.state.error, True
        dialog.update()

    submit.on_click = field.on_submit = check
    cancel.on_click = close
    dialog = ft.AlertDialog(
        modal=True, scrollable=True, on_dismiss=dismissed, actions=[cancel, submit],
        title=ft.Text(tr("Translate subtitles with Claude", "用 Claude 翻译字幕", "Claude で字幕を翻訳"),
                      style=text_style(TYPE.section_title_compact)),
        content=ft.Container(width=Size.DIALOG_MAX_WIDTH, content=ft.Column(tight=True, spacing=Space.MD, controls=[
            *[ft.Column(tight=True, spacing=Space.XXS, controls=[
                ft.Text(head, style=text_style(TYPE.label)), ft.Text(text, style=quiet)]) for head, text in explanation()],
            ft.Column(tight=True, spacing=Space.XS, controls=[
                ft.Text(key_name(), style=text_style(TYPE.label)),
                ft.Text(tr("You create it in the Claude Console, with an account that has credit there (it is separate from "
                           "claude.ai). Anthropic does not offer this everywhere: mainland China, Hong Kong and Macau are "
                           "not on its list.",
                           "在 Claude Console 中创建，需要该处的账号有余额（与 claude.ai 账号相互独立）。"
                           "Anthropic 并非在所有地区提供服务：中国大陆、香港和澳门不在其列表中。",
                           "Claude Console で作成します。残高のあるアカウントが必要です（claude.ai とは別です）。"
                           "提供されていない国や地域もあります（中国本土・香港・マカオは対象外）。"), style=quiet),
                ft.Row(wrap=True, spacing=Space.XS, run_spacing=0, controls=[
                    link(tr("Create a key", "创建密钥", "キーを作成"), KEYS_PAGE),
                    link(tr("Countries and regions", "支持的地区", "対象の国と地域"), REGIONS_PAGE)]),
                field, keep, unkept, status, progress]),
        ])))
    page.show_dialog(dialog)


async def remove_key(shell) -> None:
    if await confirm(shell.page, tr("Remove the API key?", "移除 API 密钥？", "API キーを削除しますか？"),
                     tr("The app forgets it. The key itself stays valid until you delete it in the Claude Console. "
                        "Translations made so far are kept.",
                        "应用会忘记这个密钥，但它在 Claude Console 中仍然有效，直到你在那里删除。已有的译文会保留。",
                        "アプリからキーを消します。Claude Console で削除するまでキー自体は有効です。これまでの翻訳は残ります。"),
                     confirm_label=tr("Remove", "移除", "削除")):
        await shell.audio.translation.key.forget()
