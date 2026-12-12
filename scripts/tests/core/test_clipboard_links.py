"""Copied Iwara links (the phone build's stand-in for share intents)."""

import unittest


class CopiedLinkTests(unittest.TestCase):
    def test_works_and_profiles(self):
        from app.presentation.clipboard_links import copied_link

        link = copied_link("look https://www.iwara.tv/video/AbCdEf123456/some-title nice")
        self.assertEqual((link.kind, link.key), ("video", "AbCdEf123456"))
        self.assertEqual(copied_link("https://iwara.tv/image/xyz789/t").kind, "image")
        self.assertEqual(copied_link("https://www.iwara.tv/profile/someone/videos").key, "someone")

    def test_playlist_links_are_explicit_only_and_keep_their_own_host(self):
        from app.presentation.clipboard_links import browse_link, copied_link

        raw = "https://iwara.ai/playlist/abc-12_A?tracking=ignore#part"
        link = browse_link(raw)
        self.assertEqual((link.site, link.kind, link.url), ("ai", "playlist", "https://www.iwara.ai/playlist/abc-12_A"))
        self.assertIsNone(copied_link(raw))
        for text in ("https://iwara.tv/playlist/abc%2Fdef", "https://iwara.ai/playlist/../extra",
                     "https://other.invalid/playlist/test", "https://iwara.tv/playlist/a/extra"):
            self.assertIsNone(browse_link(text))

    def test_other_text_is_ignored(self):
        from app.presentation.clipboard_links import copied_link

        for text in ("", "hello", "https://example.com/video/abc", "https://www.iwara.tv/", "https://www.iwara.tv/search?q=x"):
            self.assertIsNone(copied_link(text), text)

    def test_keep_the_original_site_but_strip_tracking_and_reject_foreign_hosts_and_paths(self):
        from app.presentation.clipboard_links import browse_link

        link = browse_link("https://iwara.ai/videos/X7/title?ref=other#part")
        self.assertEqual((link.site, link.kind, link.key, link.url),
                         ("ai", "video", "X7", "https://www.iwara.ai/video/X7"))
        for url in ("https://iwara.tv:443@other.test/video/X", "https://other.test@iwara.tv/video/X",
                    "https://iwara.tv/video/hanime1-42", "https://iwara.tv/profile/%2E%2E",
                    "https://iwara.tv/video/abc%2Fdef", "text https://iwara.tv/video/123",
                    "https://api.iwara.tv/video/123", "https://[bad/video/123"):
            self.assertIsNone(browse_link(url), url)


if __name__ == "__main__":
    unittest.main()
