"""Labels and local tag lookup for Hanime1. Requests always use the site's original strings."""
from __future__ import annotations

from ...core.hanime1.catalog import DATES
from ...i18n import tr

# Search suggestions in both Chinese scripts for common words in the site's labels.
_CHINESE = str.maketrans({
    "屬": "属", "關": "关", "係": "系", "設": "设", "場": "场", "劇": "剧", "體": "体", "顏": "颜",
    "畫": "画", "動": "动", "轉": "转", "譯": "译", "聲": "声", "優": "优",
    "風": "风", "學": "学", "園": "园", "樂": "乐", "電": "电", "腦": "脑", "遊": "游", "戲": "戏",
    "師": "师", "貓": "猫", "髮": "发", "長": "长", "雙": "双", "馬": "马", "鏡": "镜", "異": "异",
    "愛": "爱", "裝": "装", "頭": "头", "獸": "兽", "靈": "灵", "蘿": "萝", "現": "现", "實": "实",
    "時": "时", "藍": "蓝", "綠": "绿", "紅": "红", "銀": "银", "國": "国", "語": "语", "間": "间",
    "無": "无", "碼": "码", "戰": "战", "機": "机", "擬": "拟", "寫": "写", "辦": "办", "車": "车",
    "麵": "面", "裏": "里", "預": "预", "於": "于", "龍": "龙", "騎": "骑", "劍": "剑", "術": "术",
})


def match_tag(tag: str, query: str) -> bool:
    return query.strip().casefold().translate(_CHINESE) in tag.casefold().translate(_CHINESE)


def genre_label(genre: str) -> str:
    if not genre:
        return tr("All categories", "全部分类", "すべてのカテゴリー")
    return {
        "裏番": tr("OVA", "里番", "裏番"),
        "泡麵番": tr("Shorts", "泡面番", "ショートアニメ"),
        "2D動畫": tr("2D animation", "2D 动画", "2D アニメ"),
        "AI生成": tr("AI-generated", "AI 生成", "AI 生成"),
        "新番預告": tr("Trailers", "新番预告", "新作予告"),
    }.get(genre, genre)


def date_label(value: str) -> str:
    relative = (
        tr("Last 24 hours", "近 24 小时", "過去 24 時間"), tr("Last 2 days", "近 2 天", "過去 2 日"),
        tr("Last week", "近 1 周", "過去 1 週間"), tr("Last month", "近 1 个月", "過去 1 か月"),
        tr("Last 3 months", "近 3 个月", "過去 3 か月"), tr("Last year", "近 1 年", "過去 1 年"),
    )
    if value in DATES:
        return relative[DATES.index(value)]
    return value or tr("Any date", "不限日期", "全期間")


def duration_label(value: str) -> str:
    if not value:
        return tr("Any length", "不限时长", "すべての長さ")
    minutes = value.split(" 分鐘")[0].replace(" - ", "–")
    unit = tr("min", "分钟", "分")
    return f"{minutes} {unit}" + ("+" if value.endswith("+") else "")
