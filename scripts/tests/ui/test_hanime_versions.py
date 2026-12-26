"""Turning a Hanime1 film's page to another version, and its subtitles to the other Chinese."""
from __future__ import annotations

import asyncio
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.config import app_config
from app.core import hanime1 as h
from app.core.hanime1 import parsing
from app.core.hanime1.parsing import Comment, CommentBatch
from app.presentation.search.download_status import SearchDownloadStatus
from scripts.tests.core.hanime_fixtures import KEY, OTHER_KEY, OTHER_URL, SUBTITLED, URL, VERSIONED

HAS_FLET = importlib.util.find_spec("flet") is not None


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class VersionPages(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.ui.navigation import ShellNavigator
        from app.ui.stores.app_state import AppState
        from app.ui.stores.detail import DetailStore

        self.enterContext(patch.multiple(type(app_config), hanime1_enabled=True, hanime1_subtitles="", ui_language="en"))
        self.enterContext(patch("app.presentation.preferences.current_rating", return_value="all"))
        self.moves: list[str] = []
        self.tasks: list[asyncio.Task] = []
        self.shell = SimpleNamespace(
            state=AppState(provider="hanime1"), caps=SimpleNamespace(downloads=True), handoff_positions={}, handoff_quality={},
            page=SimpleNamespace(run_task=lambda fn, *args: self.tasks.append(asyncio.create_task(fn(*args)))),
            downloads=SimpleNamespace(manager=SimpleNamespace(remote=False), stage_videos=AsyncMock(),
                                      page_rule=lambda scope: "rule"))
        self.shell.play_history = Mock()
        self.shell.navigator = ShellNavigator(lambda _name, path: self.moves.append(path))
        self.manager = SimpleNamespace(history=SimpleNamespace(get_record=lambda key: None))
        self.shell.details = DetailStore(self.shell, self.manager)

    async def _film(self, html=VERSIONED, key=KEY, batches=None):
        model = self.shell.details.model("video", key)
        batches = batches or [CommentBatch((Comment("1", "Rin", "", "Nice"),), 100)]
        with patch("app.core.hanime1.client.detail", return_value=parsing.parse_detail(html, key)) as read, \
                patch("app.core.hanime1.client.comments", side_effect=batches):
            await model.start()
            read.assert_called_once_with(key)
        return model

    def _choices(self, model, have=frozenset()):
        from app.ui.pages.detail import hanime_versions

        with patch.object(hanime_versions, "use_shell", return_value=self.shell), \
                patch.object(hanime_versions, "subscribe"), patch.object(hanime_versions.ft, "use_effect"), \
                patch.object(hanime_versions.ft, "use_state", return_value=(have, Mock())), \
                patch.object(hanime_versions, "palette_for", return_value=Mock()):
            return hanime_versions.HanimeChoices.__wrapped__(model).controls

    async def test_another_version_takes_the_place_of_the_page_without_a_request(self):
        from app.ui.pages.detail.hanime_versions import open_version

        model = await self._film()
        self.shell.navigator.open(f"/detail/video/{KEY}")
        with patch("app.core.hanime1.client.detail") as read, patch("app.core.hanime1.client.comments") as comments:
            open_version(self.shell, model, KEY)
            self.assertEqual(self.moves, [f"/detail/video/{KEY}"])
            open_version(self.shell, model, OTHER_KEY)
            other = self.shell.details.model("video", OTHER_KEY)
            await other.start()
            open_version(self.shell, other, KEY)
            read.assert_not_called()
            comments.assert_not_called()
        self.assertEqual(self.moves[1:], [f"/detail/video/{OTHER_KEY}", f"/detail/video/{KEY}"])
        self.assertIs(self.shell.details.model("video", KEY), model)
        self.assertTrue(self.shell.navigator.back())  # one step: the film was opened once
        self.assertEqual(self.moves[-1], "/home")
        self.assertEqual((other.page_url, other.state.video.title, other.quality()), (h.visit_url(OTHER_URL), "A & B - Side B", "1080p"))
        self.assertEqual((model.page_url, model.state.video.title), (h.visit_url(URL), "A & B"))
        self.assertEqual([c.body for c in other.state.comments], ["Nice"])
        self.assertEqual([c.history_id for c in other.state.recent], ["hanime1-43"])
        self.assertTrue(other.can_play)
        self.assertEqual(self.shell.handoff_positions, {})
        with patch("app.core.hanime1.client.comments", return_value=CommentBatch((Comment("2", "Ao", "", "Next"),), None)) \
                as comments:
            await other.load_comment_page(0)
            comments.assert_called_once_with(OTHER_KEY, 100)  # what this page had, it has
        self.assertEqual([c.body for c in other.state.comment_page.rows], ["Nice", "Next"])
        self.assertEqual(len(model._hanime_comments), 1)

    async def test_comments_still_on_their_way_are_asked_for_there_too(self):
        model = self.shell.details.model("video", KEY)
        model._show_hanime(parsing.parse_detail(VERSIONED, KEY))
        batch = CommentBatch((Comment("1", "Rin", "", "Nice"),), None)
        with patch("app.core.hanime1.client.comments", return_value=batch) as comments:
            other = model.version(OTHER_KEY)
            await other._request
            comments.assert_called_once_with(OTHER_KEY, 0)
        self.assertEqual([c.body for c in other.state.comments], ["Nice"])

    async def test_a_playing_film_goes_on_in_the_other_version_and_not_in_the_corner(self):
        from app.ui.pages.detail.hanime_versions import open_version
        from app.ui.window import WindowActions

        model = await self._film()
        model.state.playing, model.position = True, 83_000
        open_version(self.shell, model, OTHER_KEY)
        self.assertTrue(self.shell.details.model("video", OTHER_KEY).state.playing)
        self.assertEqual(self.shell.handoff_positions, {OTHER_KEY: 83_000})
        self.shell.play_history.anew.assert_called_once_with(OTHER_KEY)

        # The first player, on its way out, still knows only that its page is gone.
        window = WindowActions()
        window.state, window.search = self.shell.state, Mock()
        window.handoff_positions, window.handoff_quality = {KEY: 84_000, OTHER_KEY: 83_000}, {KEY: "480"}
        window.state.path = f"/detail/video/{OTHER_KEY}"
        window.start_mini(KEY, "A & B", "tv")
        self.assertFalse(window.state.mini)
        self.assertEqual((window.handoff_positions, window.handoff_quality), ({OTHER_KEY: 83_000}, {}))
        for path in (f"/library/{KEY}", "/home", "/detail/video/hanime1-43"):
            window.state.path, window.state.mini = path, {}
            window.start_mini(KEY, "A & B", "tv")
            self.assertEqual(window.state.mini["video_id"], KEY, path)

    async def test_the_chips_show_the_version_in_view_and_what_is_downloaded(self):
        from app.ui.pages.detail import hanime_versions

        model = await self._film()
        rows = self._choices(model, frozenset({OTHER_KEY}))
        self.assertEqual(len(rows), 1)
        _label, first, second, every = rows[0].controls
        self.assertEqual([(c.label, c.selected, c.leading is not None) for c in (first, second)],
                         [("通常版", True, False), ("Side B", False, True)])
        second.on_select(None)
        self.assertEqual(self.moves, [f"/detail/video/{OTHER_KEY}"])
        every.on_click(None)
        await asyncio.gather(*self.tasks)
        videos = self.shell.downloads.stage_videos.await_args.args[0]
        self.assertEqual([(v.video_id, v.title) for v in videos], [(KEY, "A & B"), (OTHER_KEY, "A & B - Side B")])
        self.assertEqual(self.shell.downloads.stage_videos.await_args.kwargs, {"rule_id": "rule", "label": "A & B"})
        found = {KEY: SearchDownloadStatus.MOVED, OTHER_KEY: SearchDownloadStatus.DOWNLOADED}
        with patch.object(hanime_versions, "query_download_statuses", return_value=found):
            self.assertEqual(await hanime_versions._downloaded(self.shell, [KEY, OTHER_KEY]), {OTHER_KEY})
        self.shell.downloads.manager = Mock(remote=True)
        self.shell.downloads.manager.download_states.return_value = {KEY: {"status": "downloaded"}}
        self.assertEqual(await hanime_versions._downloaded(self.shell, [KEY, OTHER_KEY]), {KEY})
        self.shell.downloads.manager.download_states.side_effect = OSError("offline")
        self.assertEqual(await hanime_versions._downloaded(self.shell, [KEY]), frozenset())
        self.shell.caps.downloads = False
        self.assertEqual(len(self._choices(model)[0].controls), 3)

    async def test_the_other_subtitles_are_chosen_for_every_film(self):
        model = await self._film(SUBTITLED)
        self.assertEqual(model.versions(), ())
        rows = self._choices(model)
        _label, traditional, simplified = rows[0].controls
        self.assertEqual((traditional.selected, simplified.selected), (True, False))
        with patch.dict(app_config.__dict__):
            simplified.on_select(None)
            self.assertEqual(h.subtitle_language(), "zhs")
            _label, traditional, simplified = self._choices(model)[0].controls
            self.assertEqual((traditional.selected, simplified.selected), (False, True))
            model.choose_subtitles("en")
            self.assertEqual(h.subtitle_language(), "zhs")
        model.state.local = "/films/a.mp4"
        self.assertEqual(self._choices(model), [])  # the downloaded copy plays as it is

    async def test_a_nas_that_does_not_know_versions_gets_none(self):
        from app.ui.services.downloads import DownloadService

        manager = Mock(remote=True)
        self.shell.state.destination = "home"
        self.shell.refresh_badges = AsyncMock()
        service = DownloadService(self.shell, manager)
        service._notice = Mock()
        service.rule_payload = Mock(return_value={"download_video_file": True})
        film = parsing.parse_detail(VERSIONED, KEY)
        videos = [film.video, film.at(OTHER_KEY).video]
        manager.client.info.return_value = {"downloads": True, h.SOURCE: True}
        manager.listing_kind.return_value = ""
        self.assertFalse(await service.submit_links(OTHER_URL, rule_id=""))
        self.assertEqual((await service.stage_videos(videos, rule_id="", label=""))["staged"], 0)
        items = [{"kind": "video", "data": videos[1]}]
        self.assertEqual((await service.stage_search_selection(items, rule_id=""))["staged"], 0)
        manager.add_url.assert_not_called()
        manager.preview_videos.assert_not_called()
        manager.preview_selection.assert_not_called()
        self.assertTrue(await service.submit_links(URL, rule_id=""))  # the main one it does know
        manager.client.info.return_value = {"downloads": True, h.SOURCE: True, h.VERSIONS_SUPPORT: True}
        self.assertTrue(await service.submit_links(OTHER_URL, rule_id=""))
        manager.add_url.assert_called_with(OTHER_URL, rule_id="")


if __name__ == "__main__":
    unittest.main()
