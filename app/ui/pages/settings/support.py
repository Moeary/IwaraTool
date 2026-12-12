"""Version, diagnostics, feedback and backups."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

import flet as ft

from ....config import app_config
from ....core import backup
from ....i18n import tr
from ....logging_setup import get_logger, log_dir
from ....presentation.settings import groups
from ....presentation.settings import values as sv
from ....presentation.settings.texts import stext
from ....version import __version__
from ...icons import AppIcon
from ...services import pickers
from ...services.classic_import import import_classic
from ...services.dialogs import confirm
from ...services.notify import notice
from ...services.save_file import save_made_file
from ...stores.app_state import use_shell
from ...theme import palette_for, text_style
from ...tokens import TYPE, Size, Space
from .common import open_folder
from .rows import buttons, card, hint, switch_row, use_refresh

logger = get_logger(__name__)


@ft.component
def UpdatesCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()

    def toggle(value: bool) -> None:
        app_config.update_check_enabled = value
        sv.background_changed(shell.manager)
        refresh()

    def check(_e) -> None:
        from ....core.background_services import background_service

        background_service.check_updates_now()

    return card(page, stext("github_release_updates"), [
        switch_row(page, stext("github_release_updates"), app_config.update_check_enabled, toggle),
        buttons(ft.OutlinedButton(content=stext("check_now"), icon=AppIcon.REFRESH, on_click=check)),
    ])


@ft.component
def AboutCard():
    shell = use_shell()
    page = shell.page
    palette = palette_for(page)
    texts = groups.about_texts()

    def link(label: str, url: str, icon) -> ft.Control:
        return ft.OutlinedButton(content=label, icon=icon, on_click=lambda _e: page.run_task(ft.UrlLauncher().launch_url, url))

    _tick, refresh = use_refresh()

    def toggle(value: bool) -> None:
        app_config.update_check_enabled = value
        sv.background_changed(shell.manager)
        refresh()

    def check(_e) -> None:
        from ....core.background_services import background_service

        background_service.check_updates_now()

    lines = [(texts["version"], __version__), *groups.about_lines()]
    updates = [
        ft.Divider(height=1),
        switch_row(page, stext("github_release_updates"), app_config.update_check_enabled, toggle),
        buttons(ft.OutlinedButton(content=stext("check_now"), icon=AppIcon.REFRESH, on_click=check)),
    ]
    return card(page, texts["title"], [
        hint(page, texts["tagline"]),
        *[ft.Row(spacing=Space.LG, controls=[
            ft.Container(width=Size.SETTINGS_LABEL, content=ft.Text(label, style=text_style(TYPE.body, color=palette.on_surface_variant))),
            ft.Text(value, style=text_style(TYPE.body), selectable=True, expand=True),
        ]) for label, value in lines],
        buttons(
            link(texts["repository"], groups.REPOSITORY_URL, AppIcon.BROWSER),
            link(texts["releases"], groups.RELEASES_URL, AppIcon.NEW),
        ),
        *updates,
    ])


@ft.component
def FeedbackCard():
    shell = use_shell()
    page = shell.page
    texts = groups.feedback_texts()

    def facts() -> dict:
        caps = shell.caps
        return {"interface": f"{caps.platform}, {caps.host}", "toolkit": f"Flet {getattr(ft, '__version__', '?')}",
                "signed_in": bool(shell.state.logged_in), "nas": caps.remote}

    async def report() -> None:
        from ....core import diagnostics

        caps = shell.caps
        summary = await asyncio.to_thread(diagnostics.summary, **facts())
        os_line = next((line[4:] for line in summary.splitlines() if line.startswith("OS: ")), "")
        await ft.UrlLauncher().launch_url(groups.new_issue_url(
            "bug_report.yml", version=__version__, platform=f"{caps.platform} · {os_line}".strip(" ·"),
            diagnostics=summary))
        notice(page, "info", texts["opened"], texts["opened_hint"] if caps.logs else "", duration_ms=8000)

    async def copy() -> None:
        from ....core import diagnostics

        text = await asyncio.to_thread(diagnostics.report, **facts())
        await ft.Clipboard().set(text)
        notice(page, "success", texts["copied"], texts["copied_hint"])

    async def export() -> None:
        from ....core import diagnostics

        details = facts()
        try:
            saved = await save_made_file(
                shell, lambda path: asyncio.to_thread(diagnostics.write_log_bundle, path, **details),
                dialog_title=texts["export_title"], file_name=diagnostics.bundle_name(), extensions=["zip"])
        except Exception as exc:
            logger.exception("Exporting the logs failed")
            notice(page, "error", stext("failed"), str(exc), duration_ms=6000)
            return
        if saved:
            notice(page, "success", texts["exported"], saved[0], duration_ms=6000)

    return card(page, texts["title"], [
        buttons(
            ft.OutlinedButton(content=texts["report"], icon=AppIcon.BUG, on_click=lambda _e: page.run_task(report)),
            ft.OutlinedButton(content=texts["suggest"], icon=AppIcon.IDEA, on_click=lambda _e: page.run_task(
                ft.UrlLauncher().launch_url, groups.new_issue_url("feature_request.yml", version=__version__,
                                                                  platform=shell.caps.platform))),
            ft.OutlinedButton(content=texts["copy"], icon=AppIcon.COPY, on_click=lambda _e: page.run_task(copy)),
            ft.OutlinedButton(content=texts["export"], icon=AppIcon.ZIP, on_click=lambda _e: page.run_task(export))
            if shell.caps.logs else None,
        ),
    ], description=texts["description"])


@ft.component
def DataPathsCard():
    shell = use_shell()
    page = shell.page
    if shell.caps.wasm:
        return BrowserStorageCard()
    lines = [(stext("data_dir"), app_config.app_data_dir), (stext("config_file"), app_config.config_path),
             (stext("history_db"), app_config.history_db_path)]
    return card(page, stext("local_data_paths"), [
        *[ft.Text(f"{label}: {path}", style=text_style(TYPE.meta), selectable=True) for label, path in lines],
        buttons(ft.OutlinedButton(content=stext("open_data_folder"), icon=AppIcon.FOLDER_OPEN,
                                  on_click=lambda _e: page.run_task(open_folder, app_config.app_data_dir)))
        if shell.caps.open_folder else None,
        # Server mode: these folders are on the server; the browser holds only the sign-in cookie.
        buttons(ft.OutlinedButton(content=tr("Sign this browser out", "退出此浏览器的登录", "このブラウザーをサインアウト"),
                                  icon=AppIcon.SIGN_OUT, on_click=lambda _e: page.run_task(
                                      ft.UrlLauncher().launch_url, "/logout", web_only_window_name="_self")))
        if shell.caps.server else None,
    ])


def BrowserStorageCard():
    """The WebAssembly page: where its settings live."""
    page = use_shell().page
    return card(page, tr("Browser storage", "浏览器存储", "ブラウザーの保存領域"), [
        ft.Text(tr("Settings, subscriptions and search history are kept in this browser (IndexedDB); "
                   "clearing the site's data removes them. Downloads and the library live on the NAS you connect "
                   "under Settings → Downloads.",
                   "设置、订阅与搜索历史保存在此浏览器中（IndexedDB），清除网站数据会一并删除。"
                   "下载与资料库在「设置 → 下载」中连接的 NAS 上。",
                   "設定・購読・検索履歴はこのブラウザー（IndexedDB）に保存され、サイトデータを消去すると削除されます。"
                   "ダウンロードとライブラリは「設定 → ダウンロード」で接続した NAS にあります。"),
                style=text_style(TYPE.body)),
    ])


@ft.component
def MaintenanceCard():
    shell = use_shell()
    page = shell.page

    async def back_up() -> None:
        try:
            saved = await save_made_file(
                shell, lambda path: asyncio.to_thread(backup.create_backup, app_config.app_data_dir, path),
                dialog_title=stext("back_up_iwaratool_data"), file_name=backup.default_backup_name(), extensions=["zip"])
        except Exception as exc:
            logger.exception("Backup failed")
            notice(page, "error", stext("failed"), str(exc), duration_ms=6000)
            return
        if saved:
            path, stored = saved
            notice(page, "success", stext("done"), sv.backup_saved_text(len(stored), path), duration_ms=6000)

    async def restore() -> None:
        path = await pickers.pick_file(stext("restore_iwaratool_data"), ["zip"])
        if not path:
            return
        if not await confirm(page, stext("restore_backup"), stext("settings_history_subscriptions_and_rules_will"),
                             informative=stext("your_current_files_are_kept_under"), confirm_label=stext("stage_restore")):
            return
        try:
            staged = await asyncio.to_thread(backup.stage_restore, path, app_config.app_data_dir)
        except Exception as exc:
            logger.exception("Restore staging failed")
            notice(page, "error", stext("failed"), str(exc), duration_ms=6000)
            return
        notice(page, "success", stext("done"), sv.restore_staged_text(len(staged)), duration_ms=6000)

    async def logs() -> None:
        directory = log_dir()
        os.makedirs(directory, exist_ok=True)
        await open_folder(directory)

    async def save_logs() -> None:
        from ...platform.storage import export_logs

        try:
            saved = await asyncio.to_thread(export_logs, Path(app_config.download_dir or log_dir()))
        except OSError as exc:
            notice(page, "error", stext("failed"), str(exc), duration_ms=6000)
            return
        notice(page, "success", stext("done"), tr(f"Logs saved to {saved}", f"日志已保存到 {saved}", f"ログを {saved} に保存しました"),
               duration_ms=6000)

    return card(page, stext("backup_logs"), [
        buttons(
            ft.OutlinedButton(content=stext("back_up"), icon=AppIcon.SAVE, on_click=lambda _e: page.run_task(back_up)),
            ft.OutlinedButton(content=stext("restore"), icon=AppIcon.HISTORY, on_click=lambda _e: page.run_task(restore)),
            ft.OutlinedButton(content=stext("import_from_classic"), icon=AppIcon.LOGIN,
                              on_click=lambda _e: page.run_task(import_classic, page))
            if shell.caps.desktop else None,
            ft.OutlinedButton(content=stext("open_log_folder"), icon=AppIcon.FOLDER_OPEN, on_click=lambda _e: page.run_task(logs))
            if shell.caps.open_folder else
            ft.OutlinedButton(content=tr("Save logs to the download folder", "保存日志到下载文件夹", "ログをダウンロードフォルダーに保存"),
                              icon=AppIcon.SAVE, on_click=lambda _e: page.run_task(save_logs)),
        ),
    ], description=stext("backups_include_settings_history_subscriptions_r"))
