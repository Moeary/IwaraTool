"""The library store against a fake manager (no window)."""

from __future__ import annotations

import asyncio
import csv
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HAS_FLET = importlib.util.find_spec("flet") is not None


class FakeManager:
    def __init__(self):
        self.removed: list[list[str]] = []
        self.rows = [
            {"video_id": f"v{i}", "title": f"T{i}", "author": "ann" if i % 2 else "bob", "likes": i,
             "downloaded_at": f"2026-11-{10 + i:02d} 10:00:00", "file_path": ""}
            for i in range(5)
        ]

        self.watched: list[tuple[list[str], bool]] = []

    def get_history_records(self):
        return [dict(r) for r in self.rows]

    def get_history_tags(self):
        return {"v1": ["mmd", "Dance"], "v3": ["dance"]}

    def set_videos_watched(self, ids, watched=True):
        self.watched.append((list(ids), watched))
        return len(ids)

    def remove_history_records(self, ids):
        self.removed.append(list(ids))
        self.rows = [r for r in self.rows if r["video_id"] not in ids]
        return len(ids)


class _Page:
    def run_task(self, fn, *args, **kwargs):
        return asyncio.ensure_future(fn(*args, **kwargs))


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class LibraryStoreTests(unittest.TestCase):
    def make(self):
        from app.ui.stores.library import LibraryStore

        ui = {}
        patches = [
            mock.patch("app.ui.stores.library.app_config.get_ui_value", lambda key, default=None: ui.get(key, default)),
            mock.patch("app.ui.stores.library.app_config.set_ui_value", lambda key, value: ui.__setitem__(key, value)),
            mock.patch("app.ui.services.notify.notice"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        manager = FakeManager()
        return LibraryStore(SimpleNamespace(page=_Page()), manager), manager, ui

    def test_load_sort_and_filter(self):
        store, _manager, ui = self.make()
        asyncio.run(store.load())
        self.assertEqual([r["video_id"] for r in store.visible][:2], ["v4", "v3"])  # newest download first
        store.set_sort("title")
        self.assertEqual(store.visible[0]["video_id"], "v0")
        store.set_sort("title")
        self.assertEqual(store.visible[0]["video_id"], "v4")
        store.set_scope("author")
        store.set_author("ann")
        self.assertEqual({r["author"] for r in store.visible}, {"ann"})
        self.assertEqual(ui["history_scope_v1"], "author")
        self.assertEqual(dict(store.authors)["bob"], 3)

    def test_remove_can_be_undone(self):
        store, manager, _ui = self.make()

        async def run():
            await store.load()
            store.remove(["v1", "v2"])
            self.assertNotIn("v1", store.by_id)
            self.assertEqual(manager.removed, [])
            store.undo()
            self.assertIn("v1", store.by_id)
            store.remove(["v3"])
            store.flush()

        asyncio.run(run())
        self.assertEqual(manager.removed, [["v3"]])
        self.assertNotIn("v3", store.by_id)

    def test_pending_removal_stays_with_its_library_when_the_backend_changes(self):
        store, manager, _ui = self.make()
        nas = FakeManager()

        async def run():
            await store.load()
            store.remove(["v2"])
            store.switch_manager(nas)  # connected to a NAS before Undo ran out
            store.flush()
            store.remove(["v3"])  # shown until the NAS library is read
            store.switch_manager(manager)
            store.undo()  # still undoable after a switch: nothing was deleted
            await store.commit_pending()

        asyncio.run(run())
        self.assertEqual(manager.removed, [["v2"]])
        self.assertEqual(nas.removed, [])
        self.assertIs(store.manager, manager)

    def test_selection_and_paging(self):
        store, _manager, _ui = self.make()
        asyncio.run(store.load())
        store.select_all()
        self.assertEqual(len(store.state.selected), 5)
        store.toggle("v0")
        self.assertNotIn("v0", store.state.selected)
        self.assertEqual(len(store.shown()), 5)

    def test_source_filter_limits_counts_tags_selection_neighbours_and_csv(self):
        store, manager, _ui = self.make()
        manager.rows = [
            {"video_id": "42", "title": "Sample", "author": "A"},
            {"video_id": "AI", "title": "Sample", "author": "B", "source_url": "https://www.iwara.ai/video/AI"},
            {"video_id": "hanime1-42", "title": "Sample", "author": "C", "watched_at": "yesterday"},
            {"video_id": "hanime1-43", "title": "Sample", "author": "C"},
        ]
        manager.get_history_tags = lambda: {"42": ["Music"], "hanime1-42": ["MMD"], "hanime1-43": ["MMD"]}
        with mock.patch("app.presentation.history.library.compute_record_state", return_value=("OK", "ok", "", True)):
            asyncio.run(store.load())
        self.assertEqual(store.site_counts, {"tv": 1, "ai": 1, "hanime1": 2})
        self.assertEqual([k for k, text in store.source_choices()], ["", "tv", "ai", "hanime1"])
        self.assertIn("Hanime1", store.card(store.by_id["hanime1-42"]).subtitle)
        store.set_query("iwara.ai")
        self.assertEqual([r["video_id"] for r in store.visible], ["AI"])
        store.set_query("")
        store.select_all()
        store.focus("42")
        store.toggle_tag("Music")
        store.set_source_site("hanime1")
        self.assertFalse(store.state.tags or store.state.selected or store.state.focused)
        self.assertEqual(store.authors, [("C", 2)])
        self.assertEqual(store.tag_list, [("MMD", 2)])
        self.assertEqual(store.counts.unwatched, 1)
        self.assertNotIn("Hanime1", store.card(store.by_id["hanime1-42"]).subtitle)
        store.select_all()
        self.assertEqual(store.state.selected, {"hanime1-42", "hanime1-43"})
        first, second = [row["video_id"] for row in store.visible]
        self.assertEqual((store.neighbour(first, 1), store.neighbour(second, 1)), (second, ""))
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "library.csv"
            self.assertEqual(asyncio.run(store.export(str(output))), 2)
            with output.open(encoding="utf-8-sig") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual({(r["source_site"], r["native_id"], r["source_url"]) for r in rows},
                             {("hanime1", key, "https://hanime1.me/watch?v=" + key) for key in ("42", "43")})
        store.switch_manager(FakeManager())
        self.assertFalse(store.state.loaded or store.by_id or store.state.selected or store.visible)
        asyncio.run(store.load())
        self.assertEqual(store.site_counts, {"tv": 5})
        self.assertFalse(store.state.source_site)


@unittest.skipUnless(HAS_FLET, "Flet is not installed in this environment")
class LibraryBrowsingTests(unittest.TestCase):
    make = LibraryStoreTests.make

    def test_tags_filter_case_insensitively(self):
        store, _manager, _ui = self.make()
        asyncio.run(store.load())
        self.assertEqual(store.tag_list[0], ("Dance", 2))
        store.toggle_tag("DANCE")
        self.assertEqual(sorted(r["video_id"] for r in store.visible), ["v1", "v3"])
        store.toggle_tag("dance")  # the same tag, any spelling, turns it off
        self.assertEqual(len(store.visible), 5)

    def test_neighbours_follow_the_list_and_playing_marks_watched(self):
        async def run():
            store, manager, _ui = self.make()
            await store.load()
            ids = [r["video_id"] for r in store.visible]
            self.assertEqual(store.neighbour(ids[0], 1), ids[1])
            self.assertEqual(store.neighbour(ids[0], -1), "")
            self.assertEqual(store.neighbour(ids[-1], 1), "")
            store.play(ids[0])
            await asyncio.sleep(0.05)
            self.assertEqual(store.state.playing, ids[0])
            self.assertEqual(manager.watched, [([ids[0]], True)])

        asyncio.run(run())

    def test_next_still_found_after_playing_drops_the_record_from_the_list(self):
        async def run():
            store, _manager, _ui = self.make()
            await store.load()
            ids = [r["video_id"] for r in store.visible]
            store.play(ids[1])
            # The "unwatched" scope drops the record once it is marked watched.
            store.visible = [r for r in store.visible if r["video_id"] != ids[1]]
            self.assertEqual(store.neighbour(ids[1], 1), ids[2])
            self.assertEqual(store.neighbour(ids[1], -1), ids[0])

        asyncio.run(run())

    def test_reads_never_overlap_and_a_call_during_one_waits_for_one_more(self):
        """#44: bursts of history changes used to start overlapping reads that filled the thread pool."""
        import threading
        import time as _time

        async def run():
            store, manager, _ui = self.make()
            lock = threading.Lock()
            active, peak, reads = [0], [0], [0]
            original = manager.get_history_records

            def slow():
                with lock:
                    active[0] += 1
                    peak[0] = max(peak[0], active[0])
                    reads[0] += 1
                _time.sleep(0.05)
                with lock:
                    active[0] -= 1
                return original()

            manager.get_history_records = slow
            await asyncio.gather(*(store.load() for _ in range(6)))
            self.assertEqual(peak[0], 1)
            self.assertEqual(reads[0], 2)  # the first, then one for every call that came during it
            self.assertTrue(store.state.loaded)

        asyncio.run(run())

    def test_history_changes_are_read_later_and_only_while_the_page_shows(self):
        async def run():
            store, manager, _ui = self.make()
            await store.load()
            first = store.by_id["v1"]
            card = store.card(first)
            manager.rows[0]["title"] = "renamed"
            store.request_reload()  # page not on screen: just remembered
            self.assertTrue(store.stale)
            self.assertIsNone(store._reload_handle)
            store.set_active(True)
            store.ensure_loaded()
            await asyncio.sleep(0.05)
            self.assertFalse(store.stale)
            self.assertEqual(store.by_id["v0"]["title"], "renamed")
            self.assertIs(store.by_id["v1"], first)  # unchanged records keep their object (and memoized row)
            self.assertIs(store.card(store.by_id["v1"]), card)
            with mock.patch("app.ui.stores.library.RELOAD_DELAY", 0.01):
                store.request_reload()
                store.request_reload()  # coalesced into the one already scheduled
                self.assertIsNotNone(store._reload_handle)
                manager.rows[1]["title"] = "again"
                await asyncio.sleep(0.1)
            self.assertIsNone(store._reload_handle)
            self.assertEqual(store.by_id["v1"]["title"], "again")

        asyncio.run(run())

    def test_switching_backend_with_the_library_open_loads_new_records_without_another_visit(self):
        async def run():
            store, _manager, _ui = self.make()
            store.set_active(True)
            await store.load()
            store.select_all()
            store.request_reload()
            delayed = store._reload_handle
            nas = FakeManager()
            nas.rows = [{"video_id": "hanime1-42", "title": "NAS only"}]
            tasks = []
            store.shell.page.run_task = lambda fn: tasks.append(asyncio.create_task(fn()))
            store.switch_manager(nas)
            self.assertTrue(delayed.cancelled())
            self.assertFalse(store.by_id or store.state.selected or store.visible)
            self.assertEqual(len(tasks), 1)
            await tasks[0]
            self.assertEqual(set(store.by_id), {"hanime1-42"})
            self.assertEqual(store.site_counts, {"hanime1": 1})

        asyncio.run(run())

    def test_a_change_during_the_first_read_is_read_too(self):
        import threading

        async def run():
            store, manager, _ui = self.make()
            store.set_active(True)
            original = manager.get_history_records
            snapshot_taken, release = threading.Event(), threading.Event()
            reads = []

            def slow():
                rows = original()
                reads.append(len(rows))
                if len(reads) == 1:
                    snapshot_taken.set()
                    release.wait(5)
                return rows

            manager.get_history_records = slow
            task = asyncio.ensure_future(store.load())
            await asyncio.to_thread(snapshot_taken.wait, 5)
            manager.rows.append(dict(manager.rows[0], video_id="new"))
            store.request_reload()
            release.set()
            await task
            self.assertIn("new", store.by_id)
            self.assertEqual(len(reads), 2)

        asyncio.run(run())

    def test_a_change_during_a_read_while_away_waits_for_the_next_visit(self):
        import threading

        async def run():
            store, manager, _ui = self.make()
            original = manager.get_history_records
            snapshot_taken, release = threading.Event(), threading.Event()
            reads = []

            def slow():
                reads.append(1)
                rows = original()
                if len(reads) == 1:
                    snapshot_taken.set()
                    release.wait(5)
                return rows

            manager.get_history_records = slow
            task = asyncio.ensure_future(store.load())
            await asyncio.to_thread(snapshot_taken.wait, 5)
            store.request_reload()  # the page is not showing
            release.set()
            await task
            self.assertEqual(len(reads), 1)
            self.assertTrue(store.stale)

        asyncio.run(run())

    def test_coming_back_after_a_change_reads_once(self):
        async def run():
            store, manager, _ui = self.make()
            await store.load()
            reads = []
            original = manager.get_history_records
            manager.get_history_records = lambda: reads.append(1) or original()
            store.request_reload()  # away: remembered
            store.set_active(True)
            store.ensure_loaded()
            await asyncio.sleep(0.1)
            self.assertEqual(len(reads), 1)
            self.assertFalse(store.stale)

        asyncio.run(run())

    def test_leaving_cancels_a_waiting_refresh(self):
        async def run():
            store, _manager, _ui = self.make()
            await store.load()
            store.set_active(True)
            store.request_reload()
            self.assertIsNotNone(store._reload_handle)
            store.set_active(False)
            self.assertIsNone(store._reload_handle)
            self.assertTrue(store.stale)

        asyncio.run(run())

    def test_a_reread_keeps_the_rows_already_scrolled_into_view(self):
        async def run():
            store, manager, _ui = self.make()
            manager.rows = [dict(manager.rows[0], video_id=f"x{i}") for i in range(450)]
            await store.load()
            store.more()
            self.assertEqual(len(store.shown()), 400)
            await store.load()
            self.assertEqual(len(store.shown()), 400)
            store.set_query("T")
            self.assertEqual(len(store.shown()), 200)  # a new filter starts at the top

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
