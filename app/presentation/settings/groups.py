"""Settings groups of the new interface, by what a setting is for (maintainer, 2026-11-26).

The Classic page keeps ``catalog.CATEGORIES``; the new page shows these
groups, built from the same card keys.  "About" holds the version, author,
licence, links and update checks.  Old links (a Classic category or a card
name) resolve through ``ALIASES``.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from ...core import hanime1
from ...i18n import tr

GROUP_KEY = "settings_group_v2"  # the group shown last


GENERAL, SITES = "general", "sites"


@dataclass(frozen=True)
class Group:
    key: str
    title: str
    summary: str
    cards: tuple[str, ...]
    desktop_only: bool = False
    section: str = GENERAL  # shared by every site, or one site's own page


def section_title(section: str) -> str:
    return {GENERAL: tr("General", "通用", "全般"), SITES: tr("Sites", "站点", "サイト")}.get(section, section)


def site_group(provider: str) -> str:
    """The settings page of a site (its account, quality and download folder)."""
    from ...core import providers

    return {providers.IWARA: "iwara", hanime1.SOURCE: "hanime1", providers.ASMR: "asmr",
            providers.DLSITE: "dlsite", providers.JELLYFIN: "jellyfin", providers.EMBY: "emby"}.get(provider, "iwara")


def groups() -> tuple[Group, ...]:
    """Every group in order; built on demand so the texts follow the language.

    Card keys are the shared ones, plus the new page's merged cards (``MERGED``).
    """
    return (
        Group("appearance", tr("Appearance", "外观", "外観"),
              tr("Theme, language and font", "主题、语言与字体", "テーマ・言語・フォント"),
              ("look",)),
        Group("browsing", tr("Browsing", "浏览", "閲覧"),
              tr("Site, content rating, the Home rows, clicks on covers and playback",
                 "站点、内容分级、首页栏目、点击封面的动作与播放",
                 "サイト・コンテンツ区分・ホームの欄・カバーのクリック・再生"),
              ("source", "home_layout", "card_clicks", "playback")),
        Group("privacy", tr("History and privacy", "历史与隐私", "履歴とプライバシー"),
              tr("The play history on this device and privacy mode", "本机播放历史与隐私模式",
                 "この端末の再生履歴とプライバシーモード"),
              ("play_history", "privacy_mode")),
        Group("network", tr("Network", "网络", "ネットワーク"),
              tr("Proxy and request pacing", "代理与请求节奏", "プロキシ・リクエスト間隔"),
              ("proxy", "request_policy")),
        Group("downloads", tr("Downloads", "下载", "ダウンロード"),
              tr("The download folder and a folder per site, the NAS, what a download does, concurrency and aria2",
                 "下载目录与按站点分文件夹、NAS、下载行为、并发与 aria2",
                 "保存先とサイト別フォルダー・NAS・ダウンロードの動作・同時実行・aria2"),
              ("download_dir", "nas", "paired_devices", "behavior", "concurrency", "download_policy", "aria2")),
        Group("storage", tr("Storage", "存储", "ストレージ"),
              tr("Data folder, caches, backup and logs", "数据目录、缓存、备份与日志",
                 "データフォルダー・キャッシュ・バックアップとログ"),
              ("data_paths", "home_cache", "maintenance")),
        Group("search", tr("Search", "搜索", "検索"),
              tr("Search engine, quick search, history, limits and tags", "搜索方式、快捷搜索、历史、数量上限与标签词典",
                 "検索方式・クイック検索・履歴・上限・タグ辞書"),
              ("search_engine", "search_history", "search_limit", "search_bridge")),
        Group("subscriptions", tr("Subscriptions", "订阅", "購読"),
              tr("Automatic refresh and subscribe prompts", "自动刷新与订阅提示", "自動更新と購読の確認"),
              ("subscription_automation", "subscription_prompt")),
        Group("system", tr("System", "系统", "システム"),
              tr("Window and startup, AI agents, FFmpeg and how hard covers and refreshes work",
                 "窗口与启动、AI 助手、FFmpeg、封面加载与刷新的并发",
                 "ウィンドウと起動・AI エージェント・FFmpeg・カバー読み込みと更新の同時実行"),
              ("window", "mcp", "ffmpeg", "cover_performance")),
        Group("shortcuts", tr("Keyboard shortcuts", "键盘快捷键", "キーボードショートカット"),
              tr("Shortcuts for every page and the app", "各页面与全局的快捷键", "各ページと全体のショートカット"),
              ("shortcuts",), desktop_only=True),
        Group("iwara", "Iwara", tr("Account, quality and its download folder", "账号、画质与下载文件夹",
                                   "アカウント・画質・保存フォルダー"),
              ("iwara_account", "iwara_media"), section=SITES),
        Group("hanime1", "Hanime1", tr("Turn it on, account, quality and its download folder",
                                       "启用、账号、画质与下载文件夹", "有効化・アカウント・画質・保存フォルダー"),
              ("hanime_site", "hanime_account", "hanime_media"), section=SITES),
        Group("asmr", "ASMR.one", tr("Turn it on, the server, account, formats and what a work's download takes",
                                     "启用、服务器、账号、格式与作品下载内容",
                                     "有効化・サーバー・アカウント・形式・作品のダウンロード内容"),
              ("asmr", "asmr_account"), section=SITES),
        Group("dlsite", "DLsite Play", tr("Turn it on, account and purchases", "启用、账号与已购作品",
                                          "有効化・アカウント・購入した作品"),
              ("dlsite", "dlsite_account"), section=SITES),
        Group("jellyfin", "Jellyfin", tr("Server, account, playback and its download folder", "服务器、账号、播放与下载文件夹",
                                         "サーバー・アカウント・再生・保存フォルダー"),
              ("jellyfin", "media_playback", "jellyfin_downloads"), section=SITES),
        Group("emby", "Emby", tr("Server, account, playback and its download folder", "服务器、账号、播放与下载文件夹",
                                 "サーバー・アカウント・再生・保存フォルダー"),
              ("emby", "media_playback", "emby_downloads"), section=SITES),
        Group("about", tr("About", "关于", "情報"),
              tr("Version, author, licence, updates and feedback", "版本、作者、许可、更新与问题反馈",
                 "バージョン・作者・ライセンス・更新・フィードバック"),
              ("about", "feedback")),
    )


# The new page merges small related cards into one (no title repeated as the row below it).
MERGED = {
    "look": ("appearance", "language", "font"),
    "source": ("site", "rating"),
    "about": ("about", "updates"),
    # The Classic sign-in and quality cards follow the site; here each site's page has its own.
    "iwara_account": ("account",),
    "iwara_media": ("quality",),
}


def shared_cards(group: Group) -> tuple[str, ...]:
    """A group's cards as the shared (Classic) card keys, merged cards expanded."""
    return tuple(card for key in group.cards for card in MERGED.get(key, (key,)))


def card_titles(*, hanime: bool = False) -> dict[str, tuple[str, ...]]:
    """The titles each card of the new page shows (a merged card: each part's), for the settings search."""
    from ..search.history_entries import management_label
    from ..search.presets import quick_label, saved_label
    from .texts import stext

    about, feedback = about_texts(), feedback_texts()
    folder = tr("Download folder", "下载文件夹", "保存フォルダー")
    titles = {
        "look": (stext("appearance"), stext("font"), stext("interface_language")),
        "source": (stext("site"), about["rating_title"]),
        "asmr": ("ASMR.one", tr("Audio works", "音声", "音声作品"), tr("Mirror", "镜像", "ミラー")),
        "asmr_account": ("ASMR.one", stext("account_login")),
        "dlsite": ("DLsite Play", tr("Audio works", "音声", "音声作品")),
        "dlsite_account": ("DLsite Play", stext("account_login"), tr("Purchases", "已购作品", "購入した作品")),
        "iwara_account": ("Iwara", stext("account_login")),
        "iwara_media": ("Iwara", stext("preferred_quality"), stext("streaming_quality"), folder),
        "hanime_site": ("Hanime1", "18+"),
        "hanime_account": ("Hanime1", stext("account_login")),
        "hanime_media": ("Hanime1", stext("preferred_quality"), stext("streaming_quality"), folder),
        "jellyfin": ("Jellyfin", tr("Media servers", "媒体服务器", "メディアサーバー")),
        "jellyfin_downloads": ("Jellyfin", folder),
        "emby": ("Emby", tr("Media servers", "媒体服务器", "メディアサーバー")),
        "emby_downloads": ("Emby", folder),
        "media_playback": (tr("Skip intro", "跳过片头", "イントロをスキップ"), tr("Next episode", "下一集", "次のエピソード"),
                           tr("Subtitles", "字幕", "字幕")),
        "home_layout": (stext("home_rows"),),
        "card_clicks": (stext("clicking_results"),),
        "playback": (stext("video_playback"),),
        "play_history": (tr("Play history", "播放历史", "再生履歴"), tr("Continue", "继续观看", "続きから")),
        "privacy_mode": (tr("Privacy mode", "隐私模式", "プライバシーモード"),
                         tr("Recent apps", "最近任务", "最近のアプリ")),
        "account": (stext("account_login"),),
        "proxy": (stext("proxy"),),
        "request_policy": (stext("request_pacing"),),
        "nas": (tr("IwaraTool on a NAS", "NAS 上的 IwaraTool", "NAS の IwaraTool"), "NAS"),
        "paired_devices": (tr("Paired devices", "已配对的设备", "ペアリング済みの端末"),),
        "quality": (stext("preferred_quality"),),
        "behavior": (stext("download_behavior"),),
        "concurrency": (stext("concurrent_downloads"),),
        "download_policy": (stext("download_policy"),),
        "aria2": ("Aria2 RPC",),
        "download_dir": (stext("download_directory"),),
        "data_paths": (stext("local_data_paths"),),
        "home_cache": (stext("home_cache"),),
        "maintenance": (stext("backup_logs"),),
        "search_engine": (stext("search_engine"),),
        "search_history": (stext("search_history"), quick_label(), saved_label(), management_label()),
        "search_limit": (stext("search_download_limit"),),
        "search_bridge": (stext("oreno3d_iwara_search_loading"),),
        "subscription_automation": (stext("subscription_automation"),),
        "subscription_prompt": (stext("download_subscription_prompt"),),
        "window": (stext("window_startup"),),
        "ffmpeg": ("FFmpeg",),
        "mcp": ("MCP", tr("AI agents", "AI 助手", "AI エージェント"), "Claude"),
        "cover_performance": (stext("refresh_and_cover_performance"),),
        "shortcuts": (stext("keyboard_shortcuts"),),
        "about": (about["title"], stext("github_release_updates")),
        "feedback": (feedback["title"],),
    }
    if hanime1.available():
        titles["source"] += ("Hanime1",)
    if hanime:
        titles["home_layout"] = (tr("Hanime1 home", "Hanime1 首页", "Hanime1 ホーム"),
                                 tr("Category", "分类", "カテゴリー"), tr("Chart", "榜单", "ランキング"))
        titles["home_layout"] += (stext("home_rows"), tr("Subscriptions", "订阅", "購読"))
    return titles


def search(query: str, shown: list[tuple[Group, str]], *, hanime: bool = False) -> list[tuple[Group, str]]:
    """The ``(group, card)`` pairs whose card title or group title holds every word of ``query``."""
    words = query.casefold().split()
    if not words:
        return []
    titles = card_titles(hanime=hanime)
    found = []
    for group, card in shown:
        text = " ".join((*titles.get(card, ()), group.title)).casefold()
        if all(word in text for word in words):
            found.append((group, card))
    return found


# Classic categories and card names → the group that holds them now.
ALIASES = {
    "general": "appearance", "home": "browsing", "tools": "system",
    # Cards that moved to a site's page (the account and quality follow the site in ``SettingsPage``).
    "media_servers": "jellyfin",
    **{card: g.key for g in groups() for card in shared_cards(g) if card != g.key},
}


# Cards this host cannot use (the WebAssembly page: no downloads, proxy, ffmpeg…), set at start-up.
_HIDDEN_CARDS: set[str] = set()


def hide_cards(keys) -> None:
    _HIDDEN_CARDS.update(keys)


def card_shown(key: str) -> bool:
    return key not in _HIDDEN_CARDS


_IWARA_ONLY = {"subscription_automation", "subscription_prompt", "request_policy", "home_cache",
               "search_engine", "search_bridge"}


def _hanime_group(group: Group) -> Group:
    summaries = {
        "browsing": tr("Site, Hanime1 home rows and playback", "站点、Hanime1 首页栏目与播放",
                       "サイト・Hanime1 ホームの行・再生"),
        "search": tr("Quick search, history and limits", "快捷搜索、搜索历史与数量上限", "クイック検索・履歴・件数制限"),
        "system": tr("Window, startup, FFmpeg and cover loading", "窗口与启动、FFmpeg 和封面加载",
                     "ウィンドウ・起動・FFmpeg・カバー読み込み"),
    }
    return replace(group, summary=summaries.get(group.key, group.summary),
                   cards=tuple(c for c in group.cards if c not in _IWARA_ONLY))


def visible(*, desktop: bool, hanime: bool = False) -> tuple[Group, ...]:
    """Groups to list: desktop-only ones only on the desktop, and none whose cards are all hidden."""
    all_groups = groups()
    if hanime:
        all_groups = tuple(_hanime_group(g) for g in all_groups)
    return tuple(g for g in all_groups if (desktop or not g.desktop_only) and any(map(card_shown, g.cards))
                 and (g.key != "hanime1" or hanime1.available()))


def find(key: str, *, desktop: bool = True, hanime: bool = False) -> Group | None:
    key = ALIASES.get(key, key)
    return next((g for g in visible(desktop=desktop, hanime=hanime) if g.key == key), None)


REPOSITORY_URL = "https://github.com/Moeary/IwaraTool"
RELEASES_URL = REPOSITORY_URL + "/releases"
AUTHOR = "Moeary"
LICENCE = "MIT"


def about_lines() -> list[tuple[str, str]]:
    """``(label, value)`` rows of the About card (the version is added by the page)."""
    return [
        (tr("Author", "作者", "作者"), AUTHOR),
        (tr("Licence", "许可", "ライセンス"), LICENCE),
        (tr("Source code", "源代码", "ソースコード"), REPOSITORY_URL),
    ]


def new_issue_url(template: str, **fields: str) -> str:
    """A new issue on GitHub from ``.github/ISSUE_TEMPLATE/<template>``, its fields (by ``id``) filled in."""
    from urllib.parse import urlencode

    query = {"template": template, **{key: value for key, value in fields.items() if value}}
    return f"{REPOSITORY_URL}/issues/new?{urlencode(query)}"


def feedback_texts() -> dict[str, str]:
    return {
        "title": tr("Feedback", "问题反馈", "フィードバック"),
        "description": tr(
            "Report a problem or suggest a feature on GitHub. The report starts with the version, platform and "
            "settings filled in; diagnostics and exported logs leave out your account, tokens and user name.",
            "在 GitHub 上报告问题或提出建议。报告问题时会自动填好版本、平台和设置；诊断信息与导出的日志不含账号、令牌和用户名。",
            "GitHub で問題を報告したり機能を提案したりします。報告にはバージョン・プラットフォーム・設定が入力済みです。"
            "診断情報と書き出したログにはアカウント・トークン・ユーザー名は含まれません。"),
        "report": tr("Report a problem", "报告问题", "問題を報告"),
        "suggest": tr("Suggest a feature", "功能建议", "機能を提案"),
        "copy": tr("Copy diagnostics", "复制诊断信息", "診断情報をコピー"),
        "export": tr("Export logs", "导出日志包", "ログを書き出す"),
        "copied": tr("Diagnostics copied", "诊断信息已复制", "診断情報をコピーしました"),
        "copied_hint": tr("Paste it into the issue, a forum post or a chat.", "可粘贴到 issue、论坛帖或聊天中。",
                          "issue・掲示板・チャットに貼り付けられます。"),
        "opened": tr("Opened the report on GitHub", "已在 GitHub 打开问题报告", "GitHub で報告を開きました"),
        "opened_hint": tr("To attach logs, use Export logs here and drop the zip into the Logs field.",
                          "如需附上日志，可点这里的「导出日志包」，把 zip 拖进「日志」一栏。",
                          "ログを添付するには、ここの「ログを書き出す」で作った zip を「ログ」欄にドロップしてください。"),
        "export_title": tr("Save logs", "保存日志包", "ログを保存"),
        "exported": tr("Logs saved", "日志包已保存", "ログを保存しました"),
    }


def about_texts() -> dict[str, str]:
    return {
        "title": tr("About IwaraTool", "关于 IwaraTool", "IwaraTool について"),
        "version": tr("Version", "版本", "バージョン"),
        "tagline": tr("Browse, download and organize Iwara videos.", "浏览、下载与整理 Iwara 视频。",
                      "Iwara の動画を閲覧・保存・整理します。"),
        "repository": tr("GitHub", "GitHub 仓库", "GitHub"),
        "releases": tr("Releases", "版本发布页", "リリース"),
        "rating_title": tr("Content rating", "内容分级", "コンテンツ区分"),
        "rating_help": tr("Which works Home, Search and author pages show. The button at the top of the sidebar shows and switches it too.",
                          "首页、搜索与作者页显示哪些作品。侧栏顶部的按钮也显示并切换当前分级。",
                          "ホーム・検索・作者ページに表示する作品。サイドバー上部のボタンでも確認・切り替えできます。"),
    }
