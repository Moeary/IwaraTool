"""The NAS's /relay reaches only Iwara and Oreno3D hosts, redirects included."""

from __future__ import annotations

import unittest

try:
    from app.server import media
except ImportError:  # pragma: no cover - the server's packages are missing
    media = None


@unittest.skipIf(media is None, "Starlette is not installed in this environment")
class RelayHostTests(unittest.TestCase):
    def test_allowed_hosts(self):
        for host in ("api.iwara.tv", "iwara.tv", "files.iwara.ai", "www.oreno3d.com", "oreno3d.com"):
            self.assertTrue(media.relay_host_allowed(host), host)

    def test_refused_hosts(self):
        for host in ("evil-oreno3d.com", "eviliwara.tv", "evil.com#.iwara.tv", "evil.com?.iwara.tv",
                     "user@api.iwara.tv", "api.iwara.tv:8080", "api.iwara.tv.evil.com", "127.0.0.1", "", "iwara.tv."):
            self.assertFalse(media.relay_host_allowed(host), host)

    def test_redirect_targets(self):
        self.assertTrue(media._relay_url_allowed("https://files.iwara.tv/image/x.jpg"))
        for url in ("http://files.iwara.tv/x", "https://evil.com/x", "https://user:pw@api.iwara.tv/x",
                    "https://api.iwara.tv:8443/x", "https://169.254.169.254/latest"):
            self.assertFalse(media._relay_url_allowed(url), url)


if __name__ == "__main__":
    unittest.main()
