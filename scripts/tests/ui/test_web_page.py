"""The page around the web interface: Flet's own, with the script that has its texts measured again."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

from app.server import page

HAS_WEB = importlib.util.find_spec("flet_web") is not None


class ScriptTests(unittest.TestCase):
    def test_a_built_page_gets_the_script_once_and_before_flutter_starts(self):
        with tempfile.TemporaryDirectory() as folder:
            index = Path(folder) / "index.html"
            index.write_text('<html><head><title>é</title></head><body><script src="flutter_bootstrap.js" async>'
                             "</script></body></html>", encoding="utf-8")
            page.add_script(Path(folder))
            once = index.read_text(encoding="utf-8")
            page.add_script(Path(folder))
            self.assertEqual(index.read_text(encoding="utf-8"), once)
            self.assertEqual(once.count(f'<script src="{page.SCRIPT}"></script>'), 1)
            self.assertLess(once.index(page.SCRIPT), once.index("</head>"))
            self.assertIn("<title>é</title>", once)
            self.assertIn("PerformanceObserver", (Path(folder) / page.SCRIPT).read_text(encoding="utf-8"))
            index.write_text("not a page", encoding="utf-8")
            with self.assertRaises(ValueError):  # Flet's page changed: the build stops
                page.add_script(Path(folder))


@unittest.skipUnless(HAS_WEB, "flet-web not installed")
class ServerPageTests(unittest.TestCase):
    def test_the_server_serves_flets_page_with_the_script_and_our_icon(self):
        import flet_web
        import flet_web.fastapi as flet_fastapi
        from starlette.testclient import TestClient

        folder = page.assets(Path(flet_web.get_package_web_dir()))
        client = TestClient(flet_fastapi.app(lambda _page: None, assets_dir=str(folder)))
        html = client.get("/").text
        self.assertLess(html.index(f'src="{page.SCRIPT}"'), html.index("flutter_bootstrap.js"))
        self.assertIn("webSocketEndpoint", html)
        self.assertEqual(client.get(f"/{page.SCRIPT}").content, (page.ASSETS / page.SCRIPT).read_bytes())
        self.assertEqual(client.get("/favicon.png").content, (page.ASSETS / "favicon.png").read_bytes())
        self.assertIn("IwaraTool", client.get("/manifest.json").text)


if __name__ == "__main__":
    unittest.main()
