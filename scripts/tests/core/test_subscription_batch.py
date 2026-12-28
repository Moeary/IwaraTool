"""core.subscription.batch: refreshing several sources."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from app.core.subscription.batch import refresh_sources


class RefreshTests(unittest.TestCase):
    def test_selected_sources_refresh_in_order_with_progress_and_errors(self):
        manager = Mock()
        manager.subscriptions.get_source.side_effect = lambda sid: {"title": f"S{sid}"}
        manager.refresh_subscription_source.side_effect = [{"new": 2}, RuntimeError("HTTP 500")]
        manager._subscription_refresh_summary.side_effect = lambda summaries: {"summaries": summaries}
        events = []
        summary = refresh_sources(manager, [1, 2], ignore_disabled=True, on_progress=events.append)

        self.assertEqual(manager.refresh_subscription_source.call_args_list[0].kwargs, {"ignore_enabled": True})
        self.assertEqual([(e["stage"], e["source_id"]) for e in events],
                         [("started", 1), ("finished", 1), ("started", 2), ("finished", 2)])
        first, second = summary["summaries"]
        self.assertEqual((first["source_id"], first["title"], first["new"]), (1, "S1", 2))
        self.assertEqual((second["source_id"], second["error"]), (2, "HTTP 500"))

    def test_a_cancelled_refresh_stops(self):
        from app.core.cancellation import CancelToken, cancel_scope

        token, asked = CancelToken(), []

        class Manager:
            subscriptions = SimpleNamespace(get_source=lambda _i: {})
            _subscription_refresh_summary = staticmethod(lambda summaries: {"sources": len(summaries)})

            def refresh_subscription_source(self, source_id, *, ignore_enabled):
                asked.append(source_id)
                token.cancel("test")
                return {}

        with cancel_scope(token):
            self.assertEqual(refresh_sources(Manager(), [1, 2, 3])["sources"], 1)
        self.assertEqual(asked, [1])

    def test_all_sources_in_parallel_see_the_cancel(self):
        from app.core.cancellation import CancelToken, cancel_scope
        from app.core.subscription.refresh import SubscriptionRefreshMixin

        token, asked = CancelToken(), []

        class Manager(SubscriptionRefreshMixin):
            subscriptions = SimpleNamespace(count_items=lambda _i: 0)
            _subscription_refresh_workers = staticmethod(lambda: 1)
            _subscription_refresh_summary = staticmethod(lambda summaries: {"sources": len(summaries)})
            create_worker_api_client = close_worker_api_client = lambda self, *_a: None

            def refresh_subscription_source(self, source_id, *, api_client):
                asked.append(source_id)
                token.cancel("test")
                return {}

        with cancel_scope(token):
            self.assertEqual(Manager()._refresh_sources_in_parallel([{"id": i} for i in (1, 2, 3)], None)["sources"], 1)
        self.assertEqual(asked, [1])

    def test_no_ids_refreshes_everything(self):
        manager = Mock()
        manager.refresh_all_subscriptions.return_value = {"all": True}
        self.assertEqual(refresh_sources(manager, []), {"all": True})


if __name__ == "__main__":
    unittest.main()
