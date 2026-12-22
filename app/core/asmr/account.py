"""A signed-in ASMR.one account: its listening marks, playlists and recommendations.

Each window keeps its own (``ui/stores/asmr_account.py``). Only the token, the name and the
recommender id are kept, never the password; the guest login stays for everything public.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace

from ...i18n import tr
from .. import diagnostics
from ..search.personal import CollectionPage
from . import AsmrError, client, custom_server, is_custom
from .client import SignInRequired, WorksPage

PROGRESS = ("marked", "listening", "listened", "replay", "postponed")
_LIKED = "__SYS_PLAYLIST_LIKED"
_MARKED = "__SYS_PLAYLIST_MARKED"
_PLAYLIST_ID = re.compile(r"[A-Za-z0-9-]{1,64}")
PAGE_SIZE = 24


def progress_label(value: str) -> str:
    return {
        "": tr("All marked", "全部标记", "すべて"),
        "marked": tr("Want to listen", "想听", "聴きたい"),
        "listening": tr("Listening", "在听", "聴いている"),
        "listened": tr("Listened", "听过", "聴いた"),
        "replay": tr("Listen again", "重听", "また聴く"),
        "postponed": tr("On hold", "搁置", "保留"),
    }.get(value, value)


def playlist_label(name: str) -> str:
    if name == _LIKED:
        return tr("Liked", "喜欢", "お気に入り")
    if name == _MARKED:
        return tr("Marked", "标记", "マーク")
    return name


@dataclass(frozen=True)
class Mine:
    """This account's marks on one work."""
    progress: str = ""  # one of PROGRESS, "" for none
    rating: int = 0  # 1–5, 0 for none
    note: bool = False  # a written review, kept when the mark or the rating is cleared
    playlists: tuple[tuple[str, str, bool], ...] = ()  # (id, label, holds the work)


def _videos(found: WorksPage, page: int, rating: str) -> CollectionPage:
    from .search import fits

    # The content rating applies here as in every list (the account's own lists too).
    return CollectionPage([work.search_video() for work in found.works if fits(work, rating)],
                          next_page=page + 1 if found.has_more else None)


class Account:
    def __init__(self, token: str, name: str = "", uuid: str = "", server: str | None = None):
        self.token = str(token or "")
        self.name = str(name or "")
        self.uuid = str(uuid or "")
        # The server that issued the token ("" for ASMR.one): it is never sent anywhere else.
        self.server = custom_server() if server is None else str(server)
        self.active = bool(self.token)
        diagnostics.protect(self)

    @classmethod
    def sign_in(cls, name: str, password: str) -> "Account":
        name = str(name or "").strip()
        if not name or not password:
            raise AsmrError(tr("Enter the user name and password.", "请输入用户名和密码。",
                               "ユーザー名とパスワードを入力してください。"))
        server = custom_server()
        found = client.sign_in(name, password)
        if custom_server() != server:  # the server was changed while signing in
            raise SignInRequired()
        return cls(found["token"], found["name"], found["uuid"], server)

    @classmethod
    def from_storage(cls, value: str, server: str | None = None) -> "Account":
        try:
            data = json.loads(value)
        except (TypeError, ValueError):
            data = {}
        if not isinstance(data, dict) or not data.get("token"):
            raise SignInRequired()
        return cls(data.get("token"), data.get("name"), data.get("uuid"), server)

    def for_storage(self) -> str:
        return json.dumps({"token": self.token, "name": self.name, "uuid": self.uuid})

    def close(self) -> None:
        self.active = False

    def _get(self, path: str, params: dict | None = None, *, method: str = "GET", body=None):
        if not self.active:
            raise SignInRequired()
        try:
            return client.request(method, path, params=params, body=body, token=self.token, server=self.server)
        except SignInRequired:
            self.active = False
            raise

    def verify(self) -> None:
        """The token still works; updates the name."""
        data = self._get("/api/auth/me")
        user = data.get("user") if isinstance(data, dict) else None
        if self.server:  # Kikoeru: the token's user (a bad token is refused with a 401), no "loggedIn"
            if not isinstance(user, dict) or not user.get("name"):
                self.active = False
                raise SignInRequired()
            self.name = str(user.get("name") or self.name)[:100]
            return
        if not isinstance(data, dict) or not data.get("auth") or not isinstance(user, dict) or not user.get("loggedIn"):
            self.active = False
            raise SignInRequired()
        self.name = str(user.get("name") or self.name)[:100]
        self.uuid = str(user.get("recommenderUuid") or self.uuid)[:100]

    def playlists(self) -> tuple[tuple[str, str], ...]:
        data = self._get("/api/playlist/get-playlists", {"page": 1, "pageSize": 96, "filterBy": "all"})
        found = []
        for item in (data.get("playlists") if isinstance(data, dict) else None) or []:
            ident = str(item.get("id") or "") if isinstance(item, dict) else ""
            if _PLAYLIST_ID.fullmatch(ident):
                count = item.get("works_count")
                label = playlist_label(str(item.get("name") or "").strip()[:100] or "?")
                found.append((ident, f"{label} ({count})" if isinstance(count, int) else label))
        return tuple(found)

    # ── one work ─────────────────────────────────────────────────────────────
    def mine(self, work_id: int) -> Mine:
        """The work's mark, rating and playlists for this account (never cached)."""
        work = self._get(f"/api/work/{int(work_id)}")
        progress = str(work.get("progress") or "") if isinstance(work, dict) else ""
        try:
            rating = int(work.get("userRating") or 0) if isinstance(work, dict) else 0
        except (TypeError, ValueError):
            rating = 0
        # A self-hosted Kikoeru has no playlists.
        lists = () if is_custom() else self._get("/api/playlist/get-work-exist-status-in-my-playlists",
                                                 {"workID": int(work_id)})
        found = []
        for item in lists if isinstance(lists, list) else []:
            ident = str(item.get("id") or "") if isinstance(item, dict) else ""
            if _PLAYLIST_ID.fullmatch(ident):
                found.append((ident, playlist_label(str(item.get("name") or "").strip()[:100] or "?"),
                              bool(item.get("exist"))))
        note = bool(str(work.get("review_text") or "").strip()) if isinstance(work, dict) else False
        return Mine(progress if progress in PROGRESS else "", rating if 0 < rating <= 5 else 0, note, tuple(found))

    def _review(self, work_id: int, field: str, value) -> None:
        params = {"starOnly": "true", "progressOnly": "false"} if field == "rating" else \
            {"starOnly": "false", "progressOnly": "true"}
        self._get("/api/review", params, method="PUT", body={"work_id": int(work_id), field: value})

    def _clear(self, work_id: int, field: str, left: bool) -> None:
        if left:  # the rest of the review stays
            self._review(work_id, field, None)
        else:  # nothing left: the site's empty review goes, so the work leaves "All marked"
            self._get("/api/review", {"work_id": int(work_id)}, method="DELETE")

    def set_progress(self, work_id: int, progress: str, mine: Mine) -> Mine:
        """``""`` clears the mark. Returns the work's marks afterwards."""
        if progress and progress not in PROGRESS:
            raise AsmrError(tr("Unknown mark", "未知的标记", "不明なマーク"))
        if progress:
            self._review(work_id, "progress", progress)
        elif mine.progress:
            self._clear(work_id, "progress", bool(mine.rating or mine.note))
        return replace(mine, progress=progress)

    def set_rating(self, work_id: int, rating: int, mine: Mine) -> Mine:
        """1–5 stars; 0 clears the rating. Returns the work's marks afterwards."""
        rating = int(rating)
        if not 0 <= rating <= 5:
            raise AsmrError(tr("A rating is 1 to 5 stars.", "评分为 1 到 5 星。", "評価は 1〜5 です。"))
        if rating:
            self._review(work_id, "rating", rating)
        elif mine.rating:
            self._clear(work_id, "rating", bool(mine.progress or mine.note))
        return replace(mine, rating=rating)

    def set_in_playlist(self, work_id: int, code: str, playlist_id: str, wanted: bool, mine: Mine) -> Mine:
        if not any(ident == playlist_id for ident, _label, _held in mine.playlists):
            raise AsmrError(tr("Unknown playlist", "未知的歌单", "不明なプレイリスト"))
        if wanted:  # the site adds by RJ code and removes by number
            body = {"id": playlist_id, "works": [str(code)]}
            self._get("/api/playlist/add-works-to-playlist", method="POST", body=body)
        else:
            body = {"id": playlist_id, "works": [int(work_id)]}
            self._get("/api/playlist/remove-works-from-playlist", method="POST", body=body)
        lists = tuple((ident, label, wanted if ident == playlist_id else held)
                      for ident, label, held in mine.playlists)
        return replace(mine, playlists=lists)

    def feed(self, tab: str, selection: str = "", page: int = 0, rating: str = "") -> CollectionPage:
        """``progress`` (``selection``: a mark, ``""`` for all), ``playlists`` (``selection``: an id,
        ``""`` for the first) or ``recommended``; only works that fit ``rating`` (an API rating)."""
        if tab == "progress":
            params = {"page": page + 1, "pageSize": PAGE_SIZE, "order": "updated_at", "sort": "desc"}
            if selection in PROGRESS:
                params["filter"] = selection
            return _videos(client._page(self._get("/api/review", params), page + 1, PAGE_SIZE), page, rating)
        if tab != "progress" and is_custom():
            raise AsmrError(tr("Only on ASMR.one", "仅 ASMR.one 提供", "ASMR.one のみ"))
        if tab == "playlists":
            lists = self.playlists() if page == 0 or not selection else ()
            target = selection if _PLAYLIST_ID.fullmatch(selection or "") else (lists[0][0] if lists else "")
            if not target:
                return CollectionPage(playlists=lists)
            found = client._page(self._get("/api/playlist/get-playlist-works",
                                           {"id": target, "page": page + 1, "pageSize": PAGE_SIZE}), page + 1, PAGE_SIZE)
            result = _videos(found, page, rating)
            result.playlists = lists
            return result
        if tab == "recommended":
            body = {"keyword": " ", "recommenderUuid": self.uuid, "page": page + 1, "pageSize": PAGE_SIZE,
                    "subtitle": 0, "localSubtitledWorks": [], "withPlaylistStatus": []}
            return _videos(client._page(self._get("/api/recommender/recommend-for-user", method="POST", body=body),
                                        page + 1, PAGE_SIZE), page, rating)
        raise AsmrError(tr("Unknown list", "未知的列表", "不明なリスト"))
