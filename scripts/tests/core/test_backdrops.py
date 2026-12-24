"""The picture behind the audio player: its size in pixels, which one counts, and where the files come from."""
from __future__ import annotations

import io
import os
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.config import app_config
from app.core import backdrop_pictures as files
from app.core import backdrops
from app.core.asmr import playback
from app.core.asmr.models import AUDIO, FOLDER, IMAGE, OTHER, Node
from app.core.backdrops import AUTO, COVER, DEFAULT, DEVICE, NONE, UNSET, WORK, Backdrop, WorkBackdrops, look
from app.core.image_size import image_kind, image_size
from app.core.play_history import PlayHistory


def png(width: int, height: int, tail: bytes = b"") -> bytes:
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", width, height) + tail


class SizeTests(unittest.TestCase):
    def test_real_files_of_every_kind(self):
        from PIL import Image

        for kind, name, options in (("jpg", "JPEG", {}), ("jpg", "JPEG", {"progressive": True, "exif": b"Exif\0\0" + b"x" * 60000}),
                                    ("png", "PNG", {}), ("gif", "GIF", {}), ("bmp", "BMP", {}),
                                    ("webp", "WEBP", {}), ("webp", "WEBP", {"lossless": True}),
                                    ("webp", "WEBP", {"exif": b"Exif\0\0data"}), ("avif", "AVIF", {})):
            data = io.BytesIO()
            Image.new("RGB", (321, 123), (200, 90, 40)).save(data, name, **options)
            with self.subTest(kind=name, options=list(options)):
                self.assertEqual((image_kind(data.getvalue()), image_size(data.getvalue())), (kind, (321, 123)))

    def test_what_is_no_picture_or_ends_too_early(self):
        for data in (b"", b"BM", b"\xff\xd8\xff", b"\xff\xd8\xff\xe1\xff\xff", b"RIFF\0\0\0\0WEBPVP8X", b"%PDF-1.7", b"<svg/>",
                     png(10, 10)[:20], png(0, 10)):
            self.assertEqual(image_size(data), (0, 0), data)
        self.assertEqual(image_kind(b"RIFF\0\0\0\0WAVE"), "")
        self.assertEqual(image_kind(b"\0\0\0\x18ftypmp42\0\0\0\0mp42isom"), "")  # a video
        self.assertEqual((image_kind(b"\0\0\0\x18ftypmif1\0\0\0\0mif1heic"), image_size(b"\0\0\0\x18ftypmif1\0\0\0\0mif1heicispe")),
                         ("heic", (0, 0)))
        # A bitmap whose rows run from the top, and OS/2's short header.
        self.assertEqual(image_size(b"BM" + bytes(12) + struct.pack("<Iii", 40, 8, -6)), (8, 6))
        self.assertEqual(image_size(b"BM" + bytes(12) + struct.pack("<IHH", 12, 8, 6)), (8, 6))


class ChoiceTests(unittest.TestCase):
    def test_the_works_own_goes_first_then_the_one_for_all_then_the_default(self):
        self.assertEqual(look(Backdrop(), Backdrop()), backdrops.Look(((AUTO, ""),), DEFAULT.blur, UNSET))
        everywhere = Backdrop(DEVICE, "sea.jpg", blur=10)
        self.assertEqual(look(Backdrop(), everywhere),
                         backdrops.Look(((DEVICE, "sea.jpg"), (AUTO, "")), 10, UNSET))
        found = look(Backdrop(WORK, "93", dim=20), everywhere)
        self.assertEqual(found, backdrops.Look(((WORK, "93"), (DEVICE, "sea.jpg"), (AUTO, "")), 10, 20))
        # A blur of its own leaves the picture to the next place; 0 is a choice too.
        self.assertEqual(look(Backdrop(blur=0), everywhere).tries[0], (DEVICE, "sea.jpg"))
        self.assertEqual(look(Backdrop(blur=0), everywhere).blur, 0)

    def test_the_choice_for_all_works_is_kept_and_a_broken_one_is_none(self):
        self.addCleanup(backdrops.save_everywhere, Backdrop())
        for chosen in (Backdrop(DEVICE, "sea.jpg", 0, 80), Backdrop(COVER), Backdrop(dim=40), Backdrop()):
            backdrops.save_everywhere(chosen)
            self.assertEqual(backdrops.everywhere(), chosen)
        from app.config import app_config

        for saved, wanted in (("nonsense", Backdrop()), ("[]", Backdrop()), ('{"source": "work", "picture": "9"}', Backdrop()),
                              ('{"source": "auto", "blur": 900, "dim": "x"}', Backdrop(AUTO, blur=100))):
            app_config.set_ui_value(backdrops.SAVED, saved)
            self.assertEqual(backdrops.everywhere(), wanted, saved)

    def test_a_works_choice_is_kept_until_it_is_taken_back(self):
        with tempfile.TemporaryDirectory() as folder:
            kept = WorkBackdrops(PlayHistory(str(Path(folder) / "history.db")))
            self.assertTrue(kept.persistent)
            self.assertEqual(kept.get("asmr-7"), Backdrop())
            kept.save("asmr-7", Backdrop(DEVICE, "a.png", 5))
            kept.save("asmr-8", Backdrop(WORK, "b"))
            self.assertEqual((kept.get("asmr-7"), kept.get("asmr-9")), (Backdrop(DEVICE, "a.png", 5), Backdrop()))
            self.assertEqual(kept.device_pictures(), {"a.png"})
            kept.save("asmr-7", Backdrop())
            self.assertEqual((kept.get("asmr-7"), kept.device_pictures()), (Backdrop(), set()))
        self.assertFalse(WorkBackdrops(PlayHistory(None)).persistent)


PICTURES = {"1": png(800, 600, b"small"), "2": png(4000, 3000, b"large"), "3": png(3000, 3000, b"square"), "4": b"no picture"}


def tree(*nodes: Node) -> tuple[Node, ...]:
    return (Node(AUDIO, "01.mp3", (), "9", stream_url="x"), Node(FOLDER, "Images", children=nodes))


ONLINE = tree(*(Node(IMAGE, f"{n}.png", ("Images",), n, size=1000 * int(n), download_url="x") for n in PICTURES))


class Site:
    """A work's files as they answer; ``broken`` ones fail to load."""

    downloads = True

    def __init__(self, nodes=ONLINE):
        self.nodes, self.asked, self.loaded, self.broken, self.copies = nodes, [], [], set(), {}

    def enabled(self):
        return True

    def parse(self, key):
        return key.removeprefix("asmr-"), ""

    def tracks(self, _work_id):
        self.asked.append("tracks")
        return self.nodes

    def file_head(self, _work_id, node, _manager, size):
        self.asked.append(node.file_id)
        if node.file_id in self.broken:
            raise OSError("no connection")
        return PICTURES[node.file_id][:size]

    def file_bytes(self, _work_id, node, _manager, _limit):
        self.loaded.append(node.file_id)
        if node.file_id in self.broken:
            raise OSError("no connection")
        return PICTURES[node.file_id]

    def local_copy(self, _work_id, node, _manager):
        return self.copies.get(node.file_id, "")


class PictureTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.enterContext(patch.object(files, "cache_folder", return_value=self.folder / "cache"))
        self.enterContext(patch.object(files, "device_folder", return_value=self.folder / "device"))
        self.site = Site()
        self.enterContext(patch.object(files.works, "site_of", side_effect=lambda _key: self.site))

    def find(self, *tries, nodes=ONLINE, key="asmr-7"):
        return files.find(tries, files.WorkPictures(key, nodes, None))

    def test_the_picture_with_the_most_pixels_is_found_once_and_kept(self):
        found = self.find((AUTO, ""))
        self.assertEqual((found.source, found.name, found.width, found.height, found.file_id), (AUTO, "2.png", 4000, 3000, "2"))
        self.assertEqual(Path(found.path).read_bytes(), PICTURES["2"])
        self.assertEqual((sorted(self.site.asked), self.site.loaded), (["1", "2", "3", "4"], ["2"]))
        self.assertEqual(self.find((AUTO, "")), found)
        self.assertEqual(self.find((AUTO, ""), nodes=()).path, found.path)  # also where the queue does not know it
        self.assertEqual((len(self.site.asked), self.site.loaded), (4, ["2"]))  # nothing asked again

    def test_a_failure_shows_the_next_best_for_now_only(self):
        self.site.broken = {"2"}
        self.assertEqual(self.find((AUTO, "")).name, "3.png")
        self.site.broken = set()
        self.assertEqual(self.find((AUTO, "")).name, "2.png")
        self.site.broken = set(PICTURES)
        self.assertEqual(self.find((AUTO, ""), key="asmr-8"), files.Picture(COVER))

    def test_a_site_is_asked_about_the_likeliest_few(self):
        many = tree(*(Node(IMAGE, f"{n}.png", ("Images",), str(n), size=n, download_url="x") for n in range(1, 40)))
        with patch.dict(PICTURES, {str(n): png(n, 100) for n in range(1, 40)}):
            self.assertEqual(self.find((AUTO, ""), nodes=many).file_id, "39")
        self.assertEqual(len(self.site.asked), files.LOOKED_AT)
        # A large JPEG file has more pixels than a PNG file twice its size.
        mixed = [Node(IMAGE, "a.png", (), "1", size=6_000_000, download_url="x"), Node(IMAGE, "b.jpg", (), "2", size=3_000_000, download_url="x")]
        with patch.object(files, "LOOKED_AT", 1):
            self.assertEqual([node.title for node in files.WorkPictures("asmr-7", tuple(mixed), None).by_pixels()], ["b.jpg"])

    def test_a_picture_too_large_to_decode_is_passed_over(self):
        with patch.dict(PICTURES, {"2": png(20000, 10000)}):
            self.assertEqual(self.find((AUTO, "")).name, "3.png")
            self.assertEqual(self.find((WORK, "2"), (AUTO, "")).name, "3.png")

    def test_a_choice_that_is_gone_makes_way_for_the_next(self):
        self.assertEqual(self.find((WORK, "1"), (AUTO, "")).file_id, "1")
        self.assertEqual(self.find((WORK, "77"), (DEVICE, "gone.jpg"), (AUTO, "")).source, AUTO)
        name = files.keep_device_picture(png(50, 40))
        found = self.find((WORK, "77"), (DEVICE, name), (AUTO, ""))
        self.assertEqual((found.source, found.width, found.height), (DEVICE, 50, 40))
        self.assertEqual(self.find((NONE, ""), (AUTO, "")), files.Picture(NONE))
        self.assertEqual(self.find((COVER, "")), files.Picture(COVER))
        self.assertEqual(self.find((AUTO, ""), nodes=(Node(AUDIO, "1.mp3", (), "5", stream_url="x"),), key="asmr-9"), files.Picture(COVER))

    def test_downloaded_pictures_are_taken_where_they_are(self):
        copy = self.folder / "Scene.png"
        copy.write_bytes(PICTURES["3"])
        self.site.copies = {"3": str(copy)}
        here = tree(Node(OTHER, "3.png", ("Images",), "3"))  # as the library knows it
        with patch.dict(PICTURES, {"3": b""}):
            self.assertEqual(self.find((AUTO, ""), nodes=here).path, str(copy))
        self.assertEqual((self.site.loaded, (self.folder / "cache").exists()), ([], False))

    def test_a_library_queue_without_pictures_asks_the_site_for_the_works(self):
        here = (Node(AUDIO, "01.mp3", (), "9"),)
        self.assertEqual(self.find((AUTO, ""), nodes=here).name, "2.png")
        self.site.asked.clear()
        online = (Node(AUDIO, "01.mp3", (), "9", stream_url="x"),)
        self.assertEqual(files.WorkPictures("asmr-7", online, None).shown, [])  # this work has none
        self.site.downloads = False  # DLsite Play keeps its pictures for its own viewer
        self.assertEqual(files.WorkPictures("asmr-7", ONLINE, None).shown, [])
        self.assertEqual(self.site.asked, [])

    def test_a_picture_chosen_by_hand_is_not_kept_twice(self):
        node = ONLINE[1].children[1]
        mine = files.store("asmr-7", node, PICTURES["2"])
        self.assertEqual(files.store("asmr-7", node, PICTURES["2"]), mine)
        found = self.find((AUTO, ""))  # it turns out to be the one with the most pixels
        self.assertEqual((self.site.loaded, len(list((self.folder / "cache").iterdir()))), ([], 1))
        self.assertEqual(files.store("asmr-7", node, PICTURES["2"]), found.path)
        self.assertEqual(files.store("asmr-7", ONLINE[1].children[3], b"no picture"), "")

    def test_the_pictures_used_longest_ago_make_room(self):
        nodes = [Node(IMAGE, f"{n}.png", (), str(n)) for n in range(4)]
        for age, node in enumerate(nodes[:3]):
            path = files.store("asmr-7", node, png(10, 10, bytes(76)))
            os.utime(path, (1000 + age, 1000 + age))
        files.WorkPictures("asmr-7", (), None).chosen("0")  # looked at again: used last now
        with patch.object(files, "KEPT_BYTES", 250):  # each takes 100
            files.store("asmr-7", nodes[3], png(10, 10, bytes(76)))
        left = sorted(path.name.split("@")[1] for path in (self.folder / "cache").iterdir())
        self.assertEqual(left, ["0", "3"])

    def test_the_devices_pictures_are_copied_and_go_when_nothing_shows_them(self):
        first, second = files.keep_device_picture(png(9, 9)), files.keep_device_picture(png(8, 8))
        self.assertEqual(files.keep_device_picture(png(9, 9)), first)
        self.assertTrue(first.endswith(".png"))
        for data in (b"", b"%PDF", png(100_000, 100_000), png(10_000, 10_000)):
            self.assertRaises(ValueError, files.keep_device_picture, data)
        camera = b"\xff\xd8\xff\xc0\0\x11\x08" + struct.pack(">HH", 9000, 12000)  # decoded as large as it is shown
        self.assertTrue(files.keep_device_picture(camera).endswith(".jpg"))
        self.assertEqual(self.find((DEVICE, first), (AUTO, "")).source, DEVICE)
        unreadable = frozenset({files.device_picture(first)})
        self.assertEqual(files.find(((DEVICE, first), (COVER, "")), files.WorkPictures("asmr-7", ONLINE, None), unreadable).source, COVER)
        files.forget_device_pictures({first, ""})
        self.assertTrue(files.device_picture(first))
        self.assertEqual((files.device_picture(second), files.device_picture(""), files.device_picture("../x")), ("", "", ""))


    def test_a_server_starts_without_what_browsers_left(self):
        history = str(self.folder / "history.db")
        names = [files.keep_device_picture(png(size, 9)) for size in (9, 10, 11)]
        WorkBackdrops(PlayHistory(history)).save("asmr-7", Backdrop(DEVICE, names[0]))
        self.addCleanup(backdrops.save_everywhere, Backdrop())
        backdrops.save_everywhere(Backdrop(DEVICE, names[1]))
        with patch.object(type(app_config), "history_db_path", history):
            files.forget_left_over()
        self.assertEqual([bool(files.device_picture(name)) for name in names], [True, True, False])


class HeadTests(unittest.TestCase):
    def test_only_the_beginning_is_read_also_from_a_server_that_sends_it_all(self):
        read, closed = [], []

        def chunks(size):
            for part in range(100):
                read.append(part)
                yield bytes([part]) * size

        response = SimpleNamespace(status_code=200, iter_content=chunks, close=lambda: closed.append(True))
        session = SimpleNamespace(get=lambda url, **options: read.append((url, options["headers"])) or response)
        data = playback.file_head_at(session, "https://nas/a.png", 40_000)
        self.assertEqual((len(data), read, closed), (40_000, [("https://nas/a.png", {"Range": "bytes=0-39999"}), 0, 1, 2], [True]))
        response.status_code = 404
        self.assertRaises(OSError, playback.file_head_at, session, "https://nas/a.png")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.png"
            path.write_bytes(png(3, 4))
            self.assertEqual(playback.file_head(Node(IMAGE, "a.png"), str(path), 10), png(3, 4)[:10])
        self.assertEqual(playback.file_head(Node(IMAGE, "a.png")), b"")  # nowhere to read it from


if __name__ == "__main__":
    unittest.main()
