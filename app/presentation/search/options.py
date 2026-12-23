"""What the search controls offer: sources, scopes, sorts, hints and the result summary.

Shared by both interfaces; the wording and the rules about which endpoint
accepts which order live here, the widgets only show them.
"""
from __future__ import annotations

from ...core import asmr, dlsite, hanime1, mediaserver, providers, site as sites
from ...core.search.query_params import playlist_reference, profile_reference
from ...i18n import tr

SOURCE_IWARA = providers.IWARA
SOURCE_ORENO3D = providers.ORENO3D
# Sites searched with options of their own: never through Oreno3D, and without Iwara's result filter.
OWN_SEARCH = frozenset({hanime1.SOURCE, *providers.AUDIO_WORKS, *providers.MEDIA_SERVERS})


def source_label(source: str, *, short: bool = False) -> str:
    if source in mediaserver.KINDS:
        return mediaserver.label(source)
    if source == asmr.SOURCE:
        return asmr.site_name()
    if source == dlsite.SOURCE:
        return dlsite.LABEL
    if source == hanime1.SOURCE:
        return "Hanime1" if short else "Hanime1 (18+)"
    if source == SOURCE_ORENO3D:
        return "Oreno3D" if short else tr("Oreno3D online search", "Oreno3D 在线搜索", "Oreno3Dオンライン検索")
    return "Iwara" if short else tr("Iwara live API", "Iwara 实时 API", "IwaraライブAPI")


def oreno3d_available() -> bool:
    """Oreno3D indexes iwara.tv only."""
    return sites.configured_site() != sites.SITE_AI


def source_tooltip() -> str:
    if not oreno3d_available():
        return tr("Search source (Oreno3D only covers iwara.tv)", "数据源（Oreno3D 只收录 iwara.tv）", "検索ソース（Oreno3D は iwara.tv のみ）")
    return tr("Search source", "数据源", "検索ソース")


def scope_items(source: str = "") -> list[tuple[str, str]]:
    if source in mediaserver.KINDS:
        return [
            (tr("Videos", "视频", "動画"), "videos"),
            (tr("Series & folders", "剧集与文件夹", "シリーズ・フォルダー"), "playlists"),
            (tr("People", "人物", "人物"), "authors"),
        ]
    if source in providers.AUDIO_WORKS:
        return [
            (tr("Works", "作品", "作品"), "videos"),
            (tr("Circles & voice actors", "社团与声优", "サークル・声優"), "authors"),
            (tr("Tags", "标签", "タグ"), "tags"),
        ]
    return [
        (tr("Videos", "视频", "動画"), "videos"),
        (tr("Images", "图片", "画像"), "images"),
        (tr("Authors", "作者", "作者"), "authors"),
        (tr("Tags", "标签搜索", "タグ検索"), "tags"),
        (tr("Playlists", "播放列表", "プレイリスト"), "playlists"),
    ]


def supported_scopes(source: str) -> set[str]:
    """Scopes the online source can answer."""
    if source == hanime1.SOURCE:
        return {"videos"}
    if source in mediaserver.KINDS:
        return {"videos", "playlists", "authors"}
    if source in providers.AUDIO_WORKS:
        return {"videos", "authors", "tags"}
    if source == SOURCE_ORENO3D:
        return {"videos", "tags"}
    return {"videos", "images", "authors", "tags", "playlists"}


def kind_label(kind: str) -> str:
    """DLsite Play's kinds of audio work."""
    from ...core.dlsite.models import MUSIC

    return tr("Music", "音乐", "音楽") if kind == MUSIC else tr("Voice & ASMR", "音声", "ボイス・ASMR")


def sort_choices(source: str, scope: str, keyword: str) -> list[tuple[str, str]]:
    """Only the orders the selected endpoint accepts."""

    iwara = source == SOURCE_IWARA
    keyword = str(keyword or "").strip()
    newest = (tr("Newest", "最新", "新着"), "date")
    relevance = (tr("Relevance", "相关度", "関連度"), "relevance")
    views = (tr("Most viewed", "播放最多", "再生数順"), "views")
    likes = (tr("Most liked", "点赞最多", "いいね順"), "likes")
    if source in mediaserver.KINDS:
        from ...core.mediaserver.search import sort_choices as server_sorts

        if scope == "authors":
            return [(tr("Name", "名称", "名前"), "name")]
        return server_sorts(keyword)
    if source == hanime1.SOURCE:
        return [
            (tr("Latest uploads", "最新上传", "新規投稿"), "date"),
            (tr("New releases", "最新发行", "新作"), "release"),
            (tr("Today", "日榜", "デイリー"), "daily"),
            (tr("This week", "周榜", "週間"), "weekly"),
            (tr("This month", "月榜", "月間"), "monthly"), views,
            (tr("Top rated", "好评比例", "高評価率"), "ratio"),
            (tr("Longest", "时长最长", "再生時間順"), "duration"),
            (tr("Watching now", "大家在看", "視聴中の動画"), "watching"),
        ]
    if source in providers.AUDIO_WORKS and scope == "authors":
        return [(tr("Most works", "作品最多", "作品数順"), "date")]
    if source == dlsite.SOURCE:
        return [
            (tr("Recently bought", "最近购买", "購入日順"), "bought"),
            (tr("Release date", "发售日期", "発売日"), "release"),
            (tr("Title", "标题", "タイトル"), "title"),
            (tr("Circle", "社团", "サークル"), "circle"),
            (tr("Random", "随机", "ランダム"), "random"),
        ]
    if source == asmr.SOURCE:
        return [
            (tr("Newly added", "最新收录", "新着収録"), "create_date"),
            *([(tr("Popular", "热门推荐", "人気"), "popular")]
              if not keyword and scope == "videos" and not asmr.is_custom() else []),
            (tr("Release date", "发售日期", "発売日"), "release"),
            (tr("Most downloaded", "销量最多", "販売数順"), "dl_count"),
            (tr("Top rated", "评分最高", "評価順"), "rate_average_2dp"),
            (tr("Most reviewed", "评论最多", "レビュー数順"), "review_count"),
            (tr("Random", "随机", "ランダム"), "random"),
        ]
    if iwara and scope in {"images", "videos"} and keyword:
        return [newest, relevance, views, likes]  # native /search for videos and images
    if iwara and (
        (scope == "authors" and not profile_reference(keyword))
        or (scope == "playlists" and not playlist_reference(keyword))
    ):
        return [newest, relevance]  # native user and playlist search
    return [
        newest,
        (tr("Trending", "趋势", "トレンド"), "trending"),
        (tr("Popularity", "热度", "人気"), "popularity"),
        views,
        likes,
    ]


def keyword_placeholder(scope: str) -> str:
    if scope == "authors":
        return tr("Author name, @username or profile URL…", "输入作者名称、@用户名或主页链接…", "作者名、@ユーザー名、プロフィールURL…")
    if scope == "images":
        return tr("Image keywords (blank to browse)…", "输入图片关键词（留空浏览）…", "画像のキーワード（空欄で一覧）…")
    if scope == "tags":
        return tr("Type a tag, select a candidate, then add another…", "输入标签，选择候选后可继续添加…", "タグを入力し、候補選択後に続けて追加…")
    if scope == "playlists":
        return tr("Playlist keywords, ID or URL…", "输入播放列表关键词、ID 或链接…", "プレイリストのキーワード、ID、URL…")
    return tr("Keywords or titles…", "输入关键词或标题…", "キーワードまたはタイトル…")


def scope_hint(scope: str, source: str) -> str:
    """What the keyword box does for ``scope`` (a tooltip or a line under it)."""

    if source in mediaserver.KINDS:
        name = mediaserver.label(source)
        if scope == "authors":
            return tr(f"Find people (cast and crew) on {name} by name; open one to list their titles.",
                      f"按名称查找 {name} 上的人物（演员与职员），点开即可列出其作品。",
                      f"{name} の人物（キャスト・スタッフ）を名前で探します。開くと作品を一覧します。")
        if scope == "playlists":
            return tr(f"Series, collections, albums, playlists and folders on {name} whose name holds the words.",
                      f"按名称查找 {name} 上的剧集、合集、专辑、播放列表和文件夹。",
                      f"{name} のシリーズ・コレクション・アルバム・プレイリスト・フォルダーを名前で探します。")
        return tr(f"Titles on {name} whose name holds the words; leave blank to list everything, newest first.",
                  f"按名称搜索 {name} 上的条目；留空则按添加时间列出全部。",
                  f"{name} の項目を名前で検索します。空欄なら新しい順にすべて表示します。")
    if source == dlsite.SOURCE:
        if scope == "authors":
            return tr("Circles and voice actors with works you bought, the most first; open one to list them.",
                      "已购作品的社团和声优，按作品数量排列；点开即可列出其作品。",
                      "購入した作品のサークルと声優を作品数順に表示します。開くと作品を一覧します。")
        if scope == "tags":
            return tr("Bought works with every tag entered (separate tags with commas).",
                      "查找同时带有所填标签的已购作品（多个标签用逗号分隔）。",
                      "入力したすべてのタグを持つ購入済み作品を探します（カンマ区切り）。")
        return tr("Searches the audio works you bought: title, RJ code, circle, voice actor, series or tag. "
                  "Leave blank to list them all.",
                  "在已购音声中查找标题、RJ 号、社团、声优、系列或标签；留空则列出全部。",
                  "購入した音声作品をタイトル、RJ 番号、サークル、声優、シリーズ、タグで探します。空欄ならすべて表示します。")
    if source == asmr.SOURCE:
        if scope == "authors":
            return tr("Find circles and voice actors by name; open one to list their works.",
                      "按名称查找社团和声优，点开即可列出其作品。",
                      "名前でサークルと声優を探します。開くと作品を一覧します。")
        if scope == "tags":
            return tr("Works with every tag entered (separate tags with commas). Pick a suggestion to fill in a name.",
                      "查找同时带有所填标签的作品（多个标签用逗号分隔），可点候选补全名称。",
                      "入力したすべてのタグを持つ作品を探します（カンマ区切り）。候補から名前を補完できます。")
        return tr("Title, RJ code or ASMR.one link. Conditions such as $va:name$ or $-tag:name$ also work; "
                  "leave blank to browse.",
                  "输入标题、RJ 号或 ASMR.one 链接；也支持 $va:声优名$、$-tag:排除标签$ 等条件。留空可直接浏览。",
                  "タイトル、RJ 番号、ASMR.one のリンクで検索します。$va:声優名$ や $-tag:除外タグ$ も使えます。空欄で一覧を表示します。")
    if source == hanime1.SOURCE:
        return tr("Enter a keyword, creator or Hanime1 video or search link. Leave blank to browse.",
                  "输入关键词、作者，或粘贴 Hanime1 视频、搜索页链接。留空可直接浏览。",
                  "キーワード、作者名、Hanime1 の動画・検索リンクで検索します。空欄で一覧を表示します。")
    if scope == "authors":
        return tr(
            "Searches Iwara users by name. Use @username or a profile URL to open one exact account.",
            "按名称搜索 Iwara 用户；输入 @用户名 或个人主页链接可直接定位到该账号。",
            "名前でIwaraユーザーを検索します。@ユーザー名またはプロフィールURLで特定のアカウントを開けます。",
        )
    if scope == "images":
        return tr(
            "Searches Iwara image posts; leave blank to browse them. Images can be viewed, but not queued for download.",
            "搜索 Iwara 图片作品，留空则浏览图片列表；图片可查看，但不能加入下载队列。",
            "Iwaraの画像投稿を検索します。空欄なら一覧を表示します。閲覧はできますが、ダウンロードキューには追加できません。",
        )
    if scope == "tags":
        if source == SOURCE_ORENO3D:
            return tr(
                "Mapped Iwara labels use typed numeric Oreno3D routes; unknown names fall back to keyword search. Multiple tags are matched by intersection. tag:<id>, origin:<id>, and character:<id> are also supported.",
                "已匹配的 Iwara 标签会自动转为对应的 Oreno3D 数字路由；未知名称回退到关键词搜索。多个标签会取交集；也支持 tag:<id>、origin:<id>、character:<id>。",
                "対応するIwaraラベルはOreno3Dの型付き数値ルートに変換し、未知名はキーワード検索に戻します。複数タグは共通結果を求めます。tag:<id>・origin:<id>・character:<id>にも対応します。",
            )
        return tr(
            "Search for all specified tags. Select suggestions or enter exact translated names separated by commas; names are converted to Iwara tag IDs.",
            "查找同时包含所选标签的视频。可选择候选或输入完整译名，用逗号分隔；提交时会转换为 Iwara 标签 ID。",
            "指定したすべてのタグを含む動画を検索します。候補または正確な翻訳名をカンマで区切って入力すると、IwaraタグIDに変換します。",
        )
    if scope == "playlists":
        return tr(
            "Searches playlists by title. Paste a playlist ID or iwara.tv/playlist/... URL to list its videos; double-click a playlist card to open it here.",
            "按标题搜索播放列表；粘贴播放列表 ID 或 iwara.tv/playlist/... 链接可直接列出其中视频，双击播放列表卡片也可在此打开。",
            "タイトルでプレイリストを検索します。プレイリストIDまたはiwara.tv/playlist/... URLで動画一覧を表示し、カードをダブルクリックしてもここで開けます。",
        )
    if source == SOURCE_IWARA:
        return tr(
            "Search text across Iwara. Keywords and tags are separate; use double quotes for an exact phrase. Leave blank to browse videos.",
            "在 Iwara 中搜索关键词，与标签搜索分开；精确短语可加双引号。留空则浏览视频列表。",
            "Iwara内のキーワード検索です。タグ検索とは別です。完全一致の語句は二重引用符で囲み、空欄なら動画一覧を表示します。",
        )
    return tr(
        "Oreno3D is only a search bridge. Opening a result resolves and shows the final Iwara page.",
        "Oreno3D 仅作为搜索桥接；打开结果时会解析并展示最终的 Iwara 页面。",
        "Oreno3Dは検索ブリッジのみです。結果を開くとIwaraのページを表示します。",
    )


def searching_text() -> str:
    return tr("Searching…", "搜索中…", "検索中…")


def enter_terms_text() -> str:
    return tr("Enter search terms", "请输入搜索条件", "検索条件を入力してください")


def failed_text(error: str) -> str:
    return tr(f"Search failed: {error}", f"搜索失败：{error}", f"検索失敗: {error}")


def found_text(scope: str, *, videos: int, authors: int, playlists: int, total: int | None, shown: int | None = None) -> str:
    """``Found 22 videos / 300 · 18 after filtering``."""

    suffix = f" / {total}" if total is not None else ""
    if scope == "authors":
        return tr(f"Found {authors} author(s){suffix}", f"找到 {authors} 位作者{suffix}", f"作者 {authors} 件{suffix}")
    if playlists:
        return tr(f"Found {playlists} playlist(s){suffix}", f"找到 {playlists} 个播放列表{suffix}", f"プレイリスト {playlists} 件{suffix}")
    filtered = tr(f" · {shown} after filtering", f" · 筛选后 {shown} 个", f" · 絞り込み後 {shown} 件") if shown is not None else ""
    if scope == "works":
        return tr(f"Found {videos} work(s){suffix}", f"找到 {videos} 部作品{suffix}", f"作品 {videos} 件{suffix}")
    if scope == "images":
        return tr(f"Found {videos} image post(s){suffix}", f"找到 {videos} 个图片作品{suffix}", f"画像 {videos} 件{suffix}") + filtered
    return tr(f"Found {videos} video(s){suffix}", f"找到 {videos} 个视频{suffix}", f"動画 {videos} 件{suffix}") + filtered


def keyword_route(keyword: str, scope: str, source: str, *, pinned: bool, auto_routed: bool) -> tuple[str | None, bool]:
    """Chinese video keywords go to Oreno3D; the next other search goes back.

    Returns ``(source to switch to or None, auto_routed afterwards)``.
    """

    from ...config import app_config
    from .keyword_language import is_chinese_keyword

    if source in OWN_SEARCH:
        return None, False
    if pinned or not oreno3d_available() or scope != "videos":
        return None, auto_routed
    chinese = bool(app_config.search_chinese_via_oreno3d) and is_chinese_keyword(keyword)
    if chinese and source == SOURCE_IWARA:
        return SOURCE_ORENO3D, True
    if not chinese and auto_routed:
        default = str(app_config.search_default_source or SOURCE_ORENO3D)
        if default == hanime1.SOURCE:
            default = SOURCE_IWARA  # the automatic switch only ever started at Iwara
        return (default if default != source else None), False
    return None, auto_routed


def routed_text() -> tuple[str, str]:
    return tr("Searching Oreno3D", "已改用 Oreno3D 搜索", "Oreno3D で検索"), tr(
        "Chinese keywords are searched with Oreno3D (see Settings › Search).",
        "中文关键词使用 Oreno3D 搜索（可在 设置 › 搜索 中关闭）。",
        "中国語キーワードは Oreno3D で検索します（設定 › 検索）。",
    )


def resolving_ids_text(current: int, total: int) -> str:
    return tr(f"Loading Iwara IDs {current}/{total}…", f"正在加载 Iwara ID {current}/{total}…", f"Iwara IDを読み込み中 {current}/{total}…")
