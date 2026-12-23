"""A work's page (ASMR.one, DLsite Play): its record, track tree, file selection and similar works.

``Works`` keeps the last few works on the shell, like ``DetailStore`` does
for posts, so Back repaints at once.  Each part loads off the loop and fails on
its own: a work whose tree does not load still shows its record.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field

import flet as ft

from ...core.asmr import tree as asmr_tree
from ...core.asmr.models import Node, Work
from ...core.search.models import SearchVideo
from ...core.works import WorkSite, site_of
from ...logging_setup import get_logger
from ...presentation.media.cards import CardView, video_card

logger = get_logger(__name__)

KEEP_WORKS = 8


@ft.observable
@dataclass
class WorkViewState:
    loading: bool = True
    error: str = ""
    work: Work | None = None
    tree_loading: bool = True
    tree_error: str = ""
    nodes: tuple[Node, ...] = ()
    expanded: frozenset[str] = field(default_factory=frozenset)  # folder paths ("a/b")
    choosing: bool = False  # picking files to download: the tree shows check boxes
    selected: frozenset[str] = field(default_factory=frozenset)  # file ids
    downloaded: frozenset[str] = field(default_factory=frozenset)  # file keys already in the library
    similar: list[CardView] = field(default_factory=list)
    revision: int = 0


def folder_path(node: Node) -> str:
    return "/".join((*node.path, node.title))


class WorkModel:
    def __init__(self, store: "Works", site: WorkSite, work_id):
        self.store, self.site = store, site
        self.work_id = work_id  # ASMR.one's number, DLsite's product code
        self.key = site.work_key(work_id)
        self.state = WorkViewState()
        self.similar: dict[str, SearchVideo] = {}
        self._similar_works: list = []  # as the site recommends them; shown under the current rating
        self._play_requested = False
        self._play_token = -1
        self.started = False
        self._tasks: list[asyncio.Task] = []
        self._run: asyncio.Future | None = None

    # ── what the page shows ──────────────────────────────────────────────────

    @property
    def page_url(self) -> str:
        return self.site.page_url(self.key)

    def files(self) -> list[Node]:
        return asmr_tree.files(self.state.nodes)

    def chosen(self) -> list[Node]:
        selected = self.state.selected
        return [node for node in self.files() if node.file_id in selected]

    def tracks(self) -> list[Node]:
        """The main folder's tracks (what Play starts with), else every track."""
        main = asmr_tree.main_folder(self.state.nodes)
        if main:
            return asmr_tree.tracks_in(self.state.nodes, main.path)
        return [node for node in self.files() if node.is_audio]

    # ── loading ──────────────────────────────────────────────────────────────

    async def start(self, preview: SearchVideo | None = None) -> None:
        """Load once; a page that remounts (and cancels its effect) does not cancel the loading."""
        if self.store.closed:
            return
        if not self.started:
            self.started = True
            self._run = asyncio.ensure_future(self._load_all())
        if self._run is not None:
            await asyncio.shield(self._run)

    async def _load_all(self) -> None:
        self._tasks = [asyncio.create_task(self._load_work()), asyncio.create_task(self._load_tree()),
                       asyncio.create_task(self._load_similar())]
        # A play request waits for the work and its files only, not for the similar works.
        await asyncio.gather(*self._tasks[:2], return_exceptions=True)
        if self._play_requested:
            self._play_requested = False
            await self._play()
        await asyncio.gather(*self._tasks[2:], return_exceptions=True)
        await self.check_downloaded()

    def request_play(self) -> None:
        """Play the work once it has loaded (a card's "Play"), or now when it has."""
        self._play_token = self.store.shell.audio.claim()  # any later play request wins
        if self.state.work is not None and self.state.nodes:
            self.store.shell.page.run_task(self._play)
        else:
            self._play_requested = True

    async def _play(self) -> None:
        work = self.state.work
        if work is not None and work.adult and self.store.shell.state.rating == "general":
            return  # the rating changed to SFW while the work was loading
        if self.store.shell.audio.requests != self._play_token:
            return  # something else was played while this work loaded
        if self.state.work is not None and self.state.nodes:
            await self.store.shell.audio.play(self.state.work, self.state.nodes, None)

    def discard(self) -> None:
        for task in (*self._tasks, *([self._run] if self._run else [])):
            task.cancel()
        self._tasks, self._run = [], None
        self.started = False

    async def _load_work(self) -> None:
        state = self.state
        try:
            work = await asyncio.to_thread(self.site.work, self.work_id)
        except Exception as exc:
            state.error = str(exc)
            state.loading = False
            self.started = False  # a later visit tries again
            return
        state.work, state.error, state.loading = work, "", False
        state.revision += 1

    async def _load_tree(self) -> None:
        state = self.state
        state.tree_loading = True
        try:
            nodes = await asyncio.to_thread(self.site.tracks, self.work_id)
        except Exception as exc:
            state.tree_error, state.tree_loading = str(exc), False
            self.started = False
            return
        state.nodes, state.tree_error, state.tree_loading = nodes, "", False
        selection = asmr_tree.recommended(nodes)
        state.selected = frozenset(node.file_id for node in selection)
        main = asmr_tree.main_folder(nodes)
        opened = {""}
        if main and main.path:
            parts = main.path.split("/")
            opened.update("/".join(parts[:index]) for index in range(1, len(parts) + 1))
        if len([node for node in nodes if node.is_folder]) == 1:
            opened.add(folder_path(next(node for node in nodes if node.is_folder)))
        state.expanded = frozenset(opened)

    async def _load_similar(self) -> None:
        try:
            found = await asyncio.to_thread(self.site.similar, self.work_id)
        except Exception:
            logger.debug("Similar works did not load", exc_info=True)
            return
        self._similar_works = [work for work in found if work.work_id != self.work_id]
        self.apply_rating()

    def apply_rating(self) -> None:
        """Similar works under the current content rating (the recommender knows none)."""
        from ...core.asmr.search import fits
        from ...core.rating import api_rating
        from ...presentation import preferences

        rating = api_rating(preferences.current_rating())
        cards, self.similar = [], {}
        for work in self._similar_works:
            if not fits(work, rating):
                continue
            video = work.search_video()
            card = video_card(video)
            if card.key not in self.similar:
                self.similar[card.key] = video
                cards.append(card)
        self.state.similar = cards

    async def check_downloaded(self) -> None:
        """Mark the files already downloaded (on the NAS while connected)."""
        from ...presentation.search.download_status import (SearchDownloadStatus, query_download_statuses,
                                                            statuses_from_states)

        keys = [node.key(self.work_id) for node in self.files()]
        downloads = getattr(self.store.shell, "downloads", None)
        backend = downloads.manager if downloads is not None else self.store.manager
        if not keys or backend is None or not self.site.downloads:
            return

        def work():
            if getattr(backend, "remote", False):
                return statuses_from_states(backend.download_states(keys), keys)
            return query_download_statuses(self.store.manager.history, keys)

        try:
            statuses = await asyncio.to_thread(work)
        except Exception:
            logger.debug("Reading the downloaded files failed", exc_info=True)
            return
        done = {SearchDownloadStatus.DOWNLOADED, SearchDownloadStatus.MOVED, SearchDownloadStatus.REMOTE}
        self.state.downloaded = frozenset(key for key, status in statuses.items() if status in done)

    # ── selection and folders ────────────────────────────────────────────────

    def toggle_folder(self, path: str) -> None:
        self.state.expanded = self.state.expanded.symmetric_difference({path})

    def set_choosing(self, choosing: bool) -> None:
        self.state.choosing = choosing

    def toggle_file(self, file_id: str) -> None:
        self.state.selected = self.state.selected.symmetric_difference({file_id})

    def set_folder_selected(self, folder: Node, selected: bool) -> None:
        ids = {node.file_id for node in asmr_tree.files(folder.children)}
        self.state.selected = (self.state.selected | ids) if selected else (self.state.selected - ids)

    def select_all(self, selected: bool) -> None:
        self.state.selected = frozenset(node.file_id for node in self.files()) if selected else frozenset()

    def select_default(self) -> None:
        selection = asmr_tree.recommended(self.state.nodes)
        self.state.selected = frozenset(node.file_id for node in selection)


class Works:
    def __init__(self, shell, manager):
        self.shell = shell
        self.manager = manager
        self.closed = False
        self._models: OrderedDict[str, WorkModel] = OrderedDict()
        self.generation = 0  # a page keyed by it loads anew after ``clear``

    def model(self, key: str) -> WorkModel:
        """The page of the work ``key`` names (a file's key: the work it belongs to)."""
        site = site_of(key)
        work_id, _file = site.parse(key)
        key = site.work_key(work_id)
        model = self._models.get(key)
        if model is None:
            model = self._models[key] = WorkModel(self, site, work_id)
        self._models.move_to_end(key)
        while len(self._models) > KEEP_WORKS:
            _, evicted = self._models.popitem(last=False)
            evicted.discard()
        return model

    def set_rating(self, _rating: str) -> None:
        for model in self._models.values():
            model.apply_rating()

    def clear(self, site: str = "", *, keep_play: bool = False) -> None:
        """Forget the works of ``site`` (every one without it). ``keep_play``: the same server reloads its
        works (a sign-in changed): a card's "Play" still waiting for its work is handed to the work loaded anew."""
        gone = [key for key, model in self._models.items() if not site or model.site.key == site]
        waiting = [(key, self._models[key]._play_token) for key in gone
                   if keep_play and self._models[key]._play_requested]
        for key in gone:
            self._models.pop(key).discard()
        self.generation += 1
        if not self.closed:
            for key, token in waiting:
                model = self.model(key)
                model._play_requested, model._play_token = True, token

    def close(self) -> None:
        self.closed = True
        self.clear()
