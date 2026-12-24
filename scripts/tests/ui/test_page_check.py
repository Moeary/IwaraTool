"""``pixi run pages`` opens every page there is, and tells a page that fails from a picture that did not load."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.append(str(Path(__file__).resolve().parents[2] / "tools"))

import page_check  # noqa: E402

from app.core.home.feed import default_specs  # noqa: E402
from app.presentation.settings.groups import groups  # noqa: E402
from app.ui import routes  # noqa: E402

PAGES = {path for demo in page_check.DEMOS.values() for path in demo.pages}


def device(*, desktop: bool):
    return SimpleNamespace(caps=SimpleNamespace(desktop=desktop),
                           state=SimpleNamespace(layout=SimpleNamespace(is_desktop=desktop)))


class PageCheckTests(unittest.TestCase):
    def test_every_destination_and_every_part_of_the_settings_is_opened(self):
        self.assertEqual({routes.parse(path).destination for path in PAGES},
                         {*routes.DESTINATIONS, routes.DETAIL, routes.AUTHOR})
        self.assertLessEqual({f"/settings/{group.key}" for group in groups()}, PAGES)

    def test_each_page_of_the_lists_is_one_the_app_has(self):
        for name, demo in page_check.DEMOS.items():
            for path in demo.pages:
                with self.subTest(demo=name, path=path):
                    self.assertTrue(page_check.offered(device(desktop=True), path))
        rows = {spec.id for spec in default_specs()}
        asked = {routes.parse(path).parts[0] for path in page_check.DEMOS["iwara"].pages if path.startswith("/home/")}
        self.assertLessEqual(asked, rows)

    def test_a_page_the_device_does_not_have_is_told_apart(self):
        # The settings answer an unknown name with the first page, so nothing would look wrong.
        for path in ("/settings/nothing", "/settings/rows/dlsite"):
            self.assertFalse(page_check.offered(device(desktop=True), path), path)
        self.assertTrue(page_check.offered(device(desktop=True), "/settings/shortcuts"))
        self.assertFalse(page_check.offered(device(desktop=False), "/settings/shortcuts"))

    def test_a_picture_that_cannot_be_loaded_is_no_failure_of_the_page(self):
        for text in ("SocketException: Connection refused (OS Error: Connection refused, errno = 61), address = 127.0.0.1",
                     "HTTP request failed, statusCode: 404, http://127.0.0.1/cover.jpg"):
            self.assertRegex(text, page_check.LOADING)
        for text in ("type 'WrapParentData' is not a subtype of type 'FlexParentData' in type cast",
                     "app.ui.pages.library.played.PlayedPage: ValueError('made-up')"):
            self.assertNotRegex(text, page_check.LOADING)


if __name__ == "__main__":
    unittest.main()
