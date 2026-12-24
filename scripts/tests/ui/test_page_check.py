"""``pixi run pages`` opens every page there is, and tells a page that fails from a picture that did not load."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[2] / "tools"))

import page_check  # noqa: E402

from app.presentation.settings.groups import groups  # noqa: E402
from app.ui import routes  # noqa: E402


class PageCheckTests(unittest.TestCase):
    def test_every_destination_and_every_part_of_the_settings_is_opened(self):
        opened = {routes.parse(path).destination for path in page_check.DEMOS["iwara"][1]}
        self.assertEqual(opened, {*routes.DESTINATIONS, routes.DETAIL, routes.AUTHOR})
        self.assertLessEqual({group.key for group in groups()}, set(page_check.SETTINGS))

    def test_a_picture_that_cannot_be_loaded_is_no_failure_of_the_page(self):
        for text in ("SocketException: Connection refused (OS Error: Connection refused, errno = 61), address = 127.0.0.1",
                     "HTTP request failed, statusCode: 404, http://127.0.0.1/cover.jpg"):
            self.assertRegex(text, page_check.LOADING)
        for text in ("type 'WrapParentData' is not a subtype of type 'FlexParentData' in type cast",
                     "app.ui.pages.library.played.PlayedPage: ValueError('made-up')"):
            self.assertNotRegex(text, page_check.LOADING)


if __name__ == "__main__":
    unittest.main()
