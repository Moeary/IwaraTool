"""Optional account access, plus actions specific to signed-in viewers."""
from __future__ import annotations

import asyncio

import flet as ft

from ...core.hanime1 import HanimeError, address, film_key, root
from ...core.hanime1.account import Account
from ...core.hanime1.social import SAVE
from ...i18n import tr
from .. import routes
from ..icons import AppIcon
from ..platform import site_login
from ..services.dialogs import confirm
from ..services.notify import notice
from ..theme import palette_for, text_style
from ..tokens import TYPE, Size, Space


def sign_in_label() -> str:
    return tr("Sign in to Hanime1", "登录 Hanime1", "Hanime1 にログイン")


def sign_in_help() -> str:
    return tr("Guests can watch, download, save and follow locally. Sign in for Hanime1 subscriptions, Watch later and playlists.",
              "游客可播放、下载、收藏和关注。需要原站的订阅动态、稍后观看和播放清单时再登录。",
              "ゲストでも再生、ダウンロード、保存、フォローができます。サイトの購読、後で見る、再生リストを使う場合のみログインしてください。")


def transport_help() -> str:
    return tr("To sign in, use the native app, HTTPS or localhost.",
              "请使用客户端、HTTPS 或本机地址登录。", "アプリ、HTTPS または localhost からログインしてください。")


def sign_in_actions(shell) -> list[ft.Control]:
    session = shell.hanime_account
    if session.state.error and session.saved_login and session.allowed:
        async def retry(_e):
            await session.restore(retry=True)

        return [
            ft.FilledButton(content=tr("Retry saved login", "重试已保存的登录", "保存済みのログインを再試行"),
                            icon=AppIcon.REFRESH, disabled=session.state.busy, on_click=retry),
            ft.TextButton(content=sign_in_label(), icon=AppIcon.LOGIN, on_click=lambda _e: open_login(shell)),
        ]
    return [ft.FilledButton(content=sign_in_label(), icon=AppIcon.LOGIN,
                            disabled=session.state.busy or not session.allowed, on_click=lambda _e: open_login(shell))]


def feed_link(shell, epoch: int, tab: str) -> dict:
    """A confirmation may outlive the account or the site that triggered it."""
    path = routes.route(routes.SUBSCRIPTIONS, "" if tab == "updates" else tab)
    if not shell.state.hanime or shell.state.path == path:
        return {}

    def open_feed():
        session = shell.hanime_account
        if (not shell.state.hanime or epoch != session.state.epoch or not session.signed_in
                or not session.allowed or shell.state.path == path):
            return
        store = shell.hanime_feeds[tab]
        # A filter from an earlier visit can hide the new video or creator.
        if store.key[:2] == (epoch, tab) and (store.key[2] or store.state.query):
            store.clear()
        shell.open(path)

    label = (tr("View feed", "查看动态", "新着を見る") if tab == "updates"
             else tr("View", "查看", "表示"))
    return {"action": label, "on_action": open_feed}


async def watch_later(shell, epoch: int, video_id: str, wanted: bool) -> None:
    """A quick save or removal from a card. Retain the login that opened the menu, including on Undo."""
    session, page, store = shell.hanime_account, shell.page, shell.hanime_feeds["saves"]
    if not shell.state.hanime or epoch != session.state.epoch or not session.signed_in or not session.allowed:
        return
    try:
        await session.call(epoch, Account.save, video_id, SAVE, wanted)
    except Exception as exc:
        if epoch == session.state.epoch:
            store.stale = True
            notice(page, "warning", str(exc) if isinstance(exc, HanimeError) else tr(
                "Refresh to check your saved videos.", "请刷新核对收藏状态。", "保存状態を更新して確認してください。"))
        elif session.state.error:
            notice(page, "warning", session.state.error)
        return
    path = routes.route(routes.SUBSCRIPTIONS, "saves")
    if store.key[:2] == (epoch, "saves"):
        store.changed(film_key(video_id), removed=not wanted)  # (the site saves the film, not one version)
        if wanted and shell.state.path == path:
            await store.load()
    if epoch != session.state.epoch or not shell.state.hanime:
        return
    if wanted:
        notice(page, "success", tr("Saved to Watch later", "已收藏到稍后观看", "後で見るに保存しました"),
               **feed_link(shell, epoch, "saves"))
    else:
        notice(page, "success", tr("Removed from Watch later", "已从稍后观看移除", "後で見るから削除しました"),
               action=tr("Undo", "撤销", "元に戻す"), duration_ms=5500,
               on_action=lambda: page.run_task(watch_later, shell, epoch, video_id, True))


def open_login(shell) -> None:
    shell.close_account()
    session, page = shell.hanime_account, shell.page
    if session.signed_in or session.state.busy:
        return
    if not session.allowed:
        notice(page, "warning", transport_help())
        return
    native = site_login.supported(shell)
    manual = not native
    palette = palette_for(page)
    task = None
    epoch, host = session.state.epoch, address()
    helper = ft.Text(tr(
        f"Sign in on {host} and choose Done. For Google, sign in using your browser and choose Import session.",
        f"在 {host} 通过验证后点「完成登录」。使用 Google 时，请在浏览器登录后选择「导入会话」。",
        f"{host} で認証して「完了」を押してください。Google の場合はブラウザーでログインして「セッション取り込み」を選びます。"),
        style=text_style(TYPE.body), visible=native)
    field = ft.TextField(label="hanime1_session / Cookie" if session.can_remember else "hanime1_session",
                         password=True, enable_suggestions=False, autocorrect=False)
    keep = ft.Checkbox(value=False, visible=session.can_remember, label=tr(
        "Save this session on this device", "在此设备保存登录会话", "この端末にセッションを保存"))
    advanced = ft.Column(visible=manual, tight=True, spacing=Space.SM, controls=[
        ft.Text(tr(f"Sign in to {host} in your browser. Paste your hanime1_session value from developer tools. "
                   "Keep it private, just like a password.",
                   f"在浏览器登录 {host}，再从开发者工具复制 hanime1_session 的值并粘贴到下方。它等同于密码，请勿分享。",
                   f"ブラウザーで {host} にログインし、開発者ツールで hanime1_session の値をコピーして貼り付けます。"
                   "パスワードと同様に他人と共有しないでください。"), style=text_style(TYPE.body)),
        ft.Text(tr("A Hanime1 Cookie header also works. Only login cookies are retained.",
                   "也可粘贴 Hanime1 的 Cookie 请求头，仅保留登录所需的 Cookie。",
                   "Hanime1 の Cookie ヘッダーも使えます。ログイン用の Cookie だけを保持します。"),
                visible=session.can_remember, style=text_style(TYPE.meta, color=palette.on_surface_variant)),
        ft.TextButton(content=tr("Open Hanime1", "打开原站登录页", "サイトでログイン"), icon=AppIcon.OPEN_IN_NEW,
                      on_click=lambda _e: page.run_task(ft.UrlLauncher().launch_url, root() + "/login")),
        field,
    ])
    status = ft.Text(session.state.error, visible=bool(session.state.error), style=text_style(TYPE.meta, color=palette.danger.fg))
    progress = ft.ProgressBar(visible=False)
    submit = ft.FilledButton(icon=AppIcon.LOGIN)
    switch = ft.SegmentedButton(
        selected=["window" if native else "import"], show_selected_icon=False, expand=True,
        style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=Space.XS)),
        segments=[
            ft.Segment(value="window", label=tr("Site login", "原站登录", "サイトでログイン")),
            ft.Segment(value="import", label=tr("Import session", "导入会话", "セッション取り込み")),
        ])
    cancel = ft.TextButton(content=tr("Cancel", "取消", "キャンセル"))

    def labels():
        submit.content = (tr("Verify and sign in", "验证并登录", "確認してログイン") if manual else
                          tr("Open sign-in window", "打开登录窗口", "ログイン画面を開く"))

    def toggle(e):
        nonlocal manual
        target = next(iter(e.control.selected or ()), "")
        if task or target not in ("window", "import") or not native or manual == (target == "import"):
            return
        manual = target == "import"
        advanced.visible, helper.visible = manual, not manual
        status.visible = False
        field.value = ""
        labels()
        dialog.update()

    def dismiss(_e):
        field.value = ""
        if task and not task.done():
            task.cancel()

    def close(_e=None):
        field.value = ""
        dialog.open = False
        dialog.update()

    def busy(value: bool):
        submit.disabled = field.disabled = switch.disabled = keep.disabled = progress.visible = value
        dialog.update()

    async def login(_e):
        nonlocal task
        if task or not dialog.open or epoch != session.state.epoch:
            return
        task = asyncio.current_task()
        status.visible = False
        value = field.value or ""
        field.value = ""
        busy(True)
        try:
            if not manual:
                value = await site_login.open_window(host.removesuffix(".me"))
                if not value:
                    return
            if epoch != session.state.epoch or not dialog.open:
                return
            if await session.sign_in(value, bool(keep.value)):
                close()
                notice(page, "success", tr("Signed in to Hanime1", "已登录 Hanime1", "Hanime1 にログインしました"),
                       shell.state.hanime_name)
                return
            status.value = session.state.error
            status.visible = True
        except Exception:
            status.value = tr("Could not open sign-in. Try importing a session.", "无法打开登录窗口，可改用「导入会话」。",
                              "ログイン画面を開けません。手動入力をお試しください。")
            status.visible = True
        finally:
            task = None
            if dialog.open:
                busy(False)

    labels()
    switch.on_change = toggle
    cancel.on_click = close
    submit.on_click = field.on_submit = login
    dialog = ft.AlertDialog(
        modal=True, scrollable=True, title=ft.Text(sign_in_label(), style=text_style(TYPE.section_title_compact)),
        content=ft.Container(width=Size.DIALOG_MAX_WIDTH, content=ft.Column(
            tight=True, spacing=Space.SM, controls=[
                ft.Row(visible=native, controls=[switch]), helper, advanced,
                ft.Text(tr("Your session is sent to this IwaraTool server and held in memory for this tab only.",
                           "会话将发送到当前 IwaraTool 服务器，仅保留在此标签页的服务端内存中。",
                           "セッションはこのサーバーに送られ、このタブのメモリー内だけで保持されます。"),
                        visible=shell.caps.server, style=text_style(TYPE.meta, color=palette.on_surface_variant)),
                keep, status, progress,
            ])),
        actions=[cancel, submit], on_dismiss=dismiss)
    page.show_dialog(dialog)


async def sign_out(shell) -> None:
    if await confirm(shell.page, tr("Sign out of Hanime1?", "退出 Hanime1？", "Hanime1 からログアウトしますか？"),
                     tr("Remove this login from the app. Local lists, downloads and your Iwara login will stay.",
                        "将从应用中移除这次登录。本地列表、已有下载和 Iwara 登录会保留。",
                        "ログイン情報を削除します。ローカルのリスト、ダウンロード、Iwara のログインは保持されます。"),
                     confirm_label=tr("Sign out", "退出登录", "ログアウト")):
        await shell.hanime_account.sign_out()
