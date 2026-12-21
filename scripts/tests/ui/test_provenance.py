import unittest
from types import SimpleNamespace

from app.i18n import pinned_language
from app.presentation.navigation import NavEntry
from app.ui.stores import provenance


def shell_with(paths, here, keyword="", source="jellyfin"):
    current = SimpleNamespace(path=here)
    entries = [NavEntry(current, (path, None)) for path in paths]
    history = SimpleNamespace(entries=lambda _page: entries)
    shell = SimpleNamespace(navigator=SimpleNamespace(current=current, history=history),
                            state=SimpleNamespace(path=here),
                            search=SimpleNamespace(state=SimpleNamespace(keyword=keyword, source=source, scope="videos")))
    return shell


class ProvenanceTests(unittest.TestCase):
    def test_the_back_stack_becomes_named_steps(self):
        shell = shell_with(["/search", "/settings", "/detail/video/jellyfin-s", "/detail/video/jellyfin-s",
                            "/detail/video/jellyfin-season"], "/detail/video/jellyfin-e", keyword="城市")
        provenance.note_place(shell, "城市之光", "/detail/video/jellyfin-s")
        provenance.note_place(shell, "第 1 季", "/detail/video/jellyfin-season")
        with pinned_language("zh"):
            trail = provenance.current_trail(shell)
        self.assertEqual([label for _path, label in trail], ["搜索“城市”（Jellyfin）", "城市之光", "第 1 季"])
        self.assertTrue(trail[0][0].startswith(provenance.SEARCH_STEP + "?"))

    def test_a_search_step_runs_the_search_again(self):
        calls = []
        shell = shell_with([], "/x")
        shell.search.search_for = lambda *args: calls.append(args)
        shell.open_search = lambda run: run() or calls.append("/search")
        provenance.open_step(shell, provenance.SEARCH_STEP + "?source=asmr&scope=videos&q=rain")
        self.assertEqual(calls, [("asmr", "rain", "videos"), "/search"])

    def test_playing_again_from_the_history_keeps_the_old_way(self):
        self.assertTrue(provenance.from_history((("/home", "x"), ("/library/played", "播放历史"))))
        self.assertFalse(provenance.from_history((("/library/played", "x"), ("/home", "首页"))))


if __name__ == "__main__":
    unittest.main()
