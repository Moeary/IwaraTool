"""An audio work's file list: how far each track was heard, and where the work was left (no window)."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

import flet as ft

from app.core.asmr.models import AUDIO, FOLDER, TEXT, Node
from app.core.playback.positions import Progress
from app.presentation import asmr as text
from app.ui.pages.detail import asmr
from app.ui.stores.works import folder_path

TRACKS = tuple(Node(AUDIO, f"0{n}.mp3", ("MP3",), str(n), 180) for n in (1, 2, 3))
NODES = (Node(FOLDER, "MP3", children=TRACKS), Node(TEXT, "Read me.txt", (), "9"))


class HeardTests(unittest.TestCase):
    def rows(self, points, left_at="", playing=""):
        page = SimpleNamespace(theme_mode=ft.ThemeMode.DARK, platform_brightness=ft.Brightness.DARK)
        now = SimpleNamespace(work_key="asmr-7" if playing else "", track_key=playing)
        shell = SimpleNamespace(page=page, audio=SimpleNamespace(now=now),
                                progress=SimpleNamespace(get={key: Progress(at, 180_000) for key, at in points.items()}.get))
        model = SimpleNamespace(key="asmr-7", work_id=7, state=SimpleNamespace(
            expanded={folder_path(NODES[0])}, selected=set(), choosing=False, downloaded=set(), work=object(), nodes=NODES))
        out = []
        asmr._rows(shell, model, NODES, 0, out, left_at)
        columns = [next(c for c in row.content.controls if isinstance(c, ft.Column)) for row in out[1:]]  # (the folder)
        return [[part.value for part in column.controls] for column in columns]

    def test_each_track_says_where_it_stopped_and_the_last_one_that_the_work_was_left_there(self):
        first, second, third = (track.key(7) for track in TRACKS)
        self.assertEqual(self.rows({first: 65_000, second: 5_000}, left_at=second), [
            ["01.mp3", text.heard_text(Progress(65_000, 180_000))],
            ["02.mp3", text.heard_text(Progress(5_000, 180_000), last=True)],
            ["03.mp3"], ["Read me.txt"]])
        self.assertEqual(self.rows({}, left_at=third)[2], ["03.mp3", text.heard_text(None, last=True)])

    def test_a_work_that_plays_has_not_been_left(self):
        first, second, _third = (track.key(7) for track in TRACKS)
        rows = self.rows({first: 65_000, second: 5_000}, left_at=second, playing=first)
        self.assertEqual(rows[:2], [["01.mp3"], ["02.mp3", text.heard_text(Progress(5_000, 180_000))]])


if __name__ == "__main__":
    unittest.main()
