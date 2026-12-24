"""What the subtitle translation shows: its sheet, the dialog that sets up its service, its ways in and its settings card."""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.core.asmr.lyrics import Line
from app.core.openai_api import OPENAI, REFUSED, ServiceError
from app.core.translation import language, lines
from app.i18n import pinned_language
from app.ui.components import ai_service, audio_more, audio_subtitle_sheet, translation_sheet
from app.ui.layout import LayoutState
from app.ui.pages.settings import translation as card_page
from app.ui.stores.ai_service import ServiceState
from app.ui.stores.audio_translation import TranslationState


def everything(control) -> list:
    """A control and all below it."""
    found = [control]
    for name in ("controls", "content", "actions", "title", "leading", "label"):
        value = getattr(control, name, None)
        for item in value if isinstance(value, (list, tuple)) else [value]:
            if isinstance(item, ft.Control):
                found += everything(item)
    return found


def said(control) -> str:
    """What can be read of it."""
    texts = []
    for item in everything(control):
        if not item.visible:
            continue
        for name in ("value", "content", "text"):
            if isinstance(getattr(item, name, None), str):
                texts.append(getattr(item, name))
    return "\n".join(texts)


def pressed(control, label: str):
    """The button with this label."""
    return next(item for item in everything(control) if getattr(item, "content", None) == label)


class Case(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(pinned_language("en"))
        self.ai = SimpleNamespace(
            state=ServiceState(), ready=False, has_key=False, keyless=False, offered=True, can_keep=True,
            models=AsyncMock(return_value=["large", "small"]), use=AsyncMock(return_value=True), remove=AsyncMock())
        self.state = TranslationState(words=30, ahead=30, subtitles=1)
        self.translation = SimpleNamespace(
            state=self.state, ai=self.ai, language=language("zh-Hans"), count=AsyncMock(),
            start=AsyncMock(), stop=Mock(), set_view=Mock(), set_language=Mock(), set_whole=Mock(),
            drop=AsyncMock(), already_there=Mock(return_value=False), kept=AsyncMock(return_value=2), clear=AsyncMock())
        page = SimpleNamespace(theme_mode=ft.ThemeMode.LIGHT, platform_brightness=ft.Brightness.LIGHT, show_dialog=Mock(),
                               pop_dialog=Mock(), run_task=lambda fn, *args: asyncio.ensure_future(fn(*args)), url="")
        audio = SimpleNamespace(
            translation=self.translation, adult=False, track=None, subtitle_files=lambda: (),
            backdrop=SimpleNamespace(available=False), stop=None,
            state=SimpleNamespace(tracks=(1, 2, 3), lyrics=(Line(0, 0, "a"),), lyric=0, shift=0, subtitle_from="auto",
                                  subtitle="", subtitle_id="", rate=1.0))
        self.shell = SimpleNamespace(page=page, audio=audio, state=SimpleNamespace(layout=LayoutState(411, 800)),
                                     lyrics=SimpleNamespace(state=None, available=False))
        for module in (translation_sheet, audio_more, audio_subtitle_sheet, card_page):
            self.enterContext(patch.multiple(module, use_shell=lambda: self.shell, subscribe=Mock()))
        self.effects = self.enterContext(patch.object(ft, "use_effect"))

    def sheet(self) -> ft.Control:
        return translation_sheet.TranslationSheet.__wrapped__()

    def set_up(self) -> None:
        self.ai.ready = self.ai.has_key = self.ai.state.kept = True
        self.ai.state.address, self.ai.state.model = OPENAI, "small"


class SheetTests(Case):
    async def test_without_a_service_it_only_explains(self):
        shown = self.sheet()
        self.assertIn("No line is sent before you press Translate", said(shown))
        self.assertFalse([item for item in everything(shown) if isinstance(item, (ft.Dropdown, ft.SegmentedButton))])
        with patch.object(translation_sheet, "open_service") as opened:
            pressed(shown, "Set up a service…").on_click(None)
        self.shell.page.pop_dialog.assert_called_once()  # one sheet at a time
        opened.assert_called_once()
        self.effects.call_args.args[0]()
        self.translation.count.assert_not_called()
        self.ai.state.error = "no longer valid"
        self.assertIn("no longer valid", said(self.sheet()))

    async def test_ready_it_says_what_a_start_takes_and_who_translates(self):
        self.set_up()
        shown = self.sheet()
        self.effects.call_args.args[0]()
        self.translation.count.assert_called_once()
        self.assertIn("30 lines to translate", said(shown))
        self.assertIn("small · api.openai.com", said(shown))
        pressed(shown, "Translate").on_click(None)
        self.translation.start.assert_called_once()
        into, = [item for item in everything(shown) if isinstance(item, ft.Dropdown)]
        self.assertEqual(into.value, "zh-Hans")
        into.on_select(SimpleNamespace(control=SimpleNamespace(value="ja")))
        self.translation.set_language.assert_called_once_with("ja")
        tracks = next(item for item in everything(shown) if isinstance(item, ft.SegmentedButton))
        tracks.on_change(SimpleNamespace(control=SimpleNamespace(selected=["all"])))
        self.translation.set_whole.assert_called_once_with(True)
        with patch.object(translation_sheet, "open_service") as opened:
            pressed(shown, "Change…").on_click(None)
        opened.assert_called_once()
        self.translation.already_there.return_value = True
        self.assertIn("in this language already", said(self.sheet()))
        self.state.whole, self.state.subtitles = True, 3
        self.assertIn("30 lines in 3 subtitles", said(self.sheet()))

    async def test_a_run_shows_its_way_and_can_be_stopped(self):
        self.set_up()
        self.state.running, self.state.total, self.state.name = True, 30, "Track 1"
        shown = self.sheet()
        bar = next(item for item in everything(shown) if isinstance(item, ft.ProgressBar))
        self.assertIsNone(bar.value)  # at work, nothing back yet
        self.state.done, self.state.found = 15, 15
        shown = self.sheet()
        self.assertIn("15 of 30 lines · Track 1", said(shown))
        self.assertTrue(all(item.disabled for item in everything(shown) if isinstance(item, ft.Dropdown)))
        pressed(shown, "Stop").on_click(None)
        self.translation.stop.assert_called_once()
        with self.assertRaises(StopIteration):
            pressed(shown, "Delete this translation…")

    async def test_done_it_offers_the_texts_and_nothing_more_to_send(self):
        self.set_up()
        self.state.found, self.state.ahead, self.state.made_by = 30, 0, "maker/large"
        self.state.report = "The subtitles are translated."
        shown = self.sheet()
        self.assertIn("Translated into 简体中文 by maker/large.", said(shown))
        with self.assertRaises(StopIteration):
            pressed(shown, "Translate the rest")
        views = next(item for item in everything(shown) if isinstance(item, ft.SegmentedButton))
        views.on_change(SimpleNamespace(control=SimpleNamespace(selected=[lines.BOTH])))
        self.translation.set_view.assert_called_once_with(lines.BOTH)
        for sure in (False, True):
            with patch.object(translation_sheet, "confirm", AsyncMock(return_value=sure)):
                pressed(shown, "Delete this translation…").on_click(None)
                await asyncio.sleep(0)
            self.assertEqual(self.translation.drop.await_count, int(sure))
        self.ai.ready = False  # the service is gone, the translation stays
        self.assertIn("Translated into", said(self.sheet()))

    async def test_its_ways_in(self):
        button = translation_sheet.TranslationButton.__wrapped__

        def ways() -> tuple[bool, bool, bool]:
            """In the corner of the lines, in the More sheet, in the subtitle sheet."""
            more = [item.title.value for item in everything(audio_more.MoreSheet.__wrapped__())
                    if isinstance(item, ft.ListTile)]
            sheet = said(audio_subtitle_sheet.SubtitleSheet.__wrapped__())
            return isinstance(button("red"), ft.IconButton), "Translate subtitles" in more, "Translate subtitles…" in sheet

        self.assertEqual(ways(), (False, False, True))  # not set up: named in one place
        self.ai.offered = False
        self.assertEqual(ways(), (False, False, False))
        self.state.found = 30  # made before
        self.assertEqual(ways(), (True, True, True))
        self.assertNotEqual(button("red").icon_color, "red")
        self.state.view = lines.ORIGINAL
        self.assertEqual(button("red").icon_color, "red")
        self.state.running, self.state.total, self.state.done = True, 30, 15
        self.assertEqual(button("red").controls[0].value, 0.5)
        self.shell.audio.state.lyrics = ()
        self.assertFalse(translation_sheet.offered(self.shell))


class SetUpTests(Case):
    """The dialog: an address and a key, then the models of the service, then the one picked is tried."""

    def open(self, then=None) -> SimpleNamespace:
        self.enterContext(patch.object(ft.AlertDialog, "update"))
        self.notice = self.enterContext(patch.object(ai_service, "notice"))
        ai_service.open_service(self.shell, then)
        dialog = self.shell.page.show_dialog.call_args.args[0]
        dialog.open = True
        fields = [item for item in everything(dialog) if isinstance(item, ft.TextField)]
        return SimpleNamespace(
            dialog=dialog, address=fields[0], key=fields[1], typed=fields[2], cancel=dialog.actions[0], use=dialog.actions[1],
            load=pressed(dialog, "List the models"), models=next(item for item in everything(dialog) if isinstance(item, ft.Dropdown)),
            keep=next(item for item in everything(dialog) if isinstance(item, ft.Checkbox)))

    async def test_it_says_what_leaves_the_device_before_it_takes_a_key(self):
        for name, facts in (("en", ("Responses API", "no title", "prices")), ("zh", ("Responses API", "不含标题", "费用")),
                            ("ja", ("Responses API", "タイトル", "料金"))):
            with pinned_language(name):
                text = ai_service.explanation()
            for fact in facts:
                self.assertIn(fact, text)
        parts = self.open()
        self.assertIn(ai_service.explanation(), said(parts.dialog))
        self.assertEqual((parts.address.value, parts.key.password, parts.keep.value, parts.use.disabled), (OPENAI, True, True, True))
        await asyncio.sleep(0)
        self.ai.models.assert_not_called()

    async def test_the_model_is_picked_from_the_list_of_the_service_and_tried(self):
        then = Mock()
        parts = self.open(then)
        parts.key.value = "sk-1"
        await parts.key.on_submit(None)
        self.ai.models.assert_awaited_once_with(OPENAI, "sk-1")
        self.assertEqual(([option.key for option in parts.models.options], parts.models.value), (["large", "small"], None))
        self.assertFalse(parts.models.editable or parts.use.disabled)
        await parts.use.on_click(None)
        self.assertIn("Pick a model first.", said(parts.dialog))
        self.ai.use.assert_not_called()
        parts.models.value = "small"
        parts.models.on_select(None)
        self.assertNotIn("Pick a model first.", said(parts.dialog))
        self.ai.use.side_effect = ServiceError("it takes no tools")
        await parts.use.on_click(None)
        self.assertTrue(parts.dialog.open and parts.key.value and not parts.use.disabled)
        self.assertIn("it takes no tools", said(parts.dialog))
        then.assert_not_called()
        self.ai.use.side_effect = None
        await parts.use.on_click(None)
        self.assertEqual((self.ai.use.await_args.args, self.ai.use.await_args.kwargs["keep"]), ((OPENAI, "sk-1", "small"), True))
        self.assertEqual((parts.dialog.open, parts.key.value), (False, ""))
        then.assert_called_once()

    async def test_another_address_or_key_needs_its_own_list(self):
        parts = self.open()
        await parts.load.on_click(None)
        self.assertFalse(parts.use.disabled)
        parts.address.value = "http://home:1234/v1"
        parts.address.on_change(None)
        self.assertTrue(parts.use.disabled)
        self.assertIn("unencrypted", said(parts.dialog))
        self.ai.models.return_value = ["other"]
        parts.models.value = parts.models.text = "small"  # (of the service before)
        await parts.load.on_click(None)
        self.assertEqual((parts.models.value, parts.models.text), (None, ""))
        self.ai.models.side_effect = ServiceError("not this key")
        await parts.load.on_click(None)
        self.assertTrue(parts.use.disabled and not parts.typed.visible)
        self.assertIn("not this key", said(parts.dialog))

    async def test_a_key_that_went_to_one_server_goes_to_no_other(self):
        parts = self.open()
        parts.key.value = "sk-1"
        parts.address.value = "https://ai.example"
        parts.address.on_change(None)  # nothing was sent yet: it is meant for this one
        self.assertEqual(parts.key.value, "sk-1")
        await parts.load.on_click(None)
        parts.address.value = "https://ai.example/api/v1"  # still the same server
        parts.address.on_change(None)
        self.assertEqual(parts.key.value, "sk-1")
        parts.address.value = "https://other.example/v1"
        parts.address.on_change(None)
        self.assertEqual(parts.key.value, "")
        self.assertIn("enter the key for it", said(parts.dialog))
        parts.key.value = "sk-2"
        parts.key.on_change(None)
        self.assertNotIn("enter the key for it", said(parts.dialog))
        await parts.load.on_click(None)
        self.assertEqual([call.args for call in self.ai.models.await_args_list],
                         [("https://ai.example", "sk-1"), ("https://other.example/v1", "sk-2")])

    async def test_a_key_that_may_not_list_the_models_can_still_be_used(self):
        parts = self.open()
        self.ai.models.side_effect = ServiceError("refused access.", REFUSED)
        await parts.load.on_click(None)
        self.assertIn("refused access. If the key only lacks", said(parts.dialog))
        self.assertTrue(parts.typed.visible and not parts.use.disabled)
        parts.typed.value = "small"
        await parts.use.on_click(None)
        self.assertEqual(self.ai.use.await_args.args[2], "small")

    async def test_without_a_list_the_name_is_typed_and_a_long_list_is_searched(self):
        parts = self.open()
        self.ai.models.return_value = []
        await parts.load.on_click(None)
        self.assertTrue(parts.typed.visible)
        self.assertIn("lists no models", said(parts.dialog))
        parts.typed.value = " local-7b "
        await parts.typed.on_submit(None)
        self.assertEqual(self.ai.use.await_args.args[2], "local-7b")
        self.notice.assert_called_once()  # opened from the settings: nothing follows, so it says so
        parts = self.open()
        self.ai.models.return_value = [f"model-{n}" for n in range(ai_service.MANY + 1)]
        await parts.load.on_click(None)
        self.assertTrue(parts.models.editable and parts.models.enable_filter and not parts.typed.visible)
        parts.models.text = "model-7"
        await parts.use.on_click(None)
        self.assertEqual(self.ai.use.await_args.args[2], "model-7")

    async def test_to_change_it_the_list_is_there_at_once_with_the_model_in_use(self):
        self.set_up()
        self.ai.state.kept = False  # for this window only
        parts = self.open()
        await asyncio.sleep(0)
        self.ai.models.assert_awaited_once_with(OPENAI, "")
        self.assertEqual((parts.models.value, parts.keep.value), ("small", False))
        self.assertIn("go on with the one entered before", str(parts.key.helper))

    async def test_cancelling_during_the_check_changes_nothing(self):
        then = Mock()
        parts = self.open(then)
        await parts.load.on_click(None)
        parts.models.value = "small"

        async def slow(*_args, keep, still):
            parts.cancel.on_click(None)
            return still()

        self.ai.use = slow
        await parts.use.on_click(None)
        then.assert_not_called()
        self.notice.assert_not_called()
        self.assertFalse(parts.dialog.open)

    async def test_an_open_connection_gets_no_key(self):
        self.ai.offered = False
        with patch.object(ai_service, "notice") as notice:
            ai_service.open_service(self.shell)
        notice.assert_called_once()
        self.shell.page.show_dialog.assert_not_called()


class CardTests(Case):
    def card(self, saved: int = 0) -> ft.Control:
        states = iter(((0, Mock()), (saved, Mock())))  # the refresh count, then the number saved
        with patch.object(ft, "use_state", lambda _first: next(states)), \
                patch.object(card_page, "buttons", lambda *controls: ft.Row(list(controls))):
            return card_page.TranslationCard.__wrapped__()

    async def test_it_shows_choices_once_a_service_is_set_up(self):
        shown = self.card()
        self.assertIn("nothing is sent", said(shown))
        self.assertFalse([item for item in everything(shown) if isinstance(item, ft.Dropdown)])
        self.ai.offered = False
        self.assertIn("HTTPS", said(self.card()))
        self.ai.offered = True
        self.set_up()
        shown = self.card(saved=2)
        self.assertEqual(len([item for item in everything(shown) if isinstance(item, ft.Dropdown)]), 1)
        self.assertIn("small · api.openai.com\n", said(shown))
        self.assertIn("2 subtitles", said(shown))
        with patch.object(card_page, "confirm", AsyncMock(return_value=True)):
            pressed(shown, "Delete all…").on_click(None)
            await asyncio.sleep(0.01)
        self.translation.clear.assert_awaited_once()
        self.state.running = True  # the run goes on with the service it began with
        shown = self.card()
        self.assertTrue(pressed(shown, "Change…").disabled and pressed(shown, "Remove…").disabled)
        self.state.running = False
        self.ai.state.kept = False
        self.assertIn("until this window closes", said(self.card()))
        self.ai.keyless = True  # there is nothing to forget
        self.assertNotIn("until this window closes", said(self.card()))

    async def test_removing_the_service_is_asked_first(self):
        for sure in (False, True):
            with patch.object(ai_service, "confirm", AsyncMock(return_value=sure)):
                await ai_service.remove_service(self.shell)
            self.assertEqual(self.ai.remove.await_count, int(sure))


if __name__ == "__main__":
    unittest.main()
