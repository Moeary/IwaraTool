"""What the subtitle translation shows: its sheet, the set-up dialog, its ways in and its settings card."""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from app.core.asmr.lyrics import Line
from app.core.translation import MODELS, language, lines
from app.i18n import pinned_language
from app.ui.components import audio_more, audio_subtitle_sheet, translation_key, translation_sheet
from app.ui.layout import LayoutState
from app.ui.pages.settings import translation as card_page
from app.ui.stores.audio_translation import TranslationState
from app.ui.stores.claude_key import KeyState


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
    texts = []
    for item in everything(control):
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
        self.key = SimpleNamespace(state=KeyState(), ready=False, offered=True, can_keep=True, enter=AsyncMock(return_value=True),
                                   forget=AsyncMock())
        self.state = TranslationState(words=30, ahead=30, subtitles=1, dollars_ahead=0.02)
        self.translation = SimpleNamespace(
            state=self.state, key=self.key, language=language("zh-Hans"), model=MODELS[0], count=AsyncMock(),
            start=AsyncMock(), stop=Mock(), set_view=Mock(), set_language=Mock(), set_model=Mock(), set_whole=Mock(),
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


class SheetTests(Case):
    async def test_without_a_key_it_only_explains(self):
        shown = self.sheet()
        self.assertIn("Nothing is sent", said(shown))
        self.assertFalse([item for item in everything(shown) if isinstance(item, (ft.Dropdown, ft.SegmentedButton))])
        with patch.object(translation_sheet, "open_key") as opened:
            pressed(shown, "What it does and set-up…").on_click(None)
        self.shell.page.pop_dialog.assert_called_once()  # one sheet at a time
        opened.assert_called_once()
        self.effects.call_args.args[0]()
        self.translation.count.assert_not_called()
        self.key.state.error = "no longer valid"
        self.assertIn("no longer valid", said(self.sheet()))

    async def test_ready_it_says_what_a_start_takes(self):
        self.key.ready = True
        shown = self.sheet()
        self.effects.call_args.args[0]()
        self.translation.count.assert_called_once()
        self.assertIn("30 lines · about $0.02", said(shown))
        pressed(shown, "Translate").on_click(None)
        self.translation.start.assert_called_once()
        into, model = [item for item in everything(shown) if isinstance(item, ft.Dropdown)]
        self.assertEqual((into.value, model.value), ("zh-Hans", MODELS[0].id))
        into.on_select(SimpleNamespace(control=SimpleNamespace(value="ja")))
        self.translation.set_language.assert_called_once_with("ja")
        tracks = next(item for item in everything(shown) if isinstance(item, ft.SegmentedButton))
        tracks.on_change(SimpleNamespace(control=SimpleNamespace(selected=["all"])))
        self.translation.set_whole.assert_called_once_with(True)
        self.assertNotIn("not for all ages", said(shown))
        self.shell.audio.adult = True
        self.translation.already_there.return_value = True
        self.assertIn("not for all ages", said(self.sheet()))
        self.assertIn("in this language already", said(self.sheet()))

    async def test_a_run_shows_its_way_and_can_be_stopped(self):
        self.key.ready = True
        self.state.running, self.state.total, self.state.name = True, 30, "Track 1"
        shown = self.sheet()
        bar = next(item for item in everything(shown) if isinstance(item, ft.ProgressBar))
        self.assertIsNone(bar.value)  # at work, nothing back yet
        self.state.done, self.state.dollars, self.state.found = 15, 0.004, 15
        shown = self.sheet()
        self.assertIn("15 of 30 lines · < $0.01 so far · Track 1", said(shown))
        self.assertTrue(all(item.disabled for item in everything(shown) if isinstance(item, ft.Dropdown)))
        pressed(shown, "Stop").on_click(None)
        self.translation.stop.assert_called_once()
        with self.assertRaises(StopIteration):
            pressed(shown, "Delete this translation…")

    async def test_done_it_offers_the_texts_and_nothing_to_pay_for(self):
        self.key.ready = True
        self.state.found, self.state.ahead, self.state.made_by = 30, 0, MODELS[1].id
        self.state.report = "The subtitles are translated."
        shown = self.sheet()
        self.assertIn("Translated into 简体中文 by Sonnet 5.6.", said(shown))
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
        self.key.ready = False  # the key is gone, the translation stays
        self.assertIn("Translated into", said(self.sheet()))

    async def test_its_ways_in(self):
        button = translation_sheet.TranslationButton.__wrapped__

        def ways() -> tuple[bool, bool, bool]:
            """In the corner of the lines, in the More sheet, in the subtitle sheet."""
            more = [item.title.value for item in everything(audio_more.MoreSheet.__wrapped__())
                    if isinstance(item, ft.ListTile)]
            sheet = said(audio_subtitle_sheet.SubtitleSheet.__wrapped__())
            return isinstance(button("red"), ft.IconButton), "Translate subtitles" in more, "Translate with Claude…" in sheet

        self.assertEqual(ways(), (False, False, True))  # not set up: named in one place
        self.key.offered = False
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
    def dialog(self, then=None) -> ft.AlertDialog:
        self.enterContext(patch.object(ft.AlertDialog, "update"))
        self.enterContext(patch.object(translation_key, "notice"))
        translation_key.open_key(self.shell, then)
        dialog = self.shell.page.show_dialog.call_args.args[0]
        dialog.open = True
        return dialog

    async def test_it_says_what_leaves_the_device_before_it_takes_a_key(self):
        for name in ("en", "zh", "ja"):
            with pinned_language(name):
                text = said(self.dialog())
                for fact in ("Anthropic", "IP", "30", "claude.ai", *(item.short for item in MODELS)):
                    self.assertIn(fact, text, name)
        self.key.enter.assert_not_called()

    async def test_a_key_that_works_closes_it_and_leads_on(self):
        then = Mock()
        dialog = self.dialog(then)
        field = next(item for item in everything(dialog) if isinstance(item, ft.TextField))
        self.assertTrue(field.password)
        field.value = "sk-1"
        self.key.enter.return_value = False
        self.key.state.error = "refused"
        await dialog.actions[1].on_click(None)
        self.assertTrue(dialog.open and field.value)
        self.assertIn("refused", said(dialog))
        then.assert_not_called()
        self.key.enter.return_value = True
        await field.on_submit(None)
        self.assertEqual((self.key.enter.await_args.args, self.key.enter.await_args.kwargs["keep"]), (("sk-1",), True))
        self.assertEqual((dialog.open, field.value), (False, ""))
        then.assert_called_once()

    async def test_cancelling_during_the_check_takes_no_key(self):
        then = Mock()
        dialog = self.dialog(then)

        async def slow(_text, *, keep, still):
            dialog.actions[0].on_click(None)
            return still()

        self.key.enter = slow
        await dialog.actions[1].on_click(None)
        then.assert_not_called()
        self.assertFalse(dialog.open)

    async def test_an_open_connection_gets_no_key(self):
        self.key.offered = False
        with patch.object(translation_key, "notice") as notice:
            translation_key.open_key(self.shell)
        notice.assert_called_once()
        self.shell.page.show_dialog.assert_not_called()

    def test_amounts(self):
        self.assertEqual([translation_key.money(value) for value in (0, 0.0004, 0.184, 2.5)], ["$0.00", "< $0.01", "$0.18", "$2.50"])


class CardTests(Case):
    def card(self, saved: int = 0) -> ft.Control:
        states = iter(((0, Mock()), (saved, Mock())))  # the refresh count, then the number saved
        with patch.object(ft, "use_state", lambda _first: next(states)), \
                patch.object(card_page, "buttons", lambda *controls: ft.Row(list(controls))):
            return card_page.TranslationCard.__wrapped__()

    async def test_it_shows_choices_once_there_is_a_key(self):
        shown = self.card()
        self.assertIn("nothing is sent", said(shown))
        self.assertFalse([item for item in everything(shown) if isinstance(item, ft.Dropdown)])
        self.key.offered = False
        self.assertIn("HTTPS", said(self.card()))
        self.key.ready, self.key.state.kept = True, True
        shown = self.card(saved=2)
        self.assertEqual(len([item for item in everything(shown) if isinstance(item, ft.Dropdown)]), 2)
        self.assertIn("2 subtitles", said(shown))
        with patch.object(card_page, "confirm", AsyncMock(return_value=True)):
            pressed(shown, "Delete all…").on_click(None)
            await asyncio.sleep(0.01)
        self.translation.clear.assert_awaited_once()

    async def test_removing_the_key_is_asked_first(self):
        for sure in (False, True):
            with patch.object(translation_key, "confirm", AsyncMock(return_value=sure)):
                await translation_key.remove_key(self.shell)
            self.assertEqual(self.key.forget.await_count, int(sure))


if __name__ == "__main__":
    unittest.main()
