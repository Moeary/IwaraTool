"""A Python file stays within 500 lines, so that it can be read in one go and has one task.

The files longer than that when the rule came are listed with their length: they may get shorter, never
longer.  One that is split comes off the list; nothing is added to it.
"""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LIMIT = 500
LONGER = {
    "app/ui/components/player.py": 962,
    "scripts/tests/core/test_mediaserver.py": 823,
    "app/config.py": 819,
    "app/ui/pages/detail/media_server.py": 736,
    "app/core/media_sources.py": 706,
    "scripts/tools/demo_media_server.py": 665,
    "scripts/tests/core/test_auto_retry.py": 647,
    "app/core/repair/matching.py": 606,
    "app/core/history.py": 603,
    "scripts/tools/build.py": 572,
    "app/ui/shell.py": 555,
    "app/ui/stores/search.py": 547,
    "scripts/tests/ui/test_web_server.py": 541,
    "scripts/tools/demo_fixture.py": 539,
    "app/core/mediaserver/browse.py": 531,
    "app/core/download/transfer.py": 528,
    "app/core/asmr/client.py": 526,
    "app/core/download/task_control.py": 517,
    "app/core/mediaserver/models.py": 515,
    "scripts/tests/core/test_asmr.py": 512,
    "app/ui/pages/subscriptions/page.py": 510,
    "app/core/subscription/refresh.py": 509,
    "app/core/tools/compress.py": 504,
}


def lengths() -> dict[str, int]:
    paths = [ROOT / "main.py", *(ROOT / "app").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]
    return {path.relative_to(ROOT).as_posix(): len(path.read_text(encoding="utf-8").splitlines()) for path in paths}


class FileLengthTests(unittest.TestCase):
    def test_no_file_grows_past_the_limit(self):
        found = lengths()
        self.assertGreater(len(found), 100)
        too_long = {path: count for path, count in found.items() if count > LONGER.get(path, LIMIT)}
        self.assertEqual(too_long, {}, f"Split these by task: over {LIMIT} lines, or longer than they were")

    def test_the_list_only_gets_shorter(self):
        found = lengths()
        done = [path for path in LONGER if found.get(path, 0) <= LIMIT]
        self.assertEqual(done, [], "Within the limit now: take these off LONGER")


if __name__ == "__main__":
    unittest.main()
