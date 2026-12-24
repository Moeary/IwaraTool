"""Downloads: links in, the waiting list, task tabs and rows, the log.

``/downloads`` is the workbench; ``/downloads/log`` the log (its own route so
it gets the whole window on phones); ``/downloads/waiting/<batch>`` the videos
of a batch that waits (``waiting.py``).
"""
from __future__ import annotations

import flet as ft

from ....i18n import tr
from ....presentation.downloads.staging import batch_counts_text, confirmed_text, example_text
from ... import layout, routes
from ...components.download_sheet import open_download_sheet
from ...components.page_frame import PageFrame
from ...components.task_row import TaskRow
from ...icons import AppIcon, StateIcon
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from ...stores.tasks import (
    TAB_ACTIVE,
    TAB_ALL,
    TAB_CANCELLED,
    TAB_COMPLETED,
    TAB_FAILED,
    TAB_QUEUED,
    TAB_SKIPPED,
    TABS,
)
from ...theme import filled_icon_style, palette_for, text_style
from ...tokens import TYPE, Radius, Size, Space
from .waiting import WaitingPage

SCOPE = "downloads"


def tab_label(tab: str) -> str:
    return {
        TAB_ALL: tr("All", "全部", "すべて"),
        TAB_ACTIVE: tr("Downloading", "下载中", "ダウンロード中"),
        TAB_QUEUED: tr("Queued", "排队", "待機"),
        TAB_FAILED: tr("Failed", "失败", "失敗"),
        TAB_COMPLETED: tr("Completed", "已完成", "完了"),
        TAB_SKIPPED: tr("Skipped", "已跳过", "スキップ"),
        TAB_CANCELLED: tr("Cancelled", "已取消", "キャンセル済み"),
    }[tab]


# ── link bar ─────────────────────────────────────────────────────────────────


@ft.component
def LinkBar():
    shell = use_shell()
    drafts = shell.drafts
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT
    # One line however narrow: paste sits inside the field, the hint is cut rather than wrapped,
    # and phones get the icon-only download button (the field used to wrap its hint over three lines).
    hint = (tr("Paste video, author or playlist links", "粘贴作品、作者或列表链接", "動画・作者・リストのリンク") if compact
            else tr("Paste one or more video, author or playlist links", "粘贴一个或多个作品、作者或播放列表链接",
                    "動画・作者・プレイリストのリンクを貼り付け（複数可）"))
    # The text lives in state, not on the field: a long listing (an author or playlist) re-renders
    # this bar before it returns, and the field captured here is then frozen (#50).
    text, set_text = ft.use_state(lambda: drafts.get("download_links", ""))

    def remember(value: str) -> None:
        drafts["download_links"] = value
        set_text(value)

    field = ft.TextField(
        key="download-links",
        value=text,
        hint_text=hint,
        hint_max_lines=1,
        multiline=True,
        min_lines=1,
        max_lines=4,
        expand=True,
        dense=True,
        suffix_icon=ft.IconButton(icon=AppIcon.PASTE, tooltip=tr("Paste", "粘贴", "貼り付け"), on_click=lambda e: e.page.run_task(paste, e)),
        on_change=lambda e: remember(e.control.value or ""),
    )

    async def paste(_e) -> None:
        pasted = (await ft.Clipboard().get() or "").strip()
        if pasted:
            remember(pasted)

    async def submit(_e) -> None:
        # The draft, not ``text``: on_change has written it even when this bar has not re-rendered yet.
        text = drafts.get("download_links", "")
        if not text.strip():
            notice(shell.page, "warning", tr("Please input a valid URL first", "请先输入有效的 URL", "先に有効な URL を入力してください"))
            return

        async def confirmed(rule_id: str) -> None:
            if await shell.downloads.submit_links(text, rule_id=rule_id):
                # Only clear what was sent: the user may have typed more while the listing loaded.
                if drafts.get("download_links", "") == text:
                    remember("")

        open_download_sheet(
            shell,
            scope=SCOPE,
            title=tr("Download links", "下载链接", "リンクをダウンロード"),
            summary=tr("Authors and playlists are listed first and wait for your confirmation.",
                       "作者与播放列表会先列出全部作品，等待确认后再下载。",
                       "作者・プレイリストは一覧にしてから確認を待ちます。"),
            on_confirm=confirmed,
        )

    return ft.Row(
        spacing=Space.SM,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            field,
            ft.FilledIconButton(icon=AppIcon.DOWNLOAD, tooltip=tr("Download", "下载", "ダウンロード"), on_click=submit,
                                style=filled_icon_style(shell.page))
            if compact else ft.FilledButton(content=tr("Download", "下载", "ダウンロード"), icon=AppIcon.DOWNLOAD, on_click=submit),
        ],
    )


# ── waiting list ─────────────────────────────────────────────────────────────


@ft.component
def StagingCard():
    shell = use_shell()
    state = shell.state
    batches, set_batches = ft.use_state(list)
    examples, set_examples = ft.use_state(dict)

    async def load() -> None:
        if not state.staged_downloads:
            set_batches([])
            return
        found = await shell.downloads.staged_batches()
        set_batches(found)
        shown = {}
        for batch in found[:3]:
            batch_id = str(batch.get("batch_id") or "")
            shown[batch_id] = example_text(await shell.downloads.staged_example(batch_id))
        set_examples(shown)

    ft.use_effect(load, [state.staged_downloads])
    if not state.staged_downloads or not batches:
        return ft.Container(height=0)
    palette = palette_for(shell.page)
    compact = state.layout.width_class == layout.WIDTH_COMPACT

    async def confirm(batch_id: str) -> None:
        result = await shell.downloads.confirm_staged(batch_id)
        notice(shell.page, "success", *confirmed_text(result))
        await shell.refresh_badges()

    async def discard(batch_id: str) -> None:
        await shell.downloads.discard_staged(batch_id)
        await shell.refresh_badges()

    rows: list[ft.Control] = [
        ft.Row(
            controls=[
                ft.Icon(AppIcon.INFO, color=palette.info.fg),
                ft.Text(
                    tr(f"{state.staged_downloads} videos wait for confirmation", f"{state.staged_downloads} 个作品待确认",
                       f"{state.staged_downloads} 件が確認待ち"),
                    style=text_style(TYPE.subtitle),
                    expand=True,
                ),
                ft.TextButton(content=tr("Confirm all", "全部确认", "すべて確定"), on_click=lambda _e: shell.page.run_task(confirm, "")),
            ]
        )
    ]
    for batch in batches:
        batch_id = str(batch.get("batch_id") or "")
        label = str(batch.get("label") or tr("Batch", "批次", "バッチ"))
        detail = batch_counts_text(batch)
        rule_name = shell.downloads.staged_rule_name(str(batch.get("rule_id") or ""))
        lines = [ft.Text(label, style=text_style(TYPE.card_title), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                 ft.Text(" · ".join(part for part in (detail, rule_name) if part), style=text_style(TYPE.meta))]
        if examples.get(batch_id):
            lines.append(ft.Text(examples[batch_id], style=text_style(TYPE.meta, color=palette.on_surface_variant),
                                 max_lines=1, overflow=ft.TextOverflow.ELLIPSIS))
        rows.append(
            ft.Row(
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        expand=True, border_radius=Radius.CONTROL, on_click=lambda _e, b=batch_id: shell.open(routes.waiting(b)),
                        tooltip=tr("See the videos and pick from them", "查看并挑选作品", "作品を見て選ぶ"),
                        content=ft.Row(spacing=Space.XS, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                            ft.Column(spacing=0, expand=True, controls=lines),
                            ft.Icon(AppIcon.CHEVRON_RIGHT, size=Size.ICON, color=palette.on_surface_variant)])),
                    # (a phone has no room for it beside the names: the batch's own page has it)
                    *([] if compact else [ft.IconButton(icon=AppIcon.DELETE, tooltip=tr("Discard", "放弃", "破棄"),
                                                        on_click=lambda _e, b=batch_id: shell.page.run_task(discard, b))]),
                    ft.FilledTonalButton(content=tr("Confirm", "确认", "確定"),
                                         on_click=lambda _e, b=batch_id: shell.page.run_task(confirm, b)),
                ],
            )
        )
    return ft.Container(
        bgcolor=palette.card,
        border_radius=Radius.CARD,
        padding=Space.LG,
        content=ft.Column(spacing=Space.MD, controls=rows),
    )


# ── tabs and list ────────────────────────────────────────────────────────────


@ft.component
def TaskTabs():
    shell = use_shell()
    index = shell.tasks.index
    subscribe(index)
    chips = []
    for tab in TABS:
        count = index.counts.get(tab, 0)
        if tab not in (TAB_ALL, TAB_ACTIVE, TAB_QUEUED, TAB_FAILED) and not count and index.tab != tab:
            continue  # rarely used tabs appear once they hold something
        chips.append(
            ft.Chip(
                label=f"{tab_label(tab)} {count}" if count else tab_label(tab),
                selected=index.tab == tab,
                show_checkmark=False,
                on_select=lambda _e, tab=tab: shell.tasks.set_tab(tab),
            )
        )
    return ft.Row(spacing=Space.SM, scroll=ft.ScrollMode.AUTO, controls=[*_site_picker(shell), *chips])


def _site_picker(shell) -> list[ft.Control]:
    """Which site's tasks show, once there are tasks from more than one."""
    from ...stores.tasks import site_label

    index = shell.tasks.index
    if len(index.sites) < 2 and not index.site:
        return []
    total = sum(index.sites.values())
    choices = [("", f"{tr('All sites', '全部站点', 'すべてのサイト')} {total}"),
               *((site, f"{site_label(site)} {count}") for site, count in index.sites.items())]
    label = site_label(index.site) if index.site else tr("All sites", "全部站点", "すべてのサイト")
    return [ft.PopupMenuButton(
        tooltip=tr("Show one site's tasks", "只看某个站点的任务", "1 つのサイトのタスクだけ表示"),
        content=ft.Container(
            padding=ft.Padding.symmetric(horizontal=Space.MD, vertical=Space.SM - 2), border_radius=Radius.CONTROL,
            bgcolor=palette_for(shell.page).primary_container if index.site else None,
            border=ft.Border.all(1, palette_for(shell.page).outline_variant),
            content=ft.Row(tight=True, spacing=Space.XS, controls=[
                ft.Icon(AppIcon.SITE, size=Size.ICON_SM),
                ft.Text(label, style=text_style(TYPE.label)),
                ft.Icon(StateIcon.EXPAND.rest, size=Size.ICON_SM),
            ]),
        ),
        items=[ft.PopupMenuItem(content=text, checked=index.site == site,
                                on_click=lambda _e, site=site: shell.tasks.set_site(site))
               for site, text in choices],
    )]


@ft.component
def OfflineBanner():
    """The NAS does not answer, or no longer accepts this device: why, and the way back to its settings."""
    shell = use_shell()
    store = shell.tasks
    subscribe(store.index)
    if not store.index.offline:
        return ft.Container(height=0)
    palette = palette_for(shell.page)
    return ft.Container(
        padding=Space.MD, border_radius=Radius.CARD, bgcolor=palette.danger.bg,
        content=ft.Row(spacing=Space.MD, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Icon(AppIcon.WARNING, color=palette.danger.fg, size=Size.ICON),
            ft.Text(store.index.offline, expand=True, selectable=True,
                    style=text_style(TYPE.body, color=palette.danger.fg)),
            ft.TextButton(content=tr("Download settings", "打开下载设置", "ダウンロード設定"),
                          on_click=lambda _e: shell.open(routes.route(routes.SETTINGS, "downloads"))),
        ]),
    )


@ft.component
def TaskList():
    shell = use_shell()
    store = shell.tasks
    subscribe(store.index)
    if not store.index.loaded:
        if store.index.offline:
            return ft.Container(expand=True)  # the banner above says why nothing loads
        return ft.Container(expand=True, alignment=ft.Alignment.CENTER, content=ft.ProgressRing())
    ids = store.visible_ids()
    if not ids:
        return ft.Container(
            expand=True,
            alignment=ft.Alignment.CENTER,
            content=ft.Column(
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(AppIcon.EMPTY, size=Size.AVATAR),
                    ft.Text(tr("No tasks here", "这里没有任务", "タスクはありません"), style=text_style(TYPE.body)),
                ],
            ),
        )
    return ft.ListView(
        expand=True,
        spacing=Space.XS,
        build_controls_on_demand=True,
        controls=[TaskRow(store.items[task_id], key=task_id) for task_id in ids if task_id in store.items],
    )


def _bulk_menu(shell) -> ft.Control:
    service = shell.downloads

    async def run(method: str, *args, **kwargs) -> None:
        result = await service.run(method, *args, **kwargs)
        await shell.tasks.reload()
        if method == "retry_all_failed" and isinstance(result, tuple):
            notice(shell.page, "info", tr(f"{result[0]} retried", f"已重试 {result[0]} 个", f"{result[0]} 件を再試行"))

    return ft.PopupMenuButton(
        icon=AppIcon.MORE,
        tooltip=tr("More", "更多", "その他"),
        items=[
            ft.PopupMenuItem(content=tr("Retry failed", "重试失败任务", "失敗を再試行"), icon=AppIcon.RETRY,
                             on_click=lambda _e: shell.page.run_task(run, "retry_all_failed")),
            ft.PopupMenuItem(content=tr("Cancel all", "全部取消", "すべてキャンセル"), icon=AppIcon.CANCEL,
                             on_click=lambda _e: shell.page.run_task(run, "cancel_all_active")),
            ft.PopupMenuItem(content=tr("Restore cancelled", "恢复已取消任务", "キャンセルを元に戻す"), icon=AppIcon.UNDO,
                             on_click=lambda _e: shell.page.run_task(run, "restore_all_cancelled")),
            ft.PopupMenuItem(content=tr("Clear completed", "清除已完成", "完了を消去"), icon=AppIcon.CLEAN,
                             on_click=lambda _e: shell.page.run_task(run, "clear_completed")),
        ],
    )


@ft.component
def LogButton():
    shell = use_shell()
    log = shell.tasks.log
    subscribe(log)
    icon = ft.Icon(AppIcon.LOG, badge=ft.Badge(small_size=Space.SM) if log.unseen_errors else None)
    return ft.IconButton(icon=icon, tooltip=tr("Log", "运行日志", "ログ"),
                         on_click=lambda _e: shell.open(routes.route(routes.DOWNLOADS, "log")))


@ft.component
def DownloadsPage(destination: str, path: str):
    shell = use_shell()
    route = routes.parse(path)
    if route.parts[:1] == ("log",):
        return LogPage()
    if route.parts[:1] == (routes.WAITING,) and len(route.parts) > 1:
        return WaitingPage(route.parts[1], key=route.parts[1])
    compact = shell.state.layout.width_class == layout.WIDTH_COMPACT
    query = ft.TextField(
        hint_text=tr("Filter tasks", "筛选任务", "タスクを絞り込み"),
        prefix_icon=AppIcon.FILTER,
        dense=True,
        width=None if compact else 240,
        expand=True if compact else None,
        value=shell.tasks.index.query,
        on_change=lambda e: shell.tasks.set_query(e.control.value or ""),
    )
    tools = ft.Row(
        spacing=Space.MD,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[ft.Container(expand=True, content=TaskTabs()), *([] if compact else [query])],
    )
    body = ft.Column(
        expand=True,
        spacing=Space.MD,
        controls=[OfflineBanner(), LinkBar(), StagingCard(), tools, *([ft.Row([query])] if compact else []), TaskList()],
    )
    return PageFrame(
        title=routes.label(routes.DOWNLOADS),
        body=body,
        actions=[LogButton(), _bulk_menu(shell)],
        max_width=layout.MAX_WIDTH_LIST_DETAIL,
    )


@ft.component
def LogPage():
    shell = use_shell()
    log = shell.tasks.log
    subscribe(log)

    def seen() -> None:
        if log.unseen_errors:
            log.unseen_errors = 0

    ft.use_effect(seen, [len(log.lines)])
    palette = palette_for(shell.page)
    lines = log.lines[-500:]
    body = ft.Container(
        expand=True,
        bgcolor=palette.lowest,
        border_radius=Radius.CARD,
        padding=Space.MD,
        content=ft.ListView(
            expand=True,
            auto_scroll=True,
            controls=[ft.Text(line, style=text_style(TYPE.meta), selectable=True) for line in lines]
            or [ft.Text(tr("Logs will appear here…", "操作日志将显示在此…", "ログはここに表示されます…"), style=text_style(TYPE.meta))],
        ),
    )
    return PageFrame(title=tr("Log", "运行日志", "ログ"), body=body, max_width=layout.MAX_WIDTH_LIST_DETAIL)
