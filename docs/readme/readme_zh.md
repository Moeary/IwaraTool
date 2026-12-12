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

告别繁琐的命令行！拥有现代化界面的 Iwara 批量下载器，支持 Windows、macOS、Linux、Android，也能用 Docker 部署到 NAS 在浏览器中使用，小白也能一键下载作者全视频。

## 软件预览

![demo](../iwaratool_demo.gif)

各页面、深色主题与手机布局的截图见 **[软件预览](../preview.md)**。

## 能做什么

- **批量下载**：在“下载”页粘贴作者、播放列表、搜索或视频链接，一次下完。没下完的任务下次打开程序会接着继续；大文件多连接分段下载，中断后按段续传。
- **搜索与浏览**：搜索 Iwara 与 Oreno3D，中日英标签候选；首页可自定义栏目（我的订阅、热门，或任意标签 / 关键词）。已有的视频会有标记。搜索栏一行集中来源、搜索记录、跳页和每行显示数量，滚动时自动收起；从视频页返回时回到原来的位置。
- **先看再下**：点击封面进入详情页：内置播放器、点赞、作者、标签、相关推荐与评论。播放中可切换画质（登录后可看原画，否则为 540p），从上次停止处继续，记住播放倍速，支持快退快进和截图。播放时离开视频页，视频会缩到窗口一角继续播放；也可在最小化后继续播放。
- **iwara.tv 与 iwara.ai**：Ctrl+Shift+S 一键切换浏览的站点，两站共用账号；粘贴的链接和订阅都按各自的站点处理。
- **Hanime1（开发版，18+）** 从侧栏「站点」直接切换。无需登录即可搜索、播放、下载，在「订阅」查看本机关注和本机收藏。首页可自定义订阅更新、最新视频和热度排行。搜索页可选分类、组合标签和排序。登录后从「订阅 → 我的收藏」打开稍后观看和播放清单。切回 Iwara，在「订阅 → 我的点赞」查看点赞视频。资料库按站点筛选本机或 NAS 记录。[使用指南](../guide/usage.md)
- **关注作者**：订阅作者和播放列表，新视频一目了然，只下载新增的部分。
- **能播放的资料库**：已下载的视频以表格 / 列表 / 封面查看，支持筛选、NFO 标签、上一个 / 下一个与自动连播，删除记录可撤销。低画质的视频可以更高画质重新下载，拿到更好的画质才替换原文件；临时文件页集中管理为观看而临时下载的文件。
- **只下想要的**：下载规则可按点赞、播放、日期、标签和标题关键词筛选，每个页面还能记住各自的规则。
- **按你的习惯命名**：选一个命名预设或直接编辑模板，从菜单插入字段，实时显示最终文件名。
- **交给远端 aria2**：把下载交给 NAS 上的 aria2；资料库标为“远端”而不会当成本机文件，封面缓存在本机，填写挂载目录或 HTTP 地址即可播放。
- **整理已有文件**：修复中心以分步流程批量重命名或重新整理已下载的视频，执行前可预览。会参考旧文件名中的日期区分相近标题，可按状态筛选列表；文件名匹配到多个视频时可以手动挑选。
- **上传前的准备**：上传压缩可把视频压到 Iwara 的 300 / 600MB 上限以内（H.264 + AAC、MP4、不低于 720p），封面预览提前展示上传后可选的 16 张封面。需要本机装有 ffmpeg。
- **适配各种窗口**：宽窗口为侧栏，窄窗口与手机为抽屉和底栏；中 / 英 / 日界面，深浅色主题，系统通知，Windows 托盘 / macOS 程序坞常驻，开机自启与备份。
- **Android**：在手机和平板上浏览、搜索、订阅、下载与播放，支持画中画和可在通知栏控制的后台播放；新版 APK 可直接覆盖安装升级。
- **NAS 版**：用 Docker 部署到 NAS 或服务器，凭密码在任何浏览器中使用；桌面版与安卓版也可以连接它，把下载交给 NAS，资料库直接播放 NAS 上的文件。WebAssembly 演示页在 NAS 有 HTTPS 域名时同样可以连接。见 [NAS 与网页版](../guide/web.md)。

## 快速开始

1. 从 [Releases](https://github.com/Moeary/IwaraTool/releases) 下载最新版本并运行。（如何选择版本、macOS 首次启动被拦截怎么办、代理怎么填，见 [安装与上手](../guide/install.md)。）
2. 需要下载私有视频或导入关注作者时，点侧栏底部的账号入口登录。
3. 在 `下载` 页粘贴链接并点“下载”，弹出的面板会列出将要加入的内容和使用的规则。
4. 在 `订阅` 页关注作者或播放列表并下载新增内容；下载好的视频在 `资料库` 中查看。

更多：[安装与上手](../guide/install.md) · [使用指南](../guide/usage.md) · [参考文档（支持的链接、命名占位符、从源码构建）](../guide/reference.md) · [本地数据与缓存](../guide/data.md) · [NAS 与网页版：Docker 服务器、客户端连接、WebAssembly 演示](../guide/web.md) · [Wiki](https://github.com/Moeary/IwaraTool/wiki)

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
