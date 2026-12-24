"""A made-up DLsite Play account for trying its pages without a real one.

    pixi run python scripts/tools/demo_dlsite_play.py [main.py options]

Points a throw-away data folder at it (DLsite Play enabled and chosen, signed in) and starts the app with
the options, such as ``--viewport 1280x800 --platform android --route /search --shot out.png``.
``IWARATOOL_DEMO_GUEST=1`` leaves the account signed out; ``IWARATOOL_DEMO_STEP`` does something once the
window is up (see ``_after_mount``).

Every work, circle, voice actor and genre is invented, covers are the offline demo's artwork and a track is a
tone. The site is answered for inside this process, so nothing is asked of the real one.
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import random
import re
import runpy
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent.parent
sys.path[:0] = [str(ROOT), str(TOOLS)]

# The tests' made-up site, loaded alone: their package sets up a data folder of its own.
_spec = importlib.util.spec_from_file_location("dlsite_fixtures", ROOT / "scripts/tests/core/dlsite_fixtures.py")
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

CIRCLES = ("月の工房", "雨音ラボ", "Quiet Lantern", "ねこのひげ", "星屑放送局")
VOICES = ("青葉 みなと", "小川 はる", "白石 ことり", "Hoshino Aki", "水無瀬 りん", "三日月 そら")
TITLES = ("雨の日の図書館", "灯台守の子守唄", "猫カフェの午後", "星見の丘でおやすみ", "古書店の夜", "雪の駅の待合室",
          "森の耳かき小屋", "茶屋の軒先で", "夜行列車の隣の席", "海辺の宿の朝", "時計職人と人形", "花火の帰り道")
GENRES = {1: ("癒し", "治愈", "Healing"), 2: ("耳かき", "掏耳朵", "Ear cleaning"), 3: ("バイノーラル", "双耳录音", "Binaural"),
          4: ("環境音", "环境音", "Ambient sound"), 5: ("ささやき", "耳语", "Whispering"), 6: ("日常", "日常", "Everyday life")}
SERIES = ("", "", "図書館の日々", "", "旅する音", "")
AUDIO, OTHERS = 40, 24


def _build() -> None:
    rng = random.Random(7)
    fx.WORKS.clear()
    fx.SALES.clear()
    fx.GENRES.clear()
    fx.GENRES.update({number: dict(zip(("ja_JP", "zh_CN", "en_US"), names)) for number, names in GENRES.items()})
    for n in range(AUDIO + OTHERS):
        voice = n < AUDIO
        code = f"RJ0100{n:04d}" if n % 9 else f"VJ0100{n:04d}"
        part = f" {n // len(TITLES) + 1}" if n >= len(TITLES) else ""
        circle = CIRCLES[n % len(CIRCLES)]
        cast = rng.sample(VOICES, 1 + n % 2)
        fx.WORKS[code] = fx.work(
            code, TITLES[n % len(TITLES)] + part, work_type="MNG" if not voice else "MUS" if n % 8 == 5 else "SOU",
            age=("all", "r15", "r18", "all")[n % 4], playable=n != 11,
            maker={"id": f"RG{n % len(CIRCLES)}", "name": {"ja_JP": circle}, "name_phonetic": None},
            genre_ids=sorted(rng.sample(sorted(GENRES), 3)),
            tags=[{"id": k, "name": name, "classification": "voice_by"} for k, name in enumerate(cast)]
            + [{"id": 9, "name": "鈴木 あお", "classification": "scenario_by"},
               {"id": 10, "name": "Mira Holt", "classification": "illust_by"}],
            series={"title_id": "S", "name": name} if (name := SERIES[n % len(SERIES)]) else None,
            release_date=f"2025-{1 + n % 12:02d}-{1 + n % 27:02d}T15:00:00.000000Z")
        fx.SALES.append({"workno": code, "sales_date": f"2026-{1 + n % 11:02d}-{1 + (n * 7) % 27:02d}T12:00:00Z"})


def _manifest(code: str) -> dict:
    names = ("ようこそ", "雨の音と紅茶", "左の耳から", "右の耳も", "おやすみなさい")
    playfile: dict = {}
    main, extra = [], []
    for n, name in enumerate(names, 1):
        main += [fx.file(f"{n:02d}_{name}.wav", n, "wav"), fx.file(f"{n:02d}_{name}.wav.vtt", 20 + n, "vtt")]
        playfile[f"{fx.hashed(n)}.wav"] = fx.audio(n, 180.0)
        playfile[f"{fx.hashed(20 + n)}.vtt"] = {"type": "vtt", "length": 20, "vtt": {
            "optimized": {"name": f"{fx.hashed(120 + n)}.json"}}}
    extra.append(fx.file("おまけ_フリートーク.mp3", 9, "mp3"))
    playfile[f"{fx.hashed(9)}.mp3"] = fx.audio(9, 95.0)
    loose = [fx.file("台本.txt", 40, "txt"), fx.file("ジャケット.jpg", 41, "jpg"), fx.file("PV.mp4", 42, "mp4")]
    playfile[f"{fx.hashed(40)}.txt"] = {"type": "text", "length": 30, "text": {
        "optimized": {"name": f"{fx.hashed(140)}.txt", "length": 900}}}
    playfile[f"{fx.hashed(41)}.jpg"] = {"type": "image", "length": 999_000, "image": {
        "optimized": {"name": f"{fx.hashed(141)}.jpg", "crypt": True}}}
    playfile[f"{fx.hashed(42)}.mp4"] = {"type": "video", "length": 7_000_000, "video": {
        "optimized": {"name": f"{fx.hashed(142)}.m3u8"}}}
    return {"workno": code, "revision": "r1", "hash": "x", "playfile": playfile, "tree": [
        fx.folder(code, code, fx.folder("本編", f"{code}/本編", *main), fx.folder("特典", f"{code}/特典", *extra), *loose)]}


SAID = ("いらっしゃい。雨、まだやまないね。", "この席、窓のそばだから音がよく聞こえるんだ。", "紅茶、いれておいたよ。",
        "ゆっくり息を吸って……はい、吐いて。", "少しだけ近くで話すね。", "眠くなったら、そのまま目を閉じていいよ。")
SCRIPT = "《台本》\n\n" + "\n\n".join(f"{n + 1}. {line}" for n, line in enumerate(SAID * 4))


class DemoSite(fx.Site):
    def __init__(self):
        super().__init__()
        self._tone = b""

    def _audio(self) -> bytes:
        if not self._tone:
            from demo_asmr import DemoAsmr

            self._tone = DemoAsmr().audio()
        return self._tone

    def get(self, url, **kwargs):
        parts = urlsplit(url)
        name = parts.path.rsplit("/", 1)[-1]
        if parts.netloc == "img.dlsite.jp":
            import demo_fixture

            return fx.Response(body=demo_fixture.artwork(name), headers={"Content-Type": "image/png"})
        if name == "ziptree.json":
            return fx.Response(data=_manifest(parts.path.split("/")[-2]))
        if name.endswith(".json"):
            return fx.Response(data={"webvtt": [
                {"start_time": f"00:{n * 5 // 60:02d}:{n * 5 % 60:02d}.000", "subtitles": [SAID[n % len(SAID)]],
                 "end_time": f"00:{(n * 5 + 4) // 60:02d}:{(n * 5 + 4) % 60:02d}.500"} for n in range(34)]})
        if name.endswith(".txt"):
            return fx.Response(body=SCRIPT.encode())
        data = self._audio()
        span = re.match(r"bytes=(\d+)-(\d*)", (kwargs.get("headers") or {}).get("Range") or "")
        start = int(span[1]) if span else 0
        chunk = data[start:int(span[2]) + 1 if span and span[2] else None]
        headers = {"Content-Type": "audio/mpeg", "Accept-Ranges": "bytes", "Content-Length": str(len(chunk))}
        if span:
            headers["Content-Range"] = f"bytes {start}-{start + len(chunk) - 1}/{len(data)}"
        return fx.Response(206 if span else 200, body=chunk, headers=headers)


def _after_mount(shell) -> None:
    """Sign in, then ``IWARATOOL_DEMO_STEP``: ``login`` (the sign-in dialog), ``play`` (the open work's
    queue), ``expanded`` (and the full view), ``played`` (a few works in the history first), ``pages``
    (``page_check``)."""
    step = os.environ.get("IWARATOOL_DEMO_STEP", "")

    async def later() -> None:
        if not os.environ.get("IWARATOOL_DEMO_GUEST"):
            await shell.dlsite_account.sign_in(fx.SID, False)
        if step == "pages":
            import page_check

            await page_check.visit(shell)
        if step == "login":
            from app.ui.components.dlsite_account import open_login

            await asyncio.sleep(1)
            open_login(shell)
        if step == "played":
            for n, code in enumerate(list(fx.WORKS)[:6]):
                key = f"dlsite-{code}"
                shell.play_history.core.started(key, "dlsite", title=TITLES[n], author=CIRCLES[n % 5], cover="", trail=())
                shell.play_history.core.progress(key, 60_000, 180_000, listened_ms=60_000,
                                                 part=(f"{key}-{fx.hashed(2)}", "02_雨の音と紅茶", 1, 6))
            shell.play_history.state.revision += 1
            shell.dlsite_home.account_changed()
        if step in ("play", "expanded"):
            model = shell.works.model(shell.state.path.rsplit("/", 1)[-1])
            for _ in range(100):
                if model.state.work is not None and model.state.nodes:
                    break
                await asyncio.sleep(0.1)
            await shell.audio.play(model.state.work, model.state.nodes)
            shell.audio.state.expanded = step == "expanded"

    shell.page.run_task(later)


def main(args: list[str]) -> None:
    os.environ["IWARATOOL_DATA_DIR"] = tempfile.mkdtemp(prefix="IwaraTool-dlsite-")
    os.chdir(ROOT)
    sys.argv = [str(ROOT / "main.py"), *args]
    from app.ui.runner import prepare_environment

    prepare_environment(ROOT)
    from app.config import app_config
    from app.core.dlsite import client, media
    from app.ui.services.classic_import import OFFERED_KEY
    from app.ui.stores import app_state

    _build()
    site = DemoSite()
    client.session = media.session = lambda kind="pages": site
    app_config.dlsite_enabled = True
    app_config.set_ui_value("browse_source", "dlsite")
    app_config.set_ui_value(OFFERED_KEY, True)  # no offer to import this Mac's real data into the throw-away folder
    mounted = app_state.register_shell

    def register(shell) -> None:
        mounted(shell)
        _after_mount(shell)

    app_state.register_shell = register
    runpy.run_path(str(ROOT / "main.py"), run_name="__main__")


if __name__ == "__main__":
    main(sys.argv[1:])
