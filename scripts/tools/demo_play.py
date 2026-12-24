"""Fill a Flet window with demo activity for screenshots (``main.py --demo``).

Runs after the window is mounted, on top of ``demo_fixture`` (offline made-up
Iwara): the search route searches, the downloads route queues a few videos and
cancels one, the subscription, library and author routes get seeded records,
the repair route gets a folder of badly named files (``IWARATOOL_DEMO_STEP``:
``options`` / ``preview`` scans / ``done`` also repairs), the tools route loads
``IWARATOOL_DEMO_VIDEO`` (``IWARATOOL_DEMO_TOOL=covers`` for the cover preview,
``IWARATOOL_DEMO_STEP=run`` compresses it); the library route takes ``IWARATOOL_DEMO_STEP=viewer|tags|filters|play|choose``; an ASMR.one work with ``IWARATOOL_DEMO_PLAY=1`` takes ``choose|preview|link|download|expanded`` (the full player: ``IWARATOOL_DEMO_PANEL=cover|lyrics|queue|marks|more|subtitles|backdrop``, and of its translation ``unset|service|models|translate|translating|translated|both``); ``IWARATOOL_DEMO_LOGIN=1`` shows a signed-in account.  Nothing here is imported outside demo runs.
"""
from __future__ import annotations

import asyncio
import os

import demo_fixture


TRANSLATION = ("unset", "service", "models", "translate", "translating", "translated", "both")


async def _translation(shell, step: str) -> None:
    """The subtitle translation (``demo_translation`` answers): not set up, its dialog (at first, and with the models
    listed), ready, at work, done, and both texts in the panel."""
    import demo_translation
    from app.ui.components.ai_service import open_service
    from app.ui.components.translation_sheet import open_translation

    translation = shell.audio.translation
    if step not in ("unset", "service"):
        await translation.ai.use(demo_translation.ADDRESS, "demo-key", demo_translation.MODEL, keep=False)
    if step in ("service", "models"):
        open_service(shell)
        return
    if step in ("translated", "both"):
        translation.set_view("both" if step == "both" else "translated")
        await translation.start()
    if step == "both":
        return
    open_translation(shell)
    if step == "translating":
        translation.set_whole(True)
        shell.page.run_task(translation.start)


async def fill_library(shell) -> None:
    """Library records and six author subscriptions filled by a (fake) refresh."""
    await asyncio.to_thread(demo_fixture.seed, demo_fixture.ROOT)
    await shell.subscriptions.load()
    await shell.subscriptions.reload_items()


async def fill_downloads() -> None:
    from app.core.download.manager import download_manager

    for index in range(3, 11):
        download_manager.add_url(f"https://www.iwara.tv/video/{demo_fixture.video(index)['id']}")
    await asyncio.sleep(1.0)
    tasks = download_manager.get_tasks()
    if len(tasks) > 2:
        download_manager.cancel_task(tasks[-1].task_id)


async def fill_waiting() -> None:
    """A batch on the waiting list: to download, stopped by its rule, downloaded before, and one not offered."""
    from app.core.download.manager import download_manager
    from app.core.rules import rule_store

    rule = rule_store.save("Popular only", {
        "filter_enabled": True, "filter_min_likes_enabled": True, "filter_min_likes": 3000})
    posts = [demo_fixture.video(index) for index in (*range(12, 24), 30)]
    posts[4].update(private=True, fileUrl="")
    preview = await asyncio.to_thread(download_manager.preview_videos, posts, rule_id=rule["id"], label="Winter dances")
    download_manager.stage_preview(preview)


async def fill_repair(shell, step: str) -> None:
    folder = demo_fixture.ROOT / "Unsorted"
    folder.mkdir(parents=True, exist_ok=True)
    # Repair reads IDs of 8+ characters; the fake API answers any ID by its digits.
    names = [f"Iwara - {demo_fixture.video(i)['title']} [demo{i:04d}].mp4" for i in range(4)]
    names += [f"{demo_fixture.video(i)['title']} 1080p (demo{i:04d}).mp4" for i in range(4, 9)]
    names += ["holiday clip.mp4", "untitled (2).mp4"]
    for name in names:
        (folder / name).write_bytes(b"\0" * 1024)
    store = shell.repair
    store.load()
    store.update(folder=str(folder))
    if step:
        store.go(1)
    if step in ("preview", "done"):
        await store.scan()
    if step == "done":
        await store.repair()


async def play(shell, route: str) -> None:
    from app.ui import routes

    parsed = routes.parse(route or "/")
    destination = parsed.destination
    if os.environ.get("IWARATOOL_DEMO_LOGIN"):
        from app.config import app_config
        from app.core.search.normalize import avatar_url

        shell.manager.api.restore_refresh_token("demo-refresh-token")
        user = {"id": "user-demo", "username": "demo_user", "name": "Demo User",
                "avatar": {"id": "avatar-demo_user", "name": "avatar.png", "mime": "image/png"}}
        app_config.username = user["username"]
        app_config.auth_enabled = True
        shell.state.logged_in = True  # the made-up account (avatar, name) for the rail, drawer and panel
        shell.state.profile = {"id": user["id"], "name": user["name"], "username": user["username"],
                               "avatar_url": avatar_url(user)}
        shell.home.on_login_changed()  # Home's account rows were asked before this sign-in
        if os.environ.get("IWARATOOL_DEMO_DUAL") == "1":
            import demo_dual

            await shell.hanime_account.sign_in(demo_dual.SESSION, False)
    if os.environ.get("IWARATOOL_DEMO_PAGES"):
        import page_check

        async def fill() -> None:
            await fill_library(shell)
            await fill_downloads()
            await fill_waiting()
            await fill_repair(shell, "preview")

        await page_check.visit(shell, fill)
        return
    if destination == routes.DETAIL and os.environ.get("IWARATOOL_DEMO_PLAY") and len(parsed.parts) > 1:
        from app.core import asmr

        work_id = int(asmr.native_id(parsed.parts[1]) or 0)
        if work_id:
            # ASMR.one: play the work's queue (IWARATOOL_DEMO_STEP=expanded opens the full view).
            model = shell.works.model(parsed.parts[1])
            for _ in range(300):
                if model.state.work is not None and model.state.nodes:
                    break
                await asyncio.sleep(0.1)
            else:
                return
            if os.environ.get("IWARATOOL_DEMO_STEP") in ("choose", "preview", "preview-lyrics", "preview-picture"):
                # Picking files to download, or a look at the work's read-me.
                if os.environ["IWARATOOL_DEMO_STEP"] == "choose":
                    model.set_choosing(True)
                else:
                    from app.core.asmr.models import IMAGE, files
                    from app.ui.pages.detail.asmr_preview import look_at

                    kind = os.environ["IWARATOOL_DEMO_STEP"].partition("-")[2]
                    node = next(node for node in files(model.state.nodes) if (
                        node.is_subtitle if kind == "lyrics" else node.kind == IMAGE if kind == "picture"
                        else node.ext == "txt"))
                    look_at(shell, model.state.work, work_id, node, model.state.nodes)
                return
            if os.environ.get("IWARATOOL_DEMO_STEP") == "link":
                # A pasted work link: its recommended files wait on the list, then download.
                await shell.downloads.submit_links(model.state.work.raw.get("source_url") or
                                                   f"https://asmr.one/work/{model.state.work.code}", rule_id="")
                await shell.downloads.confirm_staged()
                shell.open(routes.route(routes.DOWNLOADS))
                return
            if os.environ.get("IWARATOOL_DEMO_STEP") == "download":
                # Queue the recommended files, confirm the batch and watch it on the Downloads page.
                await shell.downloads.stage_work(model.state.work, model.chosen(), rule_id="")
                await shell.downloads.confirm_staged()
                if os.environ.get("IWARATOOL_DEMO_PAGE") == "home":
                    await asyncio.sleep(4)
                    shell.select(routes.HOME)
                    return
                if os.environ.get("IWARATOOL_DEMO_PAGE") == "library":
                    await asyncio.sleep(4)  # the demo files finish in a moment
                    shell.select(routes.LIBRARY)
                    await asyncio.sleep(2)
                    from app.ui.pages.library.record import open_record

                    open_record(shell, model.state.work.key)  # the side panel, or its page on a phone
                    if os.environ.get("IWARATOOL_DEMO_LIBRARY_PLAY"):
                        await asyncio.sleep(1)
                        shell.library.play(model.state.work.key + "-6")  # 02 Ear cleaning.mp3
                    return
                shell.open(routes.route(routes.DOWNLOADS))
                return
            await shell.audio.play(model.state.work, model.state.nodes, None)
            if os.environ.get("IWARATOOL_DEMO_STEP") == "expanded":
                await asyncio.sleep(1.5)
                shell.audio.set_expanded(True)
                panel = os.environ.get("IWARATOOL_DEMO_PANEL", "")
                shell.audio.set_panel("lyrics" if panel in TRANSLATION else panel)
                if panel == "more":
                    from app.ui.components.audio_more import open_more

                    open_more(shell)
                elif panel == "subtitles":
                    from app.ui.components.audio_subtitle_sheet import open_subtitles

                    open_subtitles(shell)
                elif panel == "backdrop":
                    from app.ui.components.audio_backdrop_sheet import open_backdrop

                    open_backdrop(shell)
                elif panel in TRANSLATION:
                    await _translation(shell, panel)
            return
    if destination == routes.DETAIL and os.environ.get("IWARATOOL_DEMO_PLAY"):
        from app.core.playback import video_player

        clip = os.environ["IWARATOOL_DEMO_PLAY"]
        if not (demo_fixture.DUAL and clip == "stream"):
            # Show a local clip as the downloaded copy. The dual demo also has an offline stream.
            clip = clip if video_player.is_url(clip) else os.path.abspath(clip)
            video_player.downloaded_copy = lambda *_args, **_kwargs: clip
        model = shell.details.model(*parsed.parts[:2])
        for _ in range(50):
            if model.can_play:
                break
            await asyncio.sleep(0.1)
        model.state.playing = True
        return
    if destination == routes.SEARCH:
        store = shell.search
        if not demo_fixture.DUAL and not shell.state.asmr:
            store.set_source("iwara")
        if os.environ.get("IWARATOOL_DEMO_KEYWORD"):
            store.set_keyword(os.environ["IWARATOOL_DEMO_KEYWORD"])
        await store.search(record=False)
        if os.environ.get("IWARATOOL_DEMO_MENU") and store.cards:
            # Show the action sheet of the first result (what a long press opens on a phone).
            from app.ui.components.video_actions import VideoMenu, open_action_sheet

            card = store.cards[0]
            menu = VideoMenu(shell, scope="search", item_for=lambda c: store.items.get(c.key), on_select=store.toggle)
            actions = await menu.actions(card, touch=True)
            open_action_sheet(shell.page, card.title, actions, lambda action: shell.page.run_task(menu.run, card, action))
    elif destination == routes.SUBSCRIPTIONS and shell.state.hanime:
        return  # Leave the selected guest or account list alone.
    elif destination in (routes.SUBSCRIPTIONS, routes.LIBRARY, routes.AUTHOR) and demo_fixture.ROOT:
        await fill_library(shell)
        step = os.environ.get("IWARATOOL_DEMO_STEP", "")
        if destination == routes.LIBRARY:
            # The page may have read an empty library before the demo files were ready.
            store = shell.library
            await store.load()
            if not step:
                return
            # viewer: the full-size cover; tags: a tag chosen; play: IWARATOOL_DEMO_PLAY in the record's player.
            video_id = parsed.parts[0] if parsed.parts else (store.visible[0]["video_id"] if store.visible else "")
            if step == "tags" and store.tag_list:
                store.toggle_tag(store.tag_list[0][0])
            elif step == "filters":
                store.state.sheet = "all"
            elif step == "viewer" and video_id:
                store.view_cover(video_id)
            elif step == "choose":
                # Long-press on a downloaded record: in the app or in an external player.
                from app.ui.pages.library.record import long_press_record

                found = next((r["video_id"] for r in store.visible if store.state_of(r)[1] == "ok"), "")
                found and long_press_record(shell, found)
            elif step == "play" and video_id and os.environ.get("IWARATOOL_DEMO_PLAY"):
                from app.core.playback import video_player

                clip = os.path.abspath(os.environ["IWARATOOL_DEMO_PLAY"])
                video_player.downloaded_copy = lambda *_args, **_kwargs: clip
                store.play(video_id)
    elif destination == routes.DOWNLOADS:
        await fill_downloads()
        if os.environ.get("IWARATOOL_DEMO_STEP") == "waiting":
            await fill_waiting()
    elif destination == routes.REPAIR and demo_fixture.ROOT:
        await fill_repair(shell, os.environ.get("IWARATOOL_DEMO_STEP", ""))
    elif destination == routes.TOOLS and os.environ.get("IWARATOOL_DEMO_VIDEO"):
        video = os.path.abspath(os.environ["IWARATOOL_DEMO_VIDEO"])
        if demo_fixture.ROOT:
            # Show a neutral path in screenshots: work on a copy in the throw-away data folder.
            import shutil

            folder = demo_fixture.ROOT / "Videos"
            folder.mkdir(parents=True, exist_ok=True)
            video = shutil.copy2(video, folder / os.path.basename(video))
        store = shell.tools
        store.load()
        store.choose_tool(os.environ.get("IWARATOOL_DEMO_TOOL", "compress"))
        for _ in range(100):
            if store.state.ffmpeg_checked and not store.state.ffmpeg_busy:
                break
            await asyncio.sleep(0.1)
        if store.state.tool == "covers":
            await store.load_cover_source(video)
            store.move(5)
        else:
            store.set_output(os.path.join(os.path.dirname(video), "sample_iwara.mp4"))
            await store.load_source(video)
            if os.environ.get("IWARATOOL_DEMO_STEP") == "run":
                await store.start()
