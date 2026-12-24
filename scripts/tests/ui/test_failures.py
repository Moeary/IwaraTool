"""A failing part of the interface: what stays on the screen, what is said, and that everything else goes on.

Runs Flet's real session, with a connection that only keeps what is sent.
"""
from __future__ import annotations

import asyncio
import logging
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import flet as ft
import msgpack
from flet.components.component import Component
from flet.controls.context import _context_page
from flet.messaging.connection import Connection
from flet.messaging.protocol import MessageAction, configure_encode_object_for_msgpack
from flet.messaging.session import Session
from flet.pubsub.pubsub_hub import PubSubHub

from app import logging_setup
from app.ui.services import failures

NOTE = "这一部分没能显示"


class Wire(Connection):
    def __init__(self):
        super().__init__()
        self.loop = asyncio.get_running_loop()
        self.pubsubhub = PubSubHub(self.loop)
        self.sent: list = []

    def send_message(self, message) -> None:
        self.pack([message.action, message.body])
        self.sent.append(message)

    @staticmethod
    def pack(value) -> None:
        """As for a client: Flet notes what it has sent while packing it, and compares with that later."""
        msgpack.packb(value, default=configure_encode_object_for_msgpack(ft.BaseControl))


def controls(root) -> list[ft.BaseControl]:
    """Every control drawn below ``root``, components opened."""
    found, waiting = [], [root]
    while waiting:
        item = waiting.pop(0)
        if isinstance(item, list):
            waiting[:0] = item
        elif isinstance(item, Component):
            waiting.insert(0, item._b)
        elif isinstance(item, ft.BaseControl):
            found.append(item)
            waiting[:0] = [value for name in ("content", "controls") if (value := getattr(item, name, None)) is not None]
    return found


class FailureTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        failures._told.clear()
        failures.recent.clear()
        failures.install()
        self.addCleanup(lambda: setattr(Component, "update", failures._redraw))
        self.addCleanup(lambda: setattr(Component, "before_update", failures._draw))
        self.wire = Wire()
        self.session = Session(self.wire)
        self.page = self.session.page
        self.wire.pack(self.session.get_page_patch())  # what the client is given when it registers
        token = _context_page.set(self.page)
        self.addCleanup(lambda: _context_page.set(None) if token else None)
        self.shell = SimpleNamespace(page=self.page, state=SimpleNamespace(can_back=True), back=Mock(),
                                     caps=SimpleNamespace(logs=True), secondary_page=lambda: False)
        self.enterContext(patch.object(failures, "mounted_shell", lambda: self.shell))
        self.notice = self.enterContext(patch.object(failures, "notice"))
        self.log = self.enterContext(patch.object(failures, "logger"))

    async def show(self, root) -> None:
        self.page.render(root)
        failures.watch(self.page)
        await self.settle()

    async def settle(self) -> None:
        for _ in range(8):
            await asyncio.sleep(0)

    def texts(self) -> list[str]:
        return [item.value for item in controls(self.page.views[0].controls) if isinstance(item, ft.Text)]

    async def click(self, kind) -> None:
        button = next(item for item in controls(self.page.views[0].controls) if isinstance(item, kind))
        await self.session.dispatch_event(button._i, "click", None)
        await self.settle()

    async def test_a_part_never_drawn_shows_a_note_and_is_whole_after_try_again(self):
        broken, ran = [True], []

        @ft.component
        def Part():
            ft.use_effect(lambda: ran.append("before"), [])
            if broken:
                raise ValueError("made-up failure")
            ft.use_effect(lambda: ran.append("after"), [])
            return ft.Text("drawn")

        @ft.component
        def Root():
            return ft.Column([ft.Text("beside"), Part()])

        await self.show(Root)
        self.assertEqual(self.texts()[:2], ["beside", NOTE])
        self.assertIn("ValueError: made-up failure", self.texts()[2])
        self.log.error.assert_called_once()
        self.notice.assert_not_called()  # the note is there to see
        await self.click(ft.TextButton)
        self.shell.back.assert_called_once()
        await self.click(ft.OutlinedButton)
        self.assertIn(NOTE, self.texts())  # it fails again
        broken.clear()
        await self.click(ft.OutlinedButton)
        self.assertEqual(self.texts(), ["beside", "drawn"])
        self.assertEqual(ran, ["before", "after"])  # each effect of the start, once

    async def test_a_part_that_fails_later_keeps_what_it_showed_and_holds_up_nothing(self):
        @ft.observable
        class Count:
            def __init__(self):
                self.value = 1

        count = Count()

        @ft.component
        def Part(number: int):
            ft.use_state(count)
            if number == 3 and count.value == 2:
                raise ValueError("made-up failure")
            return ft.Text(f"{number}:{count.value}")

        @ft.component
        def Root():
            return ft.Column([Part(number) for number in range(7)])

        await self.show(Root)
        count.value = 2  # all seven wait to be drawn in one go
        await self.settle()
        self.assertEqual(self.texts(), [f"{n}:{1 if n == 3 else 2}" for n in range(7)])
        self.assertEqual(self.notice.call_args.args[1:3], ("error", "界面有一处没能更新"))
        count.value = 3
        await self.settle()
        self.assertEqual(self.texts(), [f"{n}:3" for n in range(7)])

    async def test_the_parent_draws_a_part_that_fails_now(self):
        turns = []

        @ft.component
        def Part(turn: int):
            if turn == 1:
                raise ValueError("made-up failure")
            return ft.Text(f"part {turn}")

        @ft.component
        def Root():
            turn, set_turn = ft.use_state(0)
            turns[:] = [set_turn]
            return ft.Column([ft.Text(f"root {turn}"), Part(turn)])

        await self.show(Root)
        for turn, expected in ((1, ["root 1", "part 0"]), (2, ["root 2", "part 2"])):
            turns[0](turn)
            await self.settle()
            self.assertEqual(self.texts(), expected)

    async def test_a_failing_handler_or_effect_gives_a_notice_and_not_the_error_screen(self):
        def fail(_e=None):
            raise RuntimeError("made-up\nin two lines")

        @ft.component
        def Root():
            ft.use_effect(fail, [])
            return ft.FilledButton("go", on_click=fail)

        await self.show(Root)
        self.assertEqual(self.notice.call_args.args[1:3], ("error", "出了点问题"))
        self.assertIn("Traceback", self.log.error.call_args.args[1])
        self.assertEqual(self.notice.call_count, 1)
        with self.assertLogs("flet", logging.ERROR):
            await self.click(ft.FilledButton)
            self.assertEqual(self.notice.call_count, 1)  # the same failure again within seconds
            failures._told.clear()
            await self.click(ft.FilledButton)
        self.assertEqual(self.notice.call_count, 2)
        self.assertNotIn(MessageAction.SESSION_CRASHED, [message.action for message in self.wire.sent])

    async def test_what_the_client_reports_goes_to_the_log_once_for_each_page(self):
        self.shell.state.path = "/library/played"
        for port in (59042, 59043, 59044):  # each picture that cannot be loaded names another port
            failures.client_failed(SimpleNamespace(data=f"SocketException: refused,\n port = {port}"))
        self.assertEqual(self.log.warning.call_count, 1)
        self.assertEqual(self.log.warning.call_args.args[1:], ("library/played", "SocketException: refused, port = 59042"))
        # The log gets attached to public reports: not which work is open, nor which picture.
        for path, kind in (("/detail/video/made-up-1", "detail/video"), ("/author/somebody", "author"),
                           ("/library/made-up-1", "library")):
            self.shell.state.path = path
            failures.client_failed(SimpleNamespace(data="HTTP request failed: 404, https://i.example.com/a/b.jpg?token=x"))
            self.assertEqual(self.log.warning.call_args.args[1:], (kind, "HTTP request failed: 404, https://i.example.com/…"))
        self.assertEqual(self.log.warning.call_count, 4)
        self.notice.assert_not_called()
        self.assertFalse(failures.recent)

    async def test_before_the_window_is_up_flet_still_shows_its_error_screen(self):
        self.session.error("made-up")
        self.assertEqual(self.wire.sent[-1].action, MessageAction.SESSION_CRASHED)


class LogTests(unittest.TestCase):
    def test_errors_the_libraries_only_print_go_to_the_log_file(self):
        target = Mock()
        handler = logging_setup._FromLibraries(target)
        library = logging.Logger("flet")
        library.addHandler(handler)
        library.warning("not an error")
        with patch.object(logging, "lastResort", None):  # nothing on the console of the test run
            library.error("Unhandled error in 'on_%s' handler", "click")
            library.error("Unhandled error in run_task() task %s", "load")
        self.assertEqual([call.args[0].getMessage() for call in target.handle.call_args_list],
                         ["Unhandled error in run_task() task load"])


if __name__ == "__main__":
    unittest.main()
