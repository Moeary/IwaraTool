# Reference: Platforms, URLs, Internals and Build

[简体中文](./reference.md) | [日本語](./reference_ja.md) | [Back to README](../../readme.md)

Details that most users never need. The README keeps only what helps you get started.

## Platform notes

- **Windows**: download `IwaraTool-Windows-amd64-<version>.zip` from [Releases](https://github.com/Moeary/IwaraTool/releases), extract it and run `IwaraTool.exe`. Data lives in `data/` beside the program, so extracting into the folder of an older version keeps its data. A tray icon and launch at login are available.
- **macOS** has a ZIP for Apple Silicon, built and smoke-tested on an Apple Silicon runner (the last Intel ZIP is v1.4.0). Extract `IwaraTool.app` and drag it into Applications. See [Installation and First Steps](./install_en.md) for the first-launch prompt and proxy settings.
  - Data lives in `~/Library/Application Support/IwaraTool/`; downloads default to `~/Downloads/IwaraTool/`.
  - Update by replacing the `.app`; your data is kept.
- **Android**: `IwaraTool-Android-<version>.apk`. Every release is signed with the same long-lived key, so a new APK installs over the old one as an update and keeps the data.
- The **Linux** x86-64 ZIP is built on Ubuntu 24.04. See [Installation and First Steps](./install_en.md#linux-installation-and-updates) for runtime dependencies.

## Supported URL types

```text
https://www.iwara.tv/profile/username
https://www.iwara.tv/profile/username/videos
https://www.iwara.tv/playlist/xxxxxxxx
https://www.iwara.tv/video/xxxxxxxx
https://www.iwara.tv/videos?sort=date
https://www.iwara.tv/videos?tags=2d&sort=likes
https://api.iwara.tv/videos?tags=2d&sort=date
```

With Hanime1 enabled, Search and Downloads accept video links such as `https://hanime1.me/watch?v=<numeric ID>`. Open **Categories & tags** in Search to combine filters. Wide screens also show categories and sort orders directly. A Hanime1 `/search` link restores the filters.

With ASMR.one enabled, Downloads accepts work links such as `https://asmr.one/work/RJ<number>`. The work's recommended files wait on the list first. Searching for an RJ code finds that work directly.

`sort` supports: `date`, `trending`, `popularity`, `views`, `likes`.

`tags` supports see the [Tag index](../iwara_tags.md).

## Naming templates

A naming template decides where each video is saved under the download folder. In the rule editor you can pick a preset, or build one by choosing fields and typing the text between them (`_`, `-`, a space, or `/` to start a new folder). The full template stays editable, with a live preview.

| Placeholder | Meaning |
| --- | --- |
| `{author}` | Author account ID (for example `user154126`) |
| `{username}` | Author nickname |
| `{title}` / `{id}` / `{slug}` | Video title / ID / URL slug |
| `{YYYY-MM-DD}` `{date}` / `{YYYY}` / `{MM}` / `{DD}` | Publish date and its parts |
| `{quality}` | Downloaded quality |
| `{views}` `{likes}` `{comments}` | Counters |
| `{duration}` | Length in seconds |
| `{rating}` | Content rating |

`.mp4` is appended automatically. Reserved Windows names, over-long paths and illegal characters are fixed automatically.

## Under the hood

- **Download engine**: valid `X-Version` signature calculation, quality fallback (`Source -> 540 -> 360`), and a stateful scheduler that avoids early URL expiration. Optional aria2 RPC.
- **Reliability**: size and resume verification for downloads, back-off retries and pacing for API requests, SQLite WAL, rotating logs (`data/logs/`).
- **Persistence**: the task queue is saved and recovered after a safe exit; history and subscriptions live in SQLite. See [Local Data and Caches](./data_en.md).
- **Search**: live Iwara API plus the Oreno3D bridge; tag suggestions come from a bundled trilingual dictionary.
- **API notes**: [API.md](../API.md).

## Run / Build from source

Dependencies are managed by [pixi](https://pixi.prefix.dev/latest/).

```shell
pixi install
pixi run start        # Run the application
pixi run demo         # Offline demo: made-up data, your real data untouched
pixi run demo-guest   # Browse as a guest and try local saves and follows
pixi run demo-dual    # Two simulated accounts and a temporary library
pixi run test         # Run the test suite
pixi run test-dart    # Test the Dart control added by the build (needs Flutter)
pixi run build        # Package this system's desktop app into dist/ (macOS: --install adds the test copy)
pixi run apk          # Build the Android APK (needs the Android SDK)
pixi run screenshots  # Screenshot every window size with demo data
pixi run pages        # Open every page of the demos (phone, tablet, desktop) and list those that cannot be drawn
pixi run i18n         # Collect the UI texts and check the translations
pixi run crawl        # Crawl tag data (updates docs/iwara_tags.md)
pixi task list        # List every task
```

Code convention: a `.py` file stays within 500 lines; split a longer one by task, so that it stays readable and maintainable. `scripts/tests/core/test_file_length.py` checks this; the files that were already longer are listed there and may only get shorter.

`pixi run demo-guest` opens Hanime1 as a guest. The demo discards local saves and follows when you quit.

`pixi run demo-asmr` opens an offline ASMR.one demo. The works, circles and tracks are made up; the tracks are tones generated with FFmpeg, with subtitles, texts and images, so you can try playback, lyrics, downloads and the library.

On macOS, `pixi run start` prepares a development client with the project icon under `build/dev-client/`. The first launch may take a little longer. `pixi run demo-dual` uses two simulated accounts and temporary data. Try switching sites, saving videos, following creators and viewing likes. With FFmpeg and libx264 on the PATH, you can play and download a generated 12-second test clip. No real credentials are needed.

In a macOS or Linux shell, the first command opens the Hanime1 guest lists. The others use simulated accounts to open Hanime1 Home, Search and Subscriptions, then Iwara liked videos. Subscription routes in `demo-dual` default to Iwara.

```sh
pixi run demo-guest --route /subscriptions
pixi run demo-dual --route /home
pixi run demo-dual --route /search
IWARATOOL_DEMO_SITE=hanime1 pixi run demo-dual --route /subscriptions
pixi run demo-dual --route /subscriptions/likes
pixi run demo-asmr --route /detail/video/asmr-900104
```

`pixi run build` packages the desktop app for this system with `flet build` (`--platform apk` builds Android; it needs the Android SDK and normally runs in CI; `--platform web` builds the WebAssembly static page, which `scripts/tools/web_smoke.py` starts in headless Chrome, see [Web](./web_en.md)). `pixi run web` runs the server. Android releases are signed with one long-lived key: set `FLET_ANDROID_SIGNING_KEY_STORE` (the .jks path), `FLET_ANDROID_SIGNING_KEY_STORE_PASSWORD` and `FLET_ANDROID_SIGNING_KEY_ALIAS` before building, and the script checks the APK's certificate against `RELEASE_CERT_SHA256` in `scripts/tools/build.py`. CI reads the repository secrets `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD` and `ANDROID_KEY_ALIAS`; a tagged release fails without them.
