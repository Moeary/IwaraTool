"""After HTTP 429 every request to that host waits out one shared, growing pause."""

from __future__ import annotations

import unittest

from app.core import net_policy


class _Clock:
    def __init__(self):
        self.now = 100.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(round(seconds, 3))
        self.now += seconds


class _Response:
    def __init__(self, status: int, headers: dict | None = None):
        self.status_code = status
        self.headers = headers or {}

    def close(self):
        pass


class _Session:
    def __init__(self, statuses: list[int]):
        self.statuses = list(statuses)
        self.calls = 0

    def request(self, method, url, *args, **kwargs):
        self.calls += 1
        return _Response(self.statuses.pop(0) if self.statuses else 200)


class HostThrottleTests(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.gate = net_policy.HostThrottle(clock=self.clock, sleep=self.clock.sleep)

    def test_pause_holds_every_request_to_the_host(self):
        self.assertEqual(self.gate.rate_limited("api.iwara.tv"), 1.0)
        self.assertEqual(self.gate.wait("api.iwara.tv", 0.0), 1.0)
        self.assertEqual(self.gate.wait("files.iwara.tv", 0.0), 0.0)  # other hosts go on

    def test_pause_doubles_while_429s_keep_coming_and_resets_after_an_answer(self):
        pauses = []
        for _ in range(4):
            pauses.append(self.gate.rate_limited("h"))
            self.clock.now += pauses[-1]  # the pause ran out before the next 429
        self.assertEqual(pauses, [1.0, 2.0, 4.0, 8.0])
        self.gate.answered("h")
        self.assertEqual(self.gate.rate_limited("h"), 1.0)

    def test_429s_answered_during_a_pause_are_one_strike(self):
        first = self.gate.rate_limited("h")
        for _ in range(7):  # the other threads' requests, sent before the pause began
            self.assertLessEqual(self.gate.rate_limited("h"), first)
        self.clock.now += first
        self.assertEqual(self.gate.rate_limited("h"), 2.0)

    def test_pause_is_capped_and_honours_a_longer_retry_after(self):
        self.assertEqual(self.gate.rate_limited("h", retry_after=20.0), 20.0)
        self.clock.now += 20.0
        self.assertEqual(self.gate.rate_limited("h", retry_after=120.0), 120.0)  # longer than the doubling cap
        self.clock.now += 120.0
        self.assertEqual(self.gate.rate_limited("h", retry_after=86400.0), net_policy.MAX_HOST_RETRY_AFTER_SECONDS)

    def test_threads_leave_a_pause_one_by_one(self):
        self.gate.rate_limited("h")
        waits = [self.gate.wait("h", 0.0, sleep=lambda _s: None) for _ in range(3)]
        self.assertEqual(waits, [1.0, 1.0 + net_policy.RATE_LIMITED_INTERVAL_SECONDS,
                                 1.0 + 2 * net_policy.RATE_LIMITED_INTERVAL_SECONDS])

    def test_a_pause_starting_while_waiting_for_a_turn_is_waited_out(self):
        gate = self.gate

        def sleep(seconds):  # while this request sleeps toward its turn, another thread gets a 429
            self.clock.sleep(seconds)
            if len(self.clock.slept) == 1:
                gate.rate_limited("h")

        self.clock.now = 100.0
        gate.wait("h", 0.5)  # takes the slot at 100.0; the next one is at 100.5
        waited = gate.wait("h", 0.5, sleep=sleep)
        self.assertEqual(self.clock.slept[0], 0.5)
        self.assertGreaterEqual(self.clock.now, 101.5)  # the 1 s pause began at 100.5
        self.assertGreaterEqual(waited, 1.5)


class PolicyTests(unittest.TestCase):
    def test_retry_after_429_waits_out_the_shared_pause_once(self):
        clock = _Clock()
        gate = net_policy.HostThrottle(clock=clock, sleep=clock.sleep)
        session = net_policy.install(_Session([429, 429, 200]), min_interval=lambda: 0.0,
                                     max_retries=lambda: 2, sleep=clock.sleep, throttle=gate)
        response = session.request("GET", "https://api.iwara.tv/videos")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(clock.slept, [1.0, 2.0])  # the gate's pauses, not a second sleep each

    def test_503_keeps_its_own_backoff(self):
        clock = _Clock()
        gate = net_policy.HostThrottle(clock=clock, sleep=clock.sleep)
        session = net_policy.install(_Session([503, 200]), min_interval=lambda: 0.0,
                                     max_retries=lambda: 2, sleep=clock.sleep, throttle=gate)
        self.assertEqual(session.request("GET", "https://api.iwara.tv/videos").status_code, 200)
        self.assertEqual(clock.slept, [1.0])
        self.assertEqual(gate.wait("api.iwara.tv", 0.0), 0.0)  # no pause for other threads


if __name__ == "__main__":
    unittest.main()
