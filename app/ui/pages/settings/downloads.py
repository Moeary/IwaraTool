"""Local folders, quality, concurrency and download policy."""
from __future__ import annotations

import asyncio
import os

import flet as ft

from ....config import app_config
from ....i18n import tr
from ....presentation.settings import values as sv
from ....presentation.settings.texts import stext
from ...icons import AppIcon
from ...services import pickers
from ...services.dialogs import confirm
from ...services.notify import notice
from ...stores.app_state import use_shell
from ...theme import text_style
from ...tokens import TYPE, Size, Space
from .common import emit_setting, hanime_quality, is_compact, iwara_title, open_folder
from .rows import buttons, card, dropdown, hint, number_field, row, switch_row, text_field, use_refresh


@ft.component
def DownloadDirCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    error, set_error = ft.use_state("")
    folder = str(app_config.download_dir or "")

    def set_folder(text: str) -> None:
        path = text.strip()
        parent = os.path.dirname(os.path.abspath(path)) if path else ""
        if not path or not (os.path.isdir(path) or os.path.isdir(parent)):
            set_error(stext("folder_not_found"))
            return
        set_error("")
        app_config.download_dir = path
        shell.manager.apply_config()
        refresh()

    def set_site_folders(value: bool) -> None:
        app_config.download_site_folders = bool(value)
        refresh()

    async def browse() -> None:
        path = await pickers.pick_directory(stext("choose_download_directory_2"), folder)
        if path:
            set_folder(path)

    async def clean() -> None:
        if not await confirm(page, stext("confirm_cleanup"), stext("all_temp_files_in_download_directory"),
                             informative=stext("this_action_cannot_be_undone_continue"),
                             confirm_label=stext("delete_temp_files"), danger=True):
            return
        removed, failed = await asyncio.to_thread(shell.manager.clear_temp_files)
        ok, title, content, log = sv.temp_cleanup_report(removed, failed)
        emit_setting("log_message", log)
        notice(page, "success" if ok else "warning", title, content)

    return card(page, stext("download_directory"), [
        ft.Row(controls=[text_field(folder, set_folder, error=error, key=f"dir:{tick}")]),
        buttons(
            ft.OutlinedButton(content=stext("browse"), icon=AppIcon.FOLDER, on_click=lambda _e: page.run_task(browse)),
            ft.OutlinedButton(content=stext("open_download_folder"), icon=AppIcon.FOLDER_OPEN,
                          on_click=lambda _e: page.run_task(open_folder, folder)) if shell.caps.open_folder else None,
            ft.OutlinedButton(content=stext("clean_temp"), icon=AppIcon.CLEAN, on_click=lambda _e: page.run_task(clean)),
        ),
        hint(page, stext("clean_stale_temp_files_in_download")),
        switch_row(page, tr("A folder per site", "按网站分文件夹", "サイトごとのフォルダー"),
                   bool(app_config.download_site_folders), set_site_folders,
                   help=tr("New downloads of each site go into its own folder below this one (Iwara/, Hanime1/; "
                           "each site's page under Sites names it), the file name template inside it. ASMR.one, "
                           "Jellyfin and Emby always have their own folders. Files already downloaded stay where "
                           "they are and are still found.",
                           "各站点的新下载放进此目录下各自的文件夹（Iwara/、Hanime1/，名称可在“站点”里该站的页面中修改），"
                           "文件名模板在其中生效。ASMR.one、Jellyfin、Emby 始终有各自的文件夹。已下载的文件不会移动，仍能被识别。",
                           "各サイトの新しいダウンロードはこのフォルダーの下のサイト別フォルダー（Iwara/・Hanime1/。名前は"
                           "「サイト」の各ページで変更可）に入り、ファイル名テンプレートはその中で使われます。ASMR.one・Jellyfin・"
                           "Emby は常に専用フォルダーです。ダウンロード済みのファイルは移動せず、引き続き認識されます。")),
    ], description=stext("video_files_are_saved_here_and"))


@ft.component
def QualityCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()
    if shell.state.hanime:
        choice = hanime_quality(shell, streaming=False, refresh=refresh)
    else:
        choice = row(page, iwara_title(stext("preferred_quality")),
                     dropdown(app_config.preferred_quality, sv.quality_choices(), lambda v: (sv.set_quality(v), refresh()), width=200),
                     help=stext("if_preferred_quality_is_unavailable_fallback"), compact=is_compact(shell))
    return card(page, stext("preferred_quality"), [choice])


@ft.component
def BehaviorCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()

    def put(name: str, value) -> None:
        setattr(app_config, name, value)
        refresh()

    clicks = [("folder", stext("open_folder")), ("player", stext("open_player"))]
    action = "player" if str(app_config.completed_task_click_action or "").lower() == "player" else "folder"
    return card(page, stext("download_behavior"), [
        switch_row(page, stext("skip_existing_completed_files_in_batch"), app_config.skip_existing_files,
                   lambda v: put("skip_existing_files", v)),
        switch_row(page, stext("download_a_single_video_at_once"), bool(app_config.direct_download_single),
                   lambda v: put("direct_download_single", v)),
        # Phones open the library record instead (no file manager, 8.3).
        row(page, stext("completed_card_click_action"),
            dropdown(action, clicks, lambda v: put("completed_task_click_action", v), width=200), compact=is_compact(shell))
        if shell.caps.open_folder else None,
    ])


@ft.component
def ConcurrencyCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    low, high = sv.CONCURRENCY_RANGE
    retry_on = bool(app_config.auto_retry_failed_enabled)

    def put(name: str, value) -> None:
        setattr(app_config, name, value)
        refresh()

    rows: list[ft.Control | None] = [
        # Always stacked: beside its long label the slider squeezed the text into a narrow column.
        row(page, stext("max_tasks_in_resolving_queued_downloading"), ft.Row(spacing=Space.SM, controls=[
            ft.Slider(min=low, max=high, divisions=high - low, value=app_config.max_concurrent, label="{value}",
                      expand=True, on_change_end=lambda e: (sv.set_max_concurrent(int(e.control.value)), refresh())),
            ft.Text(str(app_config.max_concurrent), style=text_style(TYPE.label), width=Size.ICON_LG,
                    text_align=ft.TextAlign.END),
        ]), compact=True),
        row(page, tr("Connections per file (built-in downloader)", "每个文件的连接数（内置下载器）",
                     "ファイルごとの接続数（内蔵ダウンローダー）"),
            dropdown(str(app_config.native_download_connections), [(str(n), str(n)) for n in (1, 2, 4, 8, 16)],
                     lambda v: put("native_download_connections", int(v or 1)), width=120),
            help=tr("Large files are fetched in that many parts at once and resume part by part. "
                    "Not used while aria2 downloads.",
                    "大文件分成这么多段同时下载，中断后按段续传。启用 aria2 时不使用。",
                    "大きなファイルをこの数に分けて同時に取得し、中断後は部分ごとに再開します。aria2 使用中は無効です。"),
            compact=is_compact(shell)),
        row(page, stext("auto_cancel_idle_task_after_seconds"),
            number_field(app_config.task_stall_timeout_seconds, lambda t: (sv.set_stall_timeout(t), refresh()), key=f"stall:{tick}"),
            compact=is_compact(shell)),
        switch_row(page, stext("auto_restore_idle_cancelled_tasks_when"), app_config.auto_restore_stalled_cancelled,
                   lambda v: put("auto_restore_stalled_cancelled", v), help=stext("only_restores_tasks_cancelled_by_the")),
        switch_row(page, stext("auto_retry_failed_tasks_with_network"), retry_on,
                   lambda v: put("auto_retry_failed_enabled", v), help=stext("broken_connections_incompleteread_timeouts_and_5")),
    ]
    if retry_on:
        attempts = app_config.auto_retry_failed_max_attempts
        rows += [
            switch_row(page, stext("retry_right_after_a_failure"), app_config.auto_retry_failed_immediately,
                       lambda v: put("auto_retry_failed_immediately", v), help=stext("retry_right_after_a_failure_help")),
            row(page, stext("max_automatic_retries_per_task"), number_field(attempts, lambda t: put(
                "auto_retry_failed_max_attempts", sv.parse_int(t, current=attempts, low=sv.RETRY_ATTEMPTS_RANGE[0],
                                                               high=sv.RETRY_ATTEMPTS_RANGE[1])), key=f"att:{tick}"),
                compact=is_compact(shell)),
            text_field(app_config.auto_retry_failed_retry_keywords,
                       lambda t: (sv.set_retry_keywords(t, app_config.auto_retry_failed_skip_keywords), refresh()),
                       label=stext("always_retry_errors_containing"), hint_text=stext("e_g_http_403_ssl"), key=f"retry:{tick}"),
            text_field(app_config.auto_retry_failed_skip_keywords,
                       lambda t: (sv.set_retry_keywords(app_config.auto_retry_failed_retry_keywords, t), refresh()),
                       label=stext("never_retry_errors_containing"), hint_text=stext("e_g_404"), key=f"skip:{tick}"),
            hint(page, stext("separate_keywords_with_commas_never_wins")),
        ]
    return card(page, stext("concurrent_downloads"), rows)


@ft.component
def DownloadPolicyCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    limit = max(1, app_config.global_speed_limit_kib or 1024)

    def changed() -> None:
        sv.background_changed(shell.manager)
        refresh()

    def put(name: str, value) -> None:
        setattr(app_config, name, value)
        changed()

    def schedule(start: str | None = None, end: str | None = None) -> None:
        sv.set_schedule(start if start is not None else app_config.download_schedule_start,
                        end if end is not None else app_config.download_schedule_end)
        changed()

    return card(page, stext("download_policy"), [
        switch_row(page, stext("global_speed_limit"), app_config.global_speed_limit_enabled,
                   lambda v: put("global_speed_limit_enabled", v)),
        row(page, "KiB/s", number_field(limit, lambda t: put("global_speed_limit_kib", sv.parse_int(
            t, current=limit, low=sv.SPEED_LIMIT_RANGE[0], high=sv.SPEED_LIMIT_RANGE[1])), width=140,
            disabled=not app_config.global_speed_limit_enabled, key=f"speed:{tick}"), compact=is_compact(shell)),
        switch_row(page, stext("scheduled_starts"), app_config.download_schedule_enabled,
                   lambda v: put("download_schedule_enabled", v), help=stext("only_new_tasks_start_inside_the")),
        ft.Row(spacing=Space.MD, controls=[
            text_field(app_config.download_schedule_start, lambda t: schedule(start=t), width=110, hint_text="01:00",
                       disabled=not app_config.download_schedule_enabled, key=f"start:{tick}"),
            ft.Text("—"),
            text_field(app_config.download_schedule_end, lambda t: schedule(end=t), width=110, hint_text="07:00",
                       disabled=not app_config.download_schedule_enabled, key=f"end:{tick}"),
        ]),
    ])


@ft.component
def Aria2Card():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    testing, set_testing = ft.use_state(False)
    cfg = app_config

    def save(**changes) -> None:
        current = dict(enabled=cfg.aria2_rpc_enabled, url=cfg.aria2_rpc_url, token=cfg.aria2_rpc_token,
                       remote=cfg.aria2_remote_enabled, remote_dir=cfg.aria2_remote_dir,
                       mount_dir=cfg.aria2_remote_mount_dir, http_base=cfg.aria2_remote_http_base)
        current.update(changes)
        if not shell.caps.local_aria2:
            current["remote"] = True  # phones cannot run aria2 themselves
        sv.save_aria2(**current)
        shell.manager.apply_config()
        refresh()

    async def test() -> None:
        set_testing(True)
        try:
            data, error = await asyncio.to_thread(shell.manager._aria2_rpc_call, "aria2.getVersion", [])
        except Exception as exc:
            data, error = None, str(exc)
        set_testing(False)
        ok, title, content = sv.aria2_test_report(data, error)
        notice(page, "success" if ok else "error", title, content, duration_ms=6000)

    rows: list[ft.Control | None] = [switch_row(page, "Aria2 RPC", cfg.aria2_rpc_enabled, lambda v: save(enabled=v),
                                                help=stext("when_enabled_downloads_are_delegated_to"))]
    if not shell.caps.local_aria2:
        # Phones: the most useful way to download (8.2). The phone browses and submits; a NAS keeps the files.
        rows.append(hint(page, tr(
            "On a phone aria2 runs on another device (a NAS or PC): the phone only browses and submits, "
            "the files never pass through it, and downloads go on while the app sleeps.",
            "在手机上 aria2 运行于另一台设备（NAS 或电脑）：手机只负责浏览和提交，文件不经过手机，应用休眠时下载也不中断。",
            "スマートフォンでは aria2 を別の機器（NAS や PC）で動かします。端末は閲覧と送信だけを行い、"
            "ファイルは端末を通らず、アプリがスリープ中でもダウンロードが続きます。")))
    if cfg.aria2_rpc_enabled:
        rows += [
            text_field(cfg.aria2_rpc_url, lambda t: save(url=t), hint_text="http://127.0.0.1:6800/jsonrpc", key=f"url:{tick}"),
            text_field(cfg.aria2_rpc_token, lambda t: save(token=t), hint_text=stext("rpc_token_optional"), password=True,
                       key=f"token:{tick}"),
            switch_row(page, stext("aria2_runs_on_another_device_nas"), cfg.aria2_remote_enabled, lambda v: save(remote=v))
            if shell.caps.local_aria2 else None,
        ]
        if cfg.aria2_remote_enabled or not shell.caps.local_aria2:
            rows += [
                hint(page, stext("videos_are_saved_by_aria2_on")),
                text_field(cfg.aria2_remote_dir, lambda t: save(remote_dir=t),
                           hint_text=stext("download_folder_on_the_aria2_device"), key=f"rdir:{tick}"),
                text_field(cfg.aria2_remote_mount_dir, lambda t: save(mount_dir=t),
                           hint_text=stext("same_folder_mounted_on_this_machine"), key=f"mount:{tick}"),
                text_field(cfg.aria2_remote_http_base, lambda t: save(http_base=t),
                           hint_text=stext("http_address_serving_that_folder_for"), key=f"http:{tick}"),
            ]
        rows.append(buttons(ft.OutlinedButton(content=stext("test_connection"), icon=AppIcon.REMOTE, disabled=testing,
                                              on_click=lambda _e: page.run_task(test))))
    return card(page, "Aria2 RPC", rows)
