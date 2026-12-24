# 参考：平台说明、链接类型、内部机制与构建

[English](./reference_en.md) | [日本語](./reference_ja.md) | [返回 README](../readme/readme_zh.md)

这里是大多数用户用不到的细节；README 只保留上手所需的内容。

## 平台说明

- **Windows**：从 [Releases](https://github.com/Moeary/IwaraTool/releases) 下载 `IwaraTool-Windows-amd64-<版本>.zip`，解压后运行 `IwaraTool.exe`；数据保存在程序旁的 `data/`，解压到旧版所在文件夹即可沿用旧数据。支持托盘图标与开机自启。
- **macOS** 提供 Apple Silicon ZIP，在 Apple Silicon 运行器上构建并执行启动检查（Intel 版最后提供到 v1.4.0）。解压得到 `IwaraTool.app` 后拖入「应用程序」。首次启动与代理配置见 [安装与上手](./install.md)。
  - 数据保存在 `~/Library/Application Support/IwaraTool/`，默认下载至 `~/Downloads/IwaraTool/`。
  - 更新请替换 `.app`，数据会保留。
- **Android**：`IwaraTool-Android-<版本>.apk`。所有版本使用同一把长期签名密钥，新版可直接覆盖安装升级，数据保留。
- **Linux** 提供在 Ubuntu 24.04 构建的 x86-64 ZIP，运行依赖见 [安装与上手](./install.md#linux安装与更新)。

## 支持的 URL 类型

```text
https://www.iwara.tv/profile/username
https://www.iwara.tv/profile/username/videos
https://www.iwara.tv/playlist/xxxxxxxx
https://www.iwara.tv/video/xxxxxxxx
https://www.iwara.tv/videos?sort=date
https://www.iwara.tv/videos?tags=2d&sort=likes
https://api.iwara.tv/videos?tags=2d&sort=date
```

启用 Hanime1 后，搜索和下载都接受视频链接 `https://hanime1.me/watch?v=<数字编号>`。在搜索页点「分类与标签」可组合条件，宽屏也可直接点分类或排序。粘贴原站 `/search` 链接可还原条件。

启用 ASMR.one 后，下载页接受作品链接 `https://asmr.one/work/RJ<编号>`，作品的推荐文件会先列在待下载列表里。在搜索页输入 RJ 号会直接找到该作品。

`sort` 支持：`date`、`trending`、`popularity`、`views`、`likes`。

`tags` 支持详见 [标签索引](../iwara_tags.md)。

## 命名规则

命名规则决定每个视频保存在下载目录下的哪个位置。在规则编辑页可以直接选预设，也可以逐个选字段、再填写字段之间的文字（`_`、`-`、空格，或用 `/` 进入下一级文件夹）拼出来；完整规则仍可手动编辑，并带实时预览。

| 占位符 | 含义 |
| --- | --- |
| `{author}` | 作者账号 ID（例如 `user154126`） |
| `{username}` | 作者昵称 |
| `{title}` / `{id}` / `{slug}` | 视频标题 / ID / 链接别名 |
| `{YYYY-MM-DD}` `{date}` / `{YYYY}` / `{MM}` / `{DD}` | 发布日期及其年、月、日 |
| `{quality}` | 下载的画质 |
| `{views}` `{likes}` `{comments}` | 播放、点赞、评论数 |
| `{duration}` | 时长（秒） |
| `{rating}` | 内容分级 |

末尾会自动补上 `.mp4`；Windows 保留名、过长路径和非法字符会被自动处理。

## 内部机制

- **下载调度**：支持 `X-Version` 签名计算，画质自动回退（`Source -> 540 -> 360`），状态机调度减少 URL 过期问题；可选 aria2 RPC。
- **稳健性**：下载完成度校验与断点续传校验，API 请求自动退避重试并限速，SQLite WAL，滚动日志（`data/logs/`）。
- **持久化**：任务队列在安全退出后自动恢复；历史与订阅保存在 SQLite。详见 [本地数据与缓存](./data.md)。
- **搜索**：Iwara 实时 API 加 Oreno3D 桥接；标签候选来自内置的中日英词典。
- **API 说明**：[API_zh.md](../API_zh.md)。

## 从源码运行 / 构建

依赖使用 [pixi](https://pixi.prefix.dev/latest/) 管理。

```shell
pixi install
pixi run start        # 运行程序
pixi run demo         # 离线演示：虚构数据，不碰真实数据
pixi run demo-guest   # 双站游客演示，试用本机收藏与关注
pixi run demo-dual    # 双站演示，使用模拟账号和临时资料库
pixi run test         # 运行测试
pixi run test-dart    # 运行打包时加入的 Dart 控件的测试（需要本机有 Flutter）
pixi run build        # 打包当前系统的桌面版到 dist/（macOS 加 --install 装成测试版）
pixi run apk          # 打包 Android APK（需要 Android SDK）
pixi run screenshots  # 用演示数据按各种窗口尺寸截图
pixi run pages        # 逐一打开演示里的每一页（手机、平板、桌面尺寸），列出画不出来的
pixi run i18n         # 汇总界面文本，检查中英日翻译
pixi run crawl        # 抓取标签数据（更新 docs/iwara_tags.md）
pixi task list        # 列出全部任务
```

代码约定：单个 `.py` 文件不超过 500 行，太长时按职责拆分，保证可读、好维护。`scripts/tests/core/test_file_length.py` 会检查；早先已超长的文件列在其中，只能变短，不能变长。

`pixi run demo-guest` 直接以游客身份打开 Hanime1，退出后不保留演示中的收藏与关注。

`pixi run demo-asmr` 打开 ASMR.one 离线演示：作品、社团和音轨都是虚构的，音轨是 FFmpeg 生成的提示音，带字幕、文本和图片，可试用播放、歌词、下载和资料库。

在 macOS 上，`pixi run start` 会在 `build/dev-client/` 中生成带项目图标的开发客户端，首次启动可能稍慢。`pixi run demo-dual` 使用临时数据和两站的模拟账号。可切站、试用收藏和订阅、查看点赞，系统有 FFmpeg 和 libx264 时，还能播放及下载本机生成的 12 秒测试片。演示不需要真实凭据，退出后不要依赖演示数据继续工作。

在 macOS 或 Linux 终端中，第一条命令打开 Hanime1 游客的本机列表。其余命令使用模拟账号，依次打开 Hanime1 首页、搜索、订阅和 Iwara 点赞。`demo-dual` 的订阅路径默认选择 Iwara。

```sh
pixi run demo-guest --route /subscriptions
pixi run demo-dual --route /home
pixi run demo-dual --route /search
IWARATOOL_DEMO_SITE=hanime1 pixi run demo-dual --route /subscriptions
pixi run demo-dual --route /subscriptions/likes
pixi run demo-asmr --route /detail/video/asmr-900104
```

`pixi run build` 用 `flet build` 打包当前系统的桌面版（`--platform apk` 打包 Android，需要 Android SDK，平时由 CI 构建；`--platform web` 打包 WebAssembly 静态页面，`scripts/tools/web_smoke.py` 可在无头 Chrome 中试启动，见 [网页版](./web.md)）。服务器版用 `pixi run web` 运行。Android 发布版用同一把长期密钥签名：设置 `FLET_ANDROID_SIGNING_KEY_STORE`（.jks 路径）、`FLET_ANDROID_SIGNING_KEY_STORE_PASSWORD` 与 `FLET_ANDROID_SIGNING_KEY_ALIAS` 后构建，脚本会核对 APK 证书与 `scripts/tools/build.py` 的 `RELEASE_CERT_SHA256` 一致；CI 从仓库 secrets `ANDROID_KEYSTORE_BASE64`、`ANDROID_KEYSTORE_PASSWORD`、`ANDROID_KEY_ALIAS` 读取，打标签发版时缺少密钥会直接失败。
