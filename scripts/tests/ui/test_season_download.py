"""What a season download takes and leaves out."""
from __future__ import annotations

import unittest
from dataclasses import replace

from app.core.mediaserver.models import Item, Source
from app.ui.components.season_download import plan, summary


def episode(number: int, season: int = 1, **fields) -> Item:
    item = Item("jellyfin", f"e{season}{number}", f"E{number}", "Episode", season_id=f"s{season}",
                season_name=f"Season {season}", sources=(Source("m", size=1024 ** 3),))
    return replace(item, **fields)


class SeasonPlanTests(unittest.TestCase):
    def test_what_is_here_queued_or_refused_is_left_out_and_counted(self):
        episodes = [episode(1), episode(2), episode(3), episode(4, can_download=False), episode(1, 2)]
        first, second = plan(episodes, {episodes[0].key}, {episodes[1].key})
        self.assertEqual([item.id for item in first.take], ["e13"])
        self.assertEqual((first.have, first.queued, first.refused, first.total), (1, 1, 1, 4))
        self.assertEqual(first.size, 1024 ** 3)
        self.assertEqual((second.name, len(second.take)), ("Season 2", 1))
        self.assertEqual(summary(first).count("·"), 3)
        self.assertNotIn("·", summary(second))


if __name__ == "__main__":
    unittest.main()
