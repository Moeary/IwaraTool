"""A stand-in for the AI service in demo runs: any address and key are taken, and the demo's lines come back from a
small table.

``main.py --demo`` puts it in place of the requests (``app/core/openai_api.py``), so that a demo never talks to a
service.
"""
from __future__ import annotations

import re
import time

ADDRESS, MODEL = "https://ai.example.com/v1", "demo-small"
MODELS = ["demo-large", "demo-small", "demo-tiny"]
SECONDS = 0.04  # for a line

SAID = {
    "Welcome back.": ("欢迎回来。", "歡迎回來。", "Welcome back.", "おかえりなさい。"),
    "The rain has not stopped since this morning, so stay a while and listen to it with me.": (
        "雨从早上一直下到现在，留一会儿，陪我听听雨声吧。", "雨從早上一直下到現在，留一會兒，陪我聽聽雨聲吧。",
        "It has been raining since this morning. Stay a while and listen with me.",
        "朝からずっと雨がやまないの。しばらくここで、一緒に聴いていって。"),
    "这边坐吧，茶刚刚泡好。": ("来这边坐，茶刚泡好。", "來這邊坐，茶剛泡好。", "Come and sit here. The tea is just ready.",
                            "こちらへどうぞ。お茶がちょうど入ったところです。"),
    "目を閉じて、ゆっくり息を吸って。": ("闭上眼睛，慢慢吸气。", "閉上眼睛，慢慢吸氣。", "Close your eyes and breathe in slowly.",
                                      "目を閉じて、ゆっくり息を吸って。"),
    "Is it too close? I will move a little further away, and then we can start with the left side.": (
        "会不会太近了？我稍微离远一点，然后从左边开始。", "會不會太近了？我稍微離遠一點，然後從左邊開始。",
        "Too close? Let me move back a little, and we start on the left.",
        "近すぎるかな。少し離れるね。それじゃあ、左側から始めましょう。"),
}
LANGUAGES = ("zh-Hans", "zh-Hant", "en", "ja")


def _translated(text: str, language: str) -> str:
    before, colon, said = text.partition(": ")
    return before + colon + SAID.get(said, (said,) * 4)[LANGUAGES.index(language)]


def install() -> None:
    from app.core import openai_api
    from app.core.translation import LANGUAGES as OFFERED

    def ask(_service, _model, instructions, text, _tool) -> tuple[list[dict], str]:
        language = next(item.key for item in OFFERED if f"into {item.english}." in instructions)
        rows = re.findall(r"^(\d+)\|(.*)$", text.partition("<lines>")[2].partition("</lines>")[0], re.M)
        time.sleep(SECONDS * len(rows))
        return [{"lines": [{"number": int(number), "text": _translated(said, language)} for number, said in rows]}], ""

    openai_api.models = lambda _service: list(MODELS)
    openai_api.ask = ask
