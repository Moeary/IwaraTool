# IwaraTool

![logo](./docs/iwaratool_logo.png)

<p align="center">
  <a href="https://github.com/Moeary/IwaraTool/releases"><img alt="Release" src="https://img.shields.io/github/v/release/Moeary/IwaraTool?color=9b8cf2"></a>
  <a href="https://github.com/Moeary/IwaraTool/actions/workflows/test.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/Moeary/IwaraTool/test.yml?branch=dev&label=tests"></a>
  <img alt="License" src="https://img.shields.io/badge/License-MIT-f4a6c8">
  <br>
  <a href="https://www.python.org/"><img alt="Python" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white"></a>
  <a href="https://flet.dev/"><img alt="Flet" src="https://img.shields.io/badge/Flet-1.1.3-7B61FF"></a>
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

Say goodbye to tedious command-line tools! An Iwara batch downloader with a modern interface for Windows, macOS, Linux and Android, which also runs on a NAS with Docker for use in a browser, so anyone can download all of a creator's videos with one click.

## Preview

![demo](./docs/iwaratool_demo.gif)

Every page, the dark theme and the phone layout as still screenshots: **[Screenshots](./docs/preview.md)**

## What you can do

- **Download in bulk**: paste creator, playlist, search or video links on the Downloads page and download everything in one go. Unfinished tasks pick up again the next time you open the app, and large files download over several connections and resume part by part.
- **Search and browse**: search Iwara and Oreno3D, get tag suggestions in Chinese, English and Japanese, and build a Home page of your own rows (your subscriptions, hot lists, any tag or keyword). Videos you already have are marked. The search bar keeps the source, history, page jump and videos per row in one line and slides away while you scroll; back from a video, the results are where you left them.
- **Watch before you download**: click a cover to open its page with the built-in player, likes, the author, tags, related posts and comments. The player switches quality while playing (Source when signed in, otherwise 540p), resumes where you stopped, remembers your speed, skips back and forward and saves screenshots. Leave the page while it plays and the video goes on in a corner window; it can also keep playing while the window is minimized.
- **iwara.tv and iwara.ai**: switch the site you browse with Ctrl+Shift+S; both share one account, and pasted links and subscriptions always use their own site.
- **Hanime1 (development build, 18+)** opens from the sidebar Site menu. Browse, play, download, save videos and follow creators on your device without signing in. Customize Home with subscription updates, new videos and rankings. Choose categories, tags and sorting in Search. Sign in for **Subscriptions → Saved**, including Watch later and playlists. Switch back to Iwara for **Subscriptions → Liked videos**. Filter your local or NAS library by site. [Usage guide](./docs/guide/usage_en.md)
- **Follow creators**: subscribe to authors and playlists, see new videos at a glance, and download only what's new.
- **A library that plays**: every downloaded video in a table, list or cover view with filters, NFO tags, previous / next and autoplay; deletions can be undone. Videos saved in a low quality can be downloaded again in a better one, replacing the old file only when a better quality arrives, and a Temporary files page keeps the copies downloaded just for watching.
- **Download only what you want**: rules filter by likes, views, date, tags and title keywords, and each page can remember its own rule.
- **Name files your way**: pick a naming preset or edit the template, insert fields from a menu and see the resulting file name live.
- **Hand downloads to a remote aria2**: let aria2 on your NAS download; the library marks them "On NAS" (never as local files), covers stay cached here, and a mounted folder or HTTP address lets you play them.
- **Tidy existing files**: the Repair Center renames or reorganizes downloaded videos in a step-by-step flow with a preview. It reads the date in old file names to tell similar titles apart, filters the list by state, and lets you pick the right video when a name matches several.
- **Get ready to upload**: the upload compressor fits a video under Iwara's 300 / 600 MB limit (H.264 + AAC, MP4, at least 720p) and the cover preview shows the 16 cover choices Iwara will offer. Needs ffmpeg.
- **Fits every window**: a sidebar on wide windows, a navigation drawer and bottom bar on narrow ones and phones; Chinese / English / Japanese, light and dark themes, system notifications, a tray icon (Windows) or Dock (macOS), launch at login and backups.
- **Android**: browse, search, subscribe, download and play on your phone or tablet, with picture-in-picture and optional background playback controlled from the notification; new APKs install over the old one as an update.
- **On a NAS**: run it on a NAS or server with Docker and use it from any browser behind a password, or connect the desktop and Android apps to it so the NAS does the downloading and the library plays from it. A WebAssembly demo page can connect to your NAS too, given an HTTPS domain. See [NAS and Web](./docs/guide/web_en.md).

## Quick Start

1. Download the latest version from [Releases](https://github.com/Moeary/IwaraTool/releases) and run it. (Which file to pick, the macOS first-launch prompt and proxy setup: see [Installation and First Steps](./docs/guide/install_en.md).)
2. Sign in from the account entry at the foot of the sidebar if you want private videos or the authors you follow.
3. Paste a link on `Downloads` and click Download; a sheet shows what will be queued and with which rule.
4. Use `Subscriptions` to follow authors or playlists and download what's new; downloaded videos appear in `Library`.

More: [Installation](./docs/guide/install_en.md) · [Usage Guide](./docs/guide/usage_en.md) · [Reference (supported links, naming placeholders, build from source)](./docs/guide/reference_en.md) · [Local Data and Caches](./docs/guide/data_en.md) · [NAS and Web: Docker server, connecting apps, WebAssembly demo](./docs/guide/web_en.md) · [Wiki](https://github.com/Moeary/IwaraTool/wiki)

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
