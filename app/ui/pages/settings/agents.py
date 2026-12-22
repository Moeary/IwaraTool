"""AI agents: the MCP server's switch, address and token (``app/mcp``)."""
from __future__ import annotations

import asyncio
import time

import flet as ft

from ....config import app_config
from ....i18n import tr
from ....mcp import access, host, jobs
from ...icons import AppIcon
from ...services import media_urls
from ...services.dialogs import confirm
from ...services.notify import notice
from ...stores.app_state import use_shell
from ...theme import text_style
from ...tokens import TYPE
from .common import is_compact
from .rows import buttons, card, hint, number_field, row, switch_row, text_field, use_refresh

RECENT = 5


@ft.component
def AgentsCard():
    from ....mcp import desktop  # not on hosts without the card (phones, the WebAssembly page)

    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    native = shell.caps.native
    compact = is_compact(shell)
    enabled = access.enabled()
    url = desktop.url() if native else media_urls.absolute(page, access.ENDPOINT)

    async def apply() -> None:
        if native:
            await asyncio.to_thread(desktop.sync)
        if not access.enabled():
            await asyncio.to_thread(jobs.stop_all, 0)
        refresh()

    def switch(value: bool) -> None:
        app_config.mcp_enabled = value
        page.run_task(apply)

    def set_port(value: str) -> None:
        if value.strip().isdigit():
            app_config.mcp_port = int(value)
            page.run_task(apply)
        else:
            refresh()

    async def copy(value: str) -> None:
        await ft.Clipboard().set(value)
        notice(page, "success", tr("Copied. It contains the token: give it only to your own agent.",
                                   "已复制。内容含有令牌，只交给自己的 AI 助手。",
                                   "コピーしました。トークンを含むため、自分のエージェントにだけ渡してください。"), duration_ms=4000)

    async def renew() -> None:
        if await confirm(page, tr("New token", "更换令牌", "トークンを更新"),
                         tr("Agents set up with the current token are refused until they get the new one.",
                            "使用当前令牌的 AI 助手将无法连接，需要重新配置。",
                            "現在のトークンを使うエージェントは、新しいトークンを設定するまで接続できません。"),
                         confirm_label=tr("Replace", "更换", "更新")):
            await asyncio.to_thread(access.renew_token)
            refresh()

    def allow_reports(value: bool) -> None:
        app_config.mcp_issue_reports = value
        refresh()

    def set_github(value: str) -> None:
        access.set_github_token(value)
        refresh()

    rows: list[ft.Control | None] = [switch_row(
        page, tr("Let AI agents manage the app (MCP)", "允许 AI 助手管理应用（MCP）", "AI エージェントに管理を許可（MCP）"),
        enabled, switch,
        help=tr("Claude Code and other MCP clients can sign in with the saved account, refresh subscriptions, download, "
                "follow progress and repair files.",
                "Claude Code 等 MCP 客户端可以用已保存的账号登录、刷新订阅、批量下载、查看进度和修复文件。",
                "Claude Code などの MCP クライアントが、保存済みアカウントでのログイン、購読の更新、ダウンロード、進行確認、"
                "ファイルの修復を行えます。"))]
    if enabled:
        problem = desktop.error() if native else ""
        token = access.token()
        rows += [
            hint(page, problem, danger=True) if problem else ft.Text(url, style=text_style(TYPE.body), selectable=True),
            hint(page, tr("Only programs on this computer can connect.", "只有本机上的程序可以连接。",
                          "このコンピューター上のプログラムだけが接続できます。") if native else
                 tr("Anyone with the token can manage this server. Use an HTTPS address outside your home network.",
                    "持有令牌即可管理此服务器。在家庭网络之外请使用 HTTPS 地址。",
                    "トークンがあればこのサーバーを管理できます。家庭内ネットワークの外では HTTPS を使ってください。")),
            row(page, tr("Port", "端口", "ポート"), number_field(app_config.mcp_port, set_port, key=f"mcp-port:{tick}"),
                compact=compact) if native else None,
            buttons(
                ft.FilledButton(content=tr("Copy Claude Code command", "复制 Claude Code 命令", "Claude Code のコマンドをコピー"),
                                icon=AppIcon.COPY, disabled=bool(problem),
                                on_click=lambda _e: page.run_task(copy, access.client_command(url, token))),
                ft.OutlinedButton(content=tr("Copy JSON config", "复制 JSON 配置", "JSON 設定をコピー"), icon=AppIcon.COPY,
                                  disabled=bool(problem),
                                  on_click=lambda _e: page.run_task(copy, access.client_config(url, token))),
                ft.OutlinedButton(content=tr("New token", "更换令牌", "トークンを更新"), icon=AppIcon.REFRESH,
                                  on_click=lambda _e: page.run_task(renew)),
            ),
            switch_row(page, tr("Let agents post bug reports", "允许 AI 助手提交问题反馈", "エージェントの不具合報告を許可"),
                       bool(app_config.mcp_issue_reports), allow_reports,
                       help=tr("Reports are public on GitHub, under your GitHub account, without accounts, tokens or user "
                               "names from this app. Off: agents only prepare a draft for you to send.",
                               "反馈会以你的 GitHub 账号公开发布，内容不含应用内的账号、令牌和用户名。关闭时只生成草稿，由你自己提交。",
                               "報告はあなたの GitHub アカウントで公開されます。アプリ内のアカウント・トークン・ユーザー名は含みません。"
                               "オフのときは下書きだけを作成します。")),
        ]
        if app_config.mcp_issue_reports:
            rows.append(row(
                page, tr("GitHub token", "GitHub 令牌", "GitHub トークン"),
                text_field(access.github_token(), set_github, width=280, password=True, key=f"mcp-github:{tick}"),
                help=tr("A classic token with public_repo. Leave empty to use the gh program you are signed in to.",
                        "需要带 public_repo 权限的 classic 令牌。留空则使用已登录的 gh 程序。",
                        "public_repo 権限の classic トークン。空欄ならログイン済みの gh を使います。") if native else
                tr("A classic token with public_repo.", "需要带 public_repo 权限的 classic 令牌。",
                   "public_repo 権限の classic トークン。"), compact=compact))
        calls = host.recent_calls()[:RECENT]
        if calls:
            rows.append(hint(page, tr("Recent calls: ", "最近调用：", "最近の呼び出し：") + " · ".join(
                f"{time.strftime('%H:%M', time.localtime(c.when))} {c.tool}{'' if c.ok else ' ✕'}" for c in calls)))
    return card(page, tr("AI agents", "AI 助手", "AI エージェント"), rows)
