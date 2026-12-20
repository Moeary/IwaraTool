"""The Downloads page shows one site's tasks when asked, its tab counts following."""
import unittest

try:
    import flet  # noqa: F401
    HAS_FLET = True
except ImportError:
    HAS_FLET = False


@unittest.skipUnless(HAS_FLET, "Flet required")
class TaskSiteTests(unittest.TestCase):
    def test_one_sites_tasks_and_counts(self):
        from app.core.models import DownloadTask, TaskStatus
        from app.ui.stores.tasks import TAB_ALL, TAB_FAILED, TaskStore, site_label

        tasks = [
            DownloadTask(task_id="1", url="", video_id="abcdEFGH", title="iwara", status=TaskStatus.COMPLETED),
            DownloadTask(task_id="2", url="", video_id="hanime1-123", title="hanime", status=TaskStatus.FAILED),
            DownloadTask(task_id="3", url="", video_id="jellyfin-a1b2", title="movie", status=TaskStatus.FAILED),
            DownloadTask(task_id="4", url="", video_id="xyzXYZ12", title="iwara 2", status=TaskStatus.FAILED),
        ]
        store = TaskStore(manager=None)
        store.apply_snapshot(tasks)
        self.assertEqual(store.index.sites, {"iwara": 2, "hanime1": 1, "jellyfin": 1})
        self.assertEqual(len(store.visible_ids()), 4)
        store.set_site("iwara")
        self.assertEqual(sorted(store.visible_ids()), ["1", "4"])
        self.assertEqual((store.index.counts[TAB_ALL], store.index.counts[TAB_FAILED]), (2, 1))
        store.set_tab(TAB_FAILED)
        self.assertEqual(store.visible_ids(), ["4"])
        store.apply_snapshot(tasks[1:3])  # the Iwara tasks were removed
        self.assertEqual(store.index.site, "")
        self.assertEqual(site_label("jellyfin"), "Jellyfin")
        store.set_site("nope")
        self.assertEqual(store.index.site, "")


if __name__ == "__main__":
    unittest.main()
