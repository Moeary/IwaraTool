"""Texts of the page that adds audio folders to the library."""
from __future__ import annotations

from ...core.asmr import folder_import
from ...core.asmr.folder_import import Candidate, Outcome
from ...i18n import tr
from ..tools.common import format_bytes


def title_text() -> str:
    return tr("Add audio folders", "导入音声文件夹", "音声フォルダーを追加")


def about_text() -> str:
    return tr("Each folder whose name holds an RJ code becomes a work in the library, to play here with its subtitles "
              "and with where you stopped. The files stay where they are: nothing is moved, renamed or written there.",
              "名称里带 RJ 号的文件夹会作为一部作品加入资料库，在应用里播放、看字幕、续播。"
              "文件留在原处：不移动、不改名，也不往里面写任何东西。",
              "名前に RJ 番号を含むフォルダーを作品としてライブラリに加え、字幕や続きからの再生に対応します。"
              "ファイルは元の場所のままで、移動・名前の変更・書き込みは一切しません。")


def site_label(site: str) -> str:
    return tr(f"Get the details from {site}", f"从 {site} 获取作品信息", f"{site} から作品情報を取得")


def site_help(enabled: bool) -> str:
    if not enabled:
        return tr("Turn on ASMR.one in Settings → Manage sites to use this. Without it, a work goes by its folder's "
                  "name and counts as 18+.",
                  "需先在“设置 → 管理站点”中启用 ASMR.one。不启用时以文件夹名作标题，分级按 18+ 处理。",
                  "使うには「設定 → サイトの管理」で ASMR.one を有効にしてください。無効の場合はフォルダー名を題名とし、18+ として扱います。")
    return tr("Title, circle, voice actors, rating and cover, looked up by the RJ code; nothing else is sent. Without "
              "it, a work goes by its folder's name and counts as 18+.",
              "按 RJ 号查询标题、社团、声优、分级和封面，除此之外不发送任何内容。关闭时以文件夹名作标题，分级按 18+ 处理。",
              "RJ 番号でタイトル・サークル・声優・年齢区分・カバーを調べます。ほかには何も送りません。オフの場合はフォルダー名を題名とし、18+ として扱います。")


def choose_text(again: bool) -> str:
    return tr("Choose another folder", "换一个文件夹", "別のフォルダーを選ぶ") if again else \
        tr("Choose a folder", "选择文件夹", "フォルダーを選ぶ")


def folder_text(folder: str, limit: int = 60) -> str:
    """The chosen folder; a long path keeps its end, which tells the folder."""
    if len(folder) <= limit:
        return folder
    short = folder[len(folder) - limit:]
    cut = min((at for at in (short.find("/"), short.find("\\")) if at >= 0), default=-1)
    return "…" + short[max(0, cut):]


def scanning_text(folders: int, works: int) -> str:
    return tr(f"Looking… {folders} folders, {works} works found", f"正在扫描：已看 {folders} 个文件夹，找到 {works} 部作品",
              f"検索中… {folders} フォルダー、{works} 作品")


def stopping_text() -> str:
    return tr("Stopping…", "正在停止…", "停止中…")


def adding_text(done: int, total: int, title: str) -> str:
    return tr(f"Adding {done + 1} of {total}: {title}", f"正在导入第 {done + 1} / {total} 部：{title}",
              f"追加中 {done + 1} / {total}: {title}")


def found_text(works: int, choosable: int) -> str:
    if not choosable:
        return tr(f"{works} works found, all in the library", f"找到 {works} 部作品，都已在资料库中",
                  f"{works} 作品が見つかり、すべてライブラリにあります")
    return tr(f"{works} works found, {choosable} to add or update", f"找到 {works} 部作品，其中 {choosable} 部可以导入或更新",
              f"{works} 作品中 {choosable} 作品を追加・更新できます")


def nothing_text(unreadable: int) -> str:
    if unreadable:
        return tr("Some folders could not be read. Check that the app may access them.",
                  "有文件夹无法读取。请确认已允许应用访问这些文件夹。",
                  "読み取れないフォルダーがあります。アプリにアクセスを許可しているか確認してください。")
    return tr("No folder here has an RJ code in its name and audio files in it.",
              "这里没有名称带 RJ 号、并且含有音频的文件夹。", "名前に RJ 番号を含み、音声ファイルのあるフォルダーがありません。")


def unreadable_text(count: int) -> str:
    return tr(f"{count} folders could not be read", f"有 {count} 个文件夹无法读取", f"{count} フォルダーを読み取れませんでした")


def meta_text(candidate: Candidate) -> str:
    work = candidate.work
    return " · ".join((work.code, tr(f"{work.tracks} tracks", f"{work.tracks} 条音轨", f"{work.tracks} トラック"),
                       tr(f"{len(work.files)} files", f"{len(work.files)} 个文件", f"{len(work.files)} ファイル"),
                       format_bytes(work.size)))


def state_text(candidate: Candidate) -> str:
    return {
        folder_import.NEW: tr("New", "新作品", "新規"),
        folder_import.MOVED: tr("Moved here: will be found again", "换了位置，可重新对应", "移動済み: 再び関連付けます"),
        folder_import.MORE: tr(f"{candidate.fresh} new files", f"有 {candidate.fresh} 个新文件", f"新しいファイル {candidate.fresh} 件"),
        folder_import.PLAIN: tr("In the library, without details", "已在资料库，缺少作品信息", "ライブラリにあり、作品情報なし"),
        folder_import.KNOWN: tr("In the library", "已在资料库", "ライブラリにあり"),
        folder_import.ELSEWHERE: tr("The library has another copy", "资料库里已有另一份", "ライブラリに別のコピーがあります"),
    }[candidate.state]


def outcome_text(outcome: Outcome) -> str:
    parts = []
    if outcome.added:
        parts.append(tr(f"{outcome.added} files added", f"加入 {outcome.added} 个文件", f"{outcome.added} ファイルを追加"))
    if outcome.relinked:
        parts.append(tr(f"{outcome.relinked} files found again", f"重新对应 {outcome.relinked} 个文件",
                        f"{outcome.relinked} ファイルを再び関連付け"))
    if outcome.completed:
        parts.append(tr("details added", "已补全作品信息", "作品情報を追加"))
    if outcome.skipped:
        parts.append(tr(f"{outcome.skipped} already there", f"{outcome.skipped} 个已有", f"{outcome.skipped} 件は登録済み"))
    if outcome.unlisted:
        parts.append(tr("the site does not have this work", "站点没有收录这部作品", "サイトにこの作品はありません"))
    return " · ".join(parts) or tr("Nothing new", "没有新内容", "変更なし")


def add_text(count: int) -> str:
    return tr(f"Add {count} works", f"导入 {count} 部作品", f"{count} 作品を追加") if count else \
        tr("Add", "导入", "追加")


def added_notice(outcomes: list[Outcome], failed: int) -> tuple[str, str]:
    files = sum(outcome.added + outcome.relinked for outcome in outcomes)
    title = tr(f"{len(outcomes)} works added or updated", f"已导入或更新 {len(outcomes)} 部作品",
               f"{len(outcomes)} 作品を追加・更新しました")
    parts = [tr(f"{files} files", f"共 {files} 个文件", f"{files} ファイル")] if files else []
    if failed:
        parts.append(tr(f"{failed} failed, see the list", f"{failed} 部失败，见列表", f"{failed} 作品は失敗（一覧を参照）"))
    return title, " · ".join(parts)


def gave_up_title() -> str:
    return tr("Stopped: the site does not answer", "已停止：无法连接站点", "中止しました: サイトに接続できません")


def gave_up_help() -> str:
    return tr("Works already added stay. Try again later, or turn off the details from the site.",
              "已导入的作品会保留。请稍后再试，或关闭“获取作品信息”后继续。",
              "追加済みの作品は残ります。後でもう一度試すか、作品情報の取得をオフにしてください。")
