# IwaraTool

![logo](./docs/iwaratool_logo.png)

<p align="center">
  <a href="https://github.com/Moeary/IwaraTool/releases"><img alt="Release" src="https://img.shields.io/github/v/release/Moeary/IwaraTool?color=9b8cf2"></a>
  <a href="https://github.com/Moeary/IwaraTool/actions/workflows/test.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/Moeary/IwaraTool/test.yml?branch=dev&label=tests"></a>
  <img alt="License" src="https://img.shields.io/badge/License-MIT-f4a6c8">
  <br>
  <a href="https://www.python.org/"><img alt="Python" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white"></a>
  <a href="https://flet.dev/"><img alt="Flet" src="https://img.shields.io/badge/Flet-1.2.0-7B61FF"></a>
  <a href="https://flutter.dev/"><img alt="Flutter" src="https://img.shields.io/badge/Flutter-02569B?logo=flutter&logoColor=white"></a>
  <a href="https://pixi.sh/"><img alt="pixi" src="https://img.shields.io/badge/pixi-conda--forge-FFC107?logo=condaforge&logoColor=black"></a>
  <a href="https://www.sqlite.org/"><img alt="SQLite" src="https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white"></a>
  <a href="https://ffmpeg.org/"><img alt="FFmpeg" src="https://img.shields.io/badge/FFmpeg-007808?logo=ffmpeg&logoColor=white"></a>
  <a href="https://aria2.github.io/"><img alt="aria2" src="https://img.shields.io/badge/aria2-RPC-5A6F7F"></a>
  <a href="https://github.com/features/actions"><img alt="GitHub Actions" src="https://img.shields.io/badge/GitHub_Actions-2088FF?logo=githubactions&logoColor=white"></a>
  <br>
  <img alt="Windows" src="https://img.shields.io/badge/Windows-0078D4?logo=data:image/svg%2bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCI+PHBhdGggZmlsbD0id2hpdGUiIGQ9Ik0wIDBoMTEuNHYxMS40SDB6TTEyLjYgMEgyNHYxMS40SDEyLjZ6TTAgMTIuNmgxMS40VjI0SDB6TTEyLjYgMTIuNkgyNFYyNEgxMi42eiIvPjwvc3ZnPg==">
  <img alt="macOS" src="https://img.shields.io/badge/macOS-000000?logo=apple&logoColor=white">
  <img alt="Linux" src="https://img.shields.io/badge/Linux-FCC624?logo=linux&logoColor=black">
  <img alt="Android" src="https://img.shields.io/badge/Android-3DDC84?logo=android&logoColor=white">
  <a href="https://github.com/Moeary/IwaraTool/pkgs/container/iwaratool"><img alt="Docker" src="https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white"></a>
  <img alt="WebAssembly" src="https://img.shields.io/badge/WebAssembly-654FF0?logo=webassembly&logoColor=white">
</p>

[简体中文](./docs/readme/readme_zh.md) | [日本語](./docs/readme/readme_ja.md)

IwaraTool is a video player and batch downloader for **Iwara** and **Hanime1** (optional, 18+), plays and downloads **ASMR.one** audio works, streams the audio works you bought on **DLsite**, and plays your own **Jellyfin** or **Emby** server (all optional). Watch public videos without signing in, save a search, or send downloads to a NAS. It runs on Windows, macOS, Linux and Android, with a Docker server for browser access.

**[New in v1.6.6](./docs/releases/v1.6.6.md)** · [Subtitle translation](./docs/guide/usage_en.md#translating-the-subtitles-of-audio-works-optional) · [DLsite Play](./docs/guide/usage_en.md#audio-works-bought-on-dlsite-play-optional) · [Several sites](./docs/guide/usage_en.md#several-sites) · [AI agents](./docs/guide/mcp_en.md) · [Jellyfin and Emby](./docs/guide/usage_en.md#jellyfin-and-emby-optional) · [Play history](./docs/guide/usage_en.md#play-history) · [ASMR.one](./docs/guide/usage_en.md#asmrone-audio-works-optional) · [Guest mode](./docs/guide/usage_en.md#guest-mode) · [Quick search](./docs/guide/usage_en.md#quick-search) · [NAS setup](./docs/guide/web_en.md)

## Preview

![demo](./docs/iwaratool_demo.gif)

Every page, the dark theme and the phone layout as still screenshots: **[Screenshots](./docs/preview.md)**

## What you can do

- **Switch sites** from the sidebar, or from the site's name at the top of a phone's pages. The app starts on iwara.tv, which shares its account with iwara.ai. Turn on Hanime1 (18+, experimental), ASMR.one, DLsite Play, Jellyfin or Emby under **Settings → Manage sites**. The site menu lists only the sites you use, in your order, and you can take a search along to the next one.
- **Listen to audio works** on ASMR.one. Browse works, circles, voice actors and tags; play a work with an audio bar that follows you across pages, lyrics from its subtitles that can float over other windows, the work's picture or one of yours behind the player, A-B loop, time bookmarks, speed, repeat and a sleep timer; download the chosen files into one folder per work. The library shows each work as one row that plays offline. Audio works you bought on DLsite play the same way after you sign in, online only. Connect an AI service of your own (OpenAI or any other with its Responses API) and subtitles are translated as you listen (off by default).
- **Play your Jellyfin or Emby server**: enter its address under **Settings → Manage sites** and sign in to browse its libraries with filters, search one library, and play with resume synced to the server, subtitles, audio tracks, intro and credits skipping and the next episode after a countdown. A customizable Home can put the library you use most first, and items, or a whole season at once, download into a folder of their own.
- **Find what you watched**: one play history on this device covers every site, by item or as a timeline of each day with the time spent on each site, and statistics of what you play most. Each entry keeps the pages that led to it, so one click goes back to the search or series where you found it. A Continue row on Home picks up where you stopped, and privacy mode keeps titles off the system's media controls.
- **Browse as a guest** and bookmark videos on your device. Find them in **Subscriptions → Local saves**. On Hanime1 you can also follow creators locally. On Iwara, sign in to see **Subscriptions → Liked videos**.
- **Customize Home** with subscriptions and popular videos. Add tags or keywords on Iwara, or choose new uploads, releases and rankings on Hanime1. Search Iwara or Oreno3D with multilingual tag suggestions, or combine categories and tags on Hanime1.
- **Reuse a search** with the starred magnifier, `Ctrl+K` or `⌘K`. Give a combination of filters a name and run it again with a different keyword. Each site has its own saved searches and history.
- **Watch and resume** in the built-in player. Covers show progress. Change quality or speed, take screenshots and keep watching in the mini player as you browse. Listen mode keeps the sound going with the screen locked, and a sleep timer stops it. On Iwara, sign in for source quality when available.
- **Download in bulk** by selecting videos or pasting [supported links](./docs/guide/reference_en.md) into Downloads. Iwara supports author and playlist subscriptions. You can download just the new items. Interrupted downloads resume, and the library can filter local or NAS records by site.
- **A library that plays**: every downloaded video in a table, list or cover view with filters, NFO tags, previous / next and autoplay; deletions can be undone. Videos saved in a low quality can be downloaded again in a better one, replacing the old file only when a better quality arrives, and a Temporary files page keeps the copies downloaded just for watching.
- **Download only what you want**: rules filter by likes, views, date, tags and title keywords, and each page can remember its own rule.
- **Name files your way**: pick a naming preset or edit the template, insert fields from a menu and see the resulting file name live.
- **Hand downloads to a remote aria2**: let aria2 on your NAS download; the library marks them "On NAS" (never as local files), covers stay cached here, and a mounted folder or HTTP address lets you play them.
- **Tidy existing files**: the Repair Center renames or reorganizes downloaded videos in a step-by-step flow with a preview. It reads the date in old file names to tell similar titles apart, filters the list by state, and lets you pick the right video when a name matches several.
- **Get ready to upload**: the upload compressor fits a video under Iwara's 300 / 600 MB limit (H.264 + AAC, MP4, at least 720p) and the cover preview shows the 16 cover choices Iwara will offer. Needs ffmpeg.
- **Fits every window**: a sidebar on wide windows, a navigation drawer and bottom bar on narrow ones and phones; Chinese / English / Japanese, light and dark themes, system notifications, a tray icon (Windows) or Dock (macOS), launch at login and backups.
- **Android**: browse, search, subscribe, download and play on your phone or tablet, with picture-in-picture and optional background playback controlled from the notification; new APKs install over the old one as an update.
- **On a NAS**: run it on a NAS or server with Docker and use it from any browser behind a password, or connect the desktop and Android apps to it so the NAS does the downloading and the library plays from it. A WebAssembly demo page can connect to your NAS too, given an HTTPS domain. See [NAS and Web](./docs/guide/web_en.md).
- **AI agents**: turn on the built-in MCP server (off by default, desktop and NAS) and let Claude Code and others refresh subscriptions, download, follow progress and repair files. See [AI agents](./docs/guide/mcp_en.md).

## Quick Start

1. Download the latest version from [Releases](https://github.com/Moeary/IwaraTool/releases) and run it. (Which file to pick, the macOS first-launch prompt and proxy setup: see [Installation and First Steps](./docs/guide/install_en.md).)
2. Start on Iwara, or turn on other sites under **Settings → Manage sites** and choose one in the site menu. Sign in only when you need account features.
3. Open a cover to play a video. Use the bookmark to save it for later or choose **Download** for an offline copy.
4. For a batch, select multiple videos or paste links into **Downloads**. Review the queue and download rules, then find completed videos in **Library**.

More: [Installation](./docs/guide/install_en.md) · [Usage Guide](./docs/guide/usage_en.md) · [Reference (supported links, naming placeholders, build from source)](./docs/guide/reference_en.md) · [Local Data and Caches](./docs/guide/data_en.md) · [NAS and Web: Docker server, connecting apps, WebAssembly demo](./docs/guide/web_en.md) · [AI agents (MCP)](./docs/guide/mcp_en.md) · [Wiki](https://github.com/Moeary/IwaraTool/wiki)

## Feedback

For a problem or a feature you would like, use Settings → About → Feedback → Report a problem or Suggest a feature in the app: it opens a GitHub form with the version, platform and settings filled in, and Export logs makes a zip without your account, tokens or user name to attach. You can also [open an issue](https://github.com/Moeary/IwaraTool/issues/new/choose) directly. If the app does not open, see [Installation · FAQ](./docs/guide/install_en.md#faq).

## Contributing

Pull Requests are very welcome!
Please target the `dev` branch, keep English/Simplified Chinese/Japanese UI text in sync, and run the test suite before submitting (build and test commands: [Reference](./docs/guide/reference_en.md#run--build-from-source)). UI changes should include a screenshot or short recording when practical.

## License

MIT License.

**By downloading this program, you agree to comply with the MIT License. See the LICENSE file for details.**

1. Using this project for any illegal, regulatory-violating purpose or any purpose against public order and good morals is prohibited; the user bears full responsibility for losses caused by non-compliant use.
2. The packaged versions and scripts provided by the project are for personal learning and research only, and may not be used for commercial redistribution or resale without permission.
3. Project maintainers reserve the right to update, suspend, or terminate services and support at any time in accordance with laws and regulations or community feedback.

## Special Thanks

Thanks to [hare1039](https://github.com/hare1039)'s [iwara-dl](https://github.com/hare1039/iwara-dl/tree/master) project for its valuable reference and inspiration, especially in the implementation details of X-Version signature calculation and download link parsing, which played a key role in the development of this project.
