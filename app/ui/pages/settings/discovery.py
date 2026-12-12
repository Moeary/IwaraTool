"""Search engine, history and Iwara subscription preferences."""
from __future__ import annotations

import asyncio

import flet as ft

from ....config import app_config
from ....core import hanime1
from ....core.rules import rule_store
from ....i18n import tr
from ....presentation.search.history_entries import management_label
from ....presentation.search.presets import quick_label, saved_label
from ....presentation.settings import values as sv
from ....presentation.settings.texts import stext
from ...components.quick_search import open_quick_search
from ...components.search_history import open_history
from ...icons import AppIcon
from ...services.notify import notice
from ...stores.app_state import subscribe, use_shell
from .common import emit_setting, is_compact
from .rows import buttons, card, dropdown, number_field, row, switch_row, use_refresh


@ft.component
def SearchEngineCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()
    options = [("iwara", stext("iwara_live_api")), ("oreno3d", stext("oreno3d_online_search"))]
    default_iwara = app_config.search_default_source if app_config.search_default_source != hanime1.SOURCE else "iwara"

    def chinese(value: bool) -> None:
        app_config.search_chinese_via_oreno3d = value
        refresh()

    controls = [
        row(page, "Iwara · " + stext("main_search_engine"), dropdown(default_iwara, options,
                                                        lambda v: (sv.set_search_source(v), refresh()), width=220),
            compact=is_compact(shell)),
        switch_row(page, stext("search_chinese_keywords_with_oreno3d"), bool(app_config.search_chinese_via_oreno3d), chinese,
                   help=stext("iwara_s_own_search_rarely_matches")),
    ]
    return card(page, stext("search_engine"), controls)


@ft.component
def SearchHistoryCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()

    def auto(value: bool) -> None:
        shell.search.set_auto(value)
        refresh()

    history = shell.search.history
    subscribe(shell.search.state)

    async def resize(value):
        await history.resize(sv.parse_int(value, current=history.limit, low=1, high=100))
        refresh()

    info = (tr("History is shown by site and shares one limit. Clearing or trimming it keeps your saved searches.",
               "历史记录按站点显示，条数上限由各站共用。清空记录或调低上限不会删除常用搜索。",
               "履歴はサイト別に表示され、上限は全サイト共通です。履歴を消去したり上限を下げたりしても、保存した検索は残ります。") if history.persistent else
            tr("Saved searches and history are kept by site for this session only.",
               "常用搜索和历史记录按站点分开，仅在本次会话中保留。", "保存した検索と履歴はサイト別に、このセッションでのみ保持されます。"))
    return card(page, f"{saved_label()} · {stext('search_history')}", [
        row(page, stext("remembered_searches"), number_field(
            history.limit, lambda t: page.run_task(resize, t), suffix=stext("items_1_100"),
            width=160, key=f"hist:{tick}"), compact=is_compact(shell)),
        buttons(ft.OutlinedButton(content=quick_label(), icon=AppIcon.QUICK_SEARCH,
                                  on_click=lambda _e: open_quick_search(shell)),
                ft.OutlinedButton(content=management_label(), icon=AppIcon.HISTORY,
                                  disabled=not shell.search.recent(), on_click=lambda _e: open_history(shell))),
        switch_row(page, stext("search_when_source_scope_or_sort"), shell.search.auto_enabled, auto),
    ], description=info)


@ft.component
def SearchLimitCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()

    def toggle(value: bool) -> None:
        app_config.search_limit_enabled = value
        refresh()

    return card(page, stext("search_download_limit"), [
        switch_row(page, stext("search_download_limit"), app_config.search_limit_enabled, toggle),
        row(page, stext("max_videos"), number_field(max(1, app_config.search_limit_count),
                                                    lambda t: (sv.set_search_limit_count(t), refresh()),
                                                    disabled=not app_config.search_limit_enabled, key=f"limit:{tick}"),
            compact=is_compact(shell)),
    ])


@ft.component
def SearchBridgeCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()
    status, set_status = ft.use_state("")
    busy, set_busy = ft.use_state(False)
    modes = [("eager", stext("background_pre_resolve")), ("on_demand", stext("on_click_or_download"))]
    workers = [(str(n), str(n)) for n in range(sv.RESOLUTION_WORKERS_RANGE[0], sv.RESOLUTION_WORKERS_RANGE[1] + 1)]

    async def update_tags() -> None:
        set_busy(True)
        set_status(stext("updating"))
        try:
            result = await asyncio.to_thread(shell.manager.update_search_tag_dictionary)
        except Exception as exc:
            result = (0, str(exc))
        set_busy(False)
        ok, line, title, log = sv.tag_dictionary_result(result)
        set_status(line)
        emit_setting("log_message", log)
        notice(page, "success" if ok else "warning", title, line if ok else log.removeprefix("[Tags] "))

    return card(page, stext("oreno3d_iwara_search_loading"), [
        row(page, stext("refresh_localized_search_tags"), ft.OutlinedButton(
            content=stext("update_tags"), icon=AppIcon.SYNC, disabled=busy, on_click=lambda _e: page.run_task(update_tags)),
            help=status, compact=is_compact(shell)),
        row(page, stext("resolve_timing"), dropdown(sv.resolution_mode(), modes,
                                                    lambda v: (sv.set_resolution_mode(v), refresh()), width=220),
            compact=is_compact(shell)),
        row(page, stext("oreno3d_id_concurrency"), dropdown(str(sv.resolution_workers()), workers,
                                                            lambda v: (sv.set_resolution_workers(v), refresh()), width=120),
            compact=is_compact(shell)),
    ])


@ft.component
def SubscriptionAutomationCard():
    shell = use_shell()
    page = shell.page
    tick, refresh = use_refresh()
    cfg = app_config
    rules = [(str(r.get("id", "")), str(r.get("name", "") or "")) for r in rule_store.list_available()]

    def put(name: str, value) -> None:
        setattr(cfg, name, value)
        sv.background_changed(shell.manager)
        refresh()

    def refresh_now(_e) -> None:
        from ....core.background_services import background_service

        background_service.refresh_subscriptions_now()
        notice(page, "info", stext("refresh_queued"), duration_ms=2000)

    interval = cfg.subscription_refresh_interval_minutes
    return card(page, stext("subscription_automation"), [
        switch_row(page, stext("subscription_automation"), cfg.subscription_auto_refresh_enabled,
                   lambda v: put("subscription_auto_refresh_enabled", v)),
        row(page, stext("refresh_interval"), number_field(interval, lambda t: put(
            "subscription_refresh_interval_minutes", sv.parse_int(t, current=interval, low=sv.REFRESH_INTERVAL_RANGE[0],
                                                                  high=sv.REFRESH_INTERVAL_RANGE[1])),
            suffix=stext("min").strip(), key=f"interval:{tick}"), compact=is_compact(shell)),
        switch_row(page, stext("desktop_notifications"), cfg.desktop_notifications_enabled,
                   lambda v: put("desktop_notifications_enabled", v)),
        switch_row(page, stext("auto_queue_rule_matches"), cfg.subscription_auto_enqueue_enabled,
                   lambda v: put("subscription_auto_enqueue_enabled", v)),
        switch_row(page, stext("auto_queued_videos_also_wait_for"), bool(cfg.subscription_auto_enqueue_confirm),
                   lambda v: put("subscription_auto_enqueue_confirm", v)),
        row(page, stext("matching_rule"), dropdown(sv.auto_enqueue_rule_id(), rules,
                                                   lambda v: put("subscription_auto_enqueue_rule_id", v), width=240),
            compact=is_compact(shell)),
        buttons(ft.OutlinedButton(content=stext("refresh_now"), icon=AppIcon.SYNC, on_click=refresh_now)),
    ])


@ft.component
def SubscriptionPromptCard():
    shell = use_shell()
    page = shell.page
    _tick, refresh = use_refresh()
    options = list(zip(sv.SUBSCRIPTION_PROMPT_MODES, (stext("ask_every_time"), stext("always_add"), stext("never_ask"))))
    mode = app_config.subscription_prompt_mode if app_config.subscription_prompt_mode in sv.SUBSCRIPTION_PROMPT_MODES else "ask"

    def put(value: str) -> None:
        app_config.subscription_prompt_mode = value
        refresh()

    return card(page, stext("download_subscription_prompt"), [
        row(page, stext("download_subscription_prompt"), dropdown(mode, options, put, width=200), compact=is_compact(shell)),
    ], description=stext("when_a_download_input_is_an"))
