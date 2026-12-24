# IwaraTool

![logo](../iwaratool_logo.png)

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

[English](../../readme.md) | [日本語](./readme_ja.md)

IwaraTool 是一款支持 **Iwara** 和 **Hanime1**（可选，18+）的视频播放器与批量下载器，也能播放和下载 **ASMR.one** 的音声作品、在线收听在 **DLsite** 买过的音声，还能播放自己的 **Jellyfin** 或 **Emby** 媒体服务器（均为可选）。无需登录即可观看公开作品、保存常用搜索，也可以把下载交给 NAS。支持 Windows、macOS、Linux 和 Android，还能用 Docker 部署到服务器，在浏览器里使用。

**[v1.6.5 更新说明](../releases/v1.6.5.md)** · [翻译音声字幕](../guide/usage.md#翻译音声字幕可选) · [DLsite Play 已购音声](../guide/usage.md#dlsite-play-已购音声可选) · [多个站点](../guide/usage.md#多个站点) · [AI 助手](../guide/mcp.md) · [Jellyfin 与 Emby](../guide/usage.md#jellyfin-与-emby可选) · [播放历史](../guide/usage.md#播放历史) · [ASMR.one 音声](../guide/usage.md#asmrone-音声可选) · [游客模式](../guide/usage.md#游客模式) · [快捷搜索](../guide/usage.md#快捷搜索) · [连接 NAS](../guide/web.md)

## 软件预览

![demo](../iwaratool_demo.gif)

各页面、深色主题与手机布局的截图见 **[软件预览](../preview.md)**。

## 能做什么

- **切换站点**　点侧栏顶部的站名，手机上点页面顶部的站名。默认打开 iwara.tv，与 iwara.ai 共用账号。Hanime1（18+，实验性）、ASMR.one、DLsite Play、Jellyfin 和 Emby 在「设置 → 管理站点」打开；站点菜单只列出你在用的，顺序可调，换站后还能接着搜刚才的词。
- **听音声作品**　在 ASMR.one 按作品、社团、声优和标签浏览。播放时底部的音频条跨页面保留，作品带字幕就显示滚动歌词，歌词可以悬浮在其他窗口之上；播放器的背景用作品里的图片，也可以自己选一张；支持 A-B 循环、时间书签、倍速、列表循环和定时停止。所选文件按作品分文件夹下载，资料库里一部作品一行，可离线播放。在 DLsite 买过的音声登录后也能这样听，只支持在线收听。接上自己的 AI 服务（OpenAI 或其他支持 Responses API 的服务）后，可以边听边翻译字幕（默认关闭）。
- **连接 Jellyfin / Emby**　在「设置 → 管理站点」填好自己媒体服务器的地址并登录，就能按媒体库浏览筛选、只搜某个库，播放进度与服务器同步，支持字幕、多音轨、跳过片头片尾和倒计时自动播放下一集。首页可自定义，把常看的媒体库放在最前面；条目可下载到它单独的文件夹，也可以一次下载整季。
- **看过什么一目了然**　各站点的播放记在本机同一份历史里，可按内容看，也可按时间线看每天的每次播放和各站时长，还有最常看常听的统计。每条都记下当时经过的页面，点一下就回到当初找到它的搜索或剧集。首页的「继续观看」接着上次的进度；隐私模式不把标题交给系统媒体控制。
- **免登录收藏**　用书签把视频存到「订阅 → 本机收藏」。在 Hanime1 还可以关注作者，列表保存在当前设备。登录 Iwara 后可在「订阅 → 我的点赞」查看点过赞的视频。
- **自定义首页**　把订阅更新和热门作品放在前面。Iwara 可添加标签或关键词栏目，Hanime1 可选最新上传、最新发行和热度排行。搜索支持 Iwara、Oreno3D 的中日英标签候选，以及 Hanime1 的分类和标签组合。
- **快捷搜索**　点带星标的放大镜，或按 `Ctrl+K`（Mac 用 `⌘K`），给常用筛选条件起个名字。下次可以直接重跑，也可以只换关键词。常用搜索和历史记录按站点分开。
- **继续播放**　封面显示观看进度。内置播放器支持续播、切换画质、记忆倍速、截图和小窗播放；听音模式可锁屏继续播放声音，并可定时停止。Iwara 登录后可选原画，具体以作品提供的画质为准。
- **批量下载**　勾选多部作品，或在「下载」页粘贴[支持的链接](../guide/reference.md)。Iwara 可订阅作者和播放列表，只下载新增作品。任务中断后可以续传，资料库可按站点筛选本机或 NAS 记录。
- **能播放的资料库**：已下载的视频以表格 / 列表 / 封面查看，支持筛选、NFO 标签、上一个 / 下一个与自动连播，删除记录可撤销。低画质的视频可以更高画质重新下载，拿到更好的画质才替换原文件；临时文件页集中管理为观看而临时下载的文件。
- **只下想要的**：下载规则可按点赞、播放、日期、标签和标题关键词筛选，每个页面还能记住各自的规则。
- **按你的习惯命名**：选一个命名预设或直接编辑模板，从菜单插入字段，实时显示最终文件名。
- **交给远端 aria2**：把下载交给 NAS 上的 aria2；资料库标为“远端”而不会当成本机文件，封面缓存在本机，填写挂载目录或 HTTP 地址即可播放。
- **整理已有文件**：修复中心以分步流程批量重命名或重新整理已下载的视频，执行前可预览。会参考旧文件名中的日期区分相近标题，可按状态筛选列表；文件名匹配到多个视频时可以手动挑选。
- **上传前的准备**：上传压缩可把视频压到 Iwara 的 300 / 600MB 上限以内（H.264 + AAC、MP4、不低于 720p），封面预览提前展示上传后可选的 16 张封面。需要本机装有 ffmpeg。
- **适配各种窗口**：宽窗口为侧栏，窄窗口与手机为抽屉和底栏；中 / 英 / 日界面，深浅色主题，系统通知，Windows 托盘 / macOS 程序坞常驻，开机自启与备份。
- **Android**：在手机和平板上浏览、搜索、订阅、下载与播放，支持画中画和可在通知栏控制的后台播放；新版 APK 可直接覆盖安装升级。
- **NAS 版**：用 Docker 部署到 NAS 或服务器，凭密码在任何浏览器中使用；桌面版与安卓版也可以连接它，把下载交给 NAS，资料库直接播放 NAS 上的文件。WebAssembly 演示页在 NAS 有 HTTPS 域名时同样可以连接。见 [NAS 与网页版](../guide/web.md)。
- **AI 助手**：启用内置的 MCP 服务器（默认关闭，桌面版与 NAS 版可用）后，可让 Claude Code 等助手刷新订阅、批量下载、查看进度和修复文件。见 [AI 助手](../guide/mcp.md)。

## 快速开始

1. 从 [Releases](https://github.com/Moeary/IwaraTool/releases) 下载最新版本并运行。（如何选择版本、macOS 首次启动被拦截怎么办、代理怎么填，见 [安装与上手](../guide/install.md)。）
2. 直接浏览 Iwara，或在「设置 → 管理站点」打开其他站点，再从站点菜单切换过去。需要账号功能时再登录。
3. 点封面播放。想以后再看就点书签，想离线观看就点「下载」。
4. 批量下载时，勾选多部作品或在「下载」页粘贴链接。核对任务和规则后开始下载，完成后在「资料库」查看。

更多：[安装与上手](../guide/install.md) · [使用指南](../guide/usage.md) · [参考文档（支持的链接、命名占位符、从源码构建）](../guide/reference.md) · [本地数据与缓存](../guide/data.md) · [NAS 与网页版：Docker 服务器、客户端连接、WebAssembly 演示](../guide/web.md) · [AI 助手（MCP）](../guide/mcp.md) · [Wiki](https://github.com/Moeary/IwaraTool/wiki)

## 问题反馈

遇到问题或有想要的功能，可在程序的“设置 → 关于 → 问题反馈”中点“报告问题”或“功能建议”：会在 GitHub 打开已填好版本、平台和设置的表单，“导出日志包”生成的 zip 不含账号、令牌和用户名，可直接附上。也可以直接 [新建 issue](https://github.com/Moeary/IwaraTool/issues/new/choose)。程序打不开时见 [安装与上手 · 常见问题](../guide/install.md#常见问题)。

## 参与贡献

非常欢迎大家提 PR！
请将改动提交到 `dev` 分支，保持英文、简体中文和日文界面文本同步，并在提交前运行完整测试（构建与测试命令见 [参考文档](../guide/reference.md#从源码运行--构建)）。涉及界面变化时，建议附上截图或短视频。

## 许可证

MIT License。

**下载本程序即视为同意遵守 MIT 许可证。详情请参阅 LICENSE 文件。**

1. 禁止将本项目用于任何违法、违规或违背公共秩序与善良风俗的用途；如因违规使用导致损失，责任由用户自行承担。
2. 项目提供的打包版本及脚本仅供个人学习与研究使用，未经许可不得用于商业再发行或转售。
3. 项目维护者保留依据法律法规或社区反馈随时更新、暂停或终止服务与支持的权利。

## 特别感谢

感谢[hare1039](https://github.com/hare1039)的[iwara-dl](https://github.com/hare1039/iwara-dl/tree/master)项目提供的宝贵参考和启发，尤其是在 X-Version 签名计算和下载链接解析方面的实现细节，对本项目的开发起到了重要的推动作用。
