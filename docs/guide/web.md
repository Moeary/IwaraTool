# NAS 与网页版：Docker 服务器、客户端连接 NAS、WebAssembly 演示页

[English](./web_en.md) | [日本語](./web_ja.md) | [返回 README](../readme/readme_zh.md)

在 NAS 或服务器上运行 IwaraTool 的 Docker 镜像后，它同时是：

- **网页前端**：在任何浏览器里打开 `http://<NAS>:8550`，凭密码使用完整界面；
- **下载后端**：桌面版、安卓版（以及 WebAssembly 页面）可以在「设置 → 下载 → NAS 上的 IwaraTool」中连接它，把下载与资料库交给 NAS。本机休眠或关机时 NAS 继续下载，资料库直接播放 NAS 上的文件。

| | 下载与资料库 | 订阅、搜索、设置 | 需要 |
| --- | --- | --- | --- |
| 桌面版 / 安卓版（未连接 NAS） | 本机 | 本机 | — |
| 桌面版 / 安卓版（已连接 NAS） | NAS | 本机 | 能访问到 NAS 的地址（局域网 IP 即可） |
| NAS 的网页界面 | NAS | NAS | 浏览器 |
| WebAssembly 演示页 | 未连接时没有；连接后在 NAS 上 | 浏览器 | 连接时，NAS 需有 HTTPS 域名 |

## 服务器版（Docker）

镜像发布在 GHCR：`ghcr.io/moeary/iwaratool`，支持 `linux/amd64` 与 `linux/arm64`。标签：`1.5.0` 这类具体版本、`1.5` 这类小版本，以及跟随正式版的 `latest`（预发布版只有具体版本标签）。镜像内已带 ffmpeg 与 aria2。

1. 下载仓库里的 [`docker-compose.yml`](../../docker-compose.yml) 到一个空目录；
2. 把 `IWARATOOL_WEB_PASSWORD` 改成你自己的密码，按需修改 `PUID` / `PGID`、端口与挂载目录；
3. 运行：

```sh
docker compose up -d
```

然后在浏览器打开 `http://<服务器地址>:8550`，输入密码登录。每个浏览器标签页是一个独立会话，共享同一个下载队列、资料库与账号。

不用 compose 时：

```sh
docker run -d --name iwaratool --restart unless-stopped -p 8550:8550 \
  -e IWARATOOL_WEB_PASSWORD='换成你的密码' -e PUID=1000 -e PGID=1000 -e TZ=Asia/Shanghai \
  -v "$PWD/data:/data" -v "$PWD/downloads:/downloads" \
  ghcr.io/moeary/iwaratool:latest
```

### 目录与权限

- `/data`：设置、历史、订阅、任务与日志（相当于桌面版的数据目录）。启动时会自动交给 `PUID:PGID`。
- `/downloads`：默认下载目录。需要 `PUID:PGID` 可写；在群晖等 NAS 上，用 `id -u` / `id -g` 查出共享文件夹所有者的编号填进去。
- 想下载到其他目录或在“修复中心”里整理已有文件：把它挂载进容器（如 `/volume1/video:/media`），并设置 `IWARATOOL_WEB_ROOTS=/media`，文件夹选择器就会列出它。

服务器上没有“打开文件夹”、外部播放器与窗口相关的功能；下载完成的文件可在任务、资料库或视频菜单中选“保存到本机”，由浏览器下载到你正在用的电脑或手机。

### 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `IWARATOOL_WEB_PASSWORD` | — | 访问密码，**必填**（只监听 127.0.0.1 时可省略） |
| `IWARATOOL_WEB_PASSWORD_FILE` | — | 改为从文件读取密码（Docker secrets） |
| `IWARATOOL_WEB_NO_AUTH` | `0` | `1` = 不要密码；只在前面有自己的登录代理（Authelia 等）时使用 |
| `IWARATOOL_WEB_HOST` / `IWARATOOL_WEB_PORT` | `0.0.0.0` / `8550`（镜像内） | 监听地址与端口 |
| `IWARATOOL_WEB_ROOTS` | — | 文件夹选择器额外列出的目录，`:` 分隔 |
| `IWARATOOL_WEB_NAME` | `IwaraTool-<容器 ID>` | 客户端连上 NAS 后显示的服务器名称；不在容器里时默认为主机名 |
| `PUID` / `PGID` / `UMASK` | `1000` / `1000` / `022` | 运行身份与新文件权限 |
| `TZ` | — | 时区，影响界面、日志与文件名中的日期和时间 |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | 信任哪些反向代理的 `X-Forwarded-*` 头 |
| `IWARATOOL_WEB_ALLOWED_ORIGINS` | `https://moeary.github.io` | 允许哪些其他网站的页面（WebAssembly 页）连接此服务器，`,` 分隔；`*` 为不限，留空为都不允许 |
| `FLET_SESSION_TIMEOUT` | `600` | 断线后保留会话的秒数 |
| `IWARATOOL_WEB_LOG_LEVEL` | `warning` | 服务器日志级别 |

登录状态用 Cookie 保存 30 天；修改密码后所有浏览器都需要重新登录。设置 → 存储里有“退出此浏览器的登录”。连续输错密码会逐渐变慢，10 次后锁定 15 分钟。

### 反向代理（HTTPS）

界面通过 WebSocket 通信，代理必须转发 `Upgrade` 头。代理与容器在同一台机器时，设置 `FORWARDED_ALLOW_IPS="*"`（或代理的地址），让 IwaraTool 识别 HTTPS、给 Cookie 加上 `Secure`，并允许在页面里登录 Hanime1 等站点和填写翻译密钥。

Caddy：

```
iwara.example.com {
    reverse_proxy 127.0.0.1:8550
}
```

nginx：

```nginx
location / {
    proxy_pass http://127.0.0.1:8550;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 1d;
    proxy_buffering off;          # 视频按需流式传输
}
```

### 更新

```sh
docker compose pull && docker compose up -d
```

有新版本时，界面里的更新提示也会给出这条命令。数据在 `/data` 中，不受更新影响。

### 不用 Docker：从源码运行

```sh
git clone https://github.com/Moeary/IwaraTool.git && cd IwaraTool
IWARATOOL_WEB_PASSWORD='换成你的密码' pixi run web -- --host 0.0.0.0
```

`pixi run web-demo` 用演示数据在本机试用。服务器上需要自行安装 ffmpeg 与 aria2（可选）。

用 systemd 常驻（示例，按实际路径修改）：

```ini
# /etc/systemd/system/iwaratool.service
[Unit]
Description=IwaraTool web server
After=network-online.target

[Service]
User=iwaratool
WorkingDirectory=/opt/IwaraTool
Environment=IWARATOOL_WEB_PASSWORD_FILE=/etc/iwaratool/password
Environment=IWARATOOL_DATA_DIR=/var/lib/iwaratool
ExecStart=/usr/local/bin/pixi run web -- --host 0.0.0.0
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```sh
sudo systemctl daemon-reload && sudo systemctl enable --now iwaratool
```

## 桌面版 / 安卓版连接 NAS

1. 在 NAS 上按上文部署并设置访问密码；
2. 在桌面版或安卓版中打开「设置 → 下载 → NAS 上的 IwaraTool」，填写地址（如 `http://192.168.1.10:8550`，或反代后的 `https://` 域名）与访问密码，点「连接」。

连接后：

- 下载页显示的是 NAS 的任务与待确认列表；从首页、搜索、详情页、订阅加入的下载都交给 NAS，按 **NAS 的** 规则、画质与命名保存（在 NAS 的网页界面里修改）。本机的「规则」页与本机下载相关设置会暂时隐藏；
- 资料库显示 NAS 的记录，播放、标记已看、重命名、删除、更高画质重下都在 NAS 上进行；「保存到本机」会用系统浏览器从 NAS 下载文件；
- 订阅、搜索历史、首页栏目与其他设置仍保存在各自的设备上；但搜索结果、订阅与视频页上的“已下载 / 已移走 / 下载中”标记与播放的已下载副本都按 **NAS 的** 记录与任务显示，本机以前的下载记录不会混进来（断开后再次显示）。没有连接时不会读取 NAS 上的任何记录；
- 设备通过一次性配对拿到自己的令牌（保存在数据目录的 `nas_backend.json`）。

在同一张卡片里可以「断开」，下载与资料库回到本机，NAS 上的文件与任务保持不变，NAS 也会把这台设备从配对列表中移除。

### 已配对的设备

NAS 网页界面的「设置 → 下载 → 已配对的设备」列出每台连接过的设备，以及它的配对时间、最近使用时间和地址。在这里可以单独移除某台设备（例如丢失的手机），其他设备不受影响；被移除的设备会提示重新连接。修改 NAS 的访问密码会让所有设备一起退出。列表保存在 NAS 数据目录的 `paired_devices.json`。

### 把本机以前的资料库带到 NAS

连接 NAS 后，本机以前下载的视频仍留在本机资料库里（断开后可见），不会自动上传。想让 NAS 也认得它们：

1. 把视频文件拷到 NAS 的下载目录（子文件夹随意，文件名保持不变；封面图放在视频旁边、同名即可）；
2. 在「设置 → 下载 → NAS 上的 IwaraTool」点「导入本机资料库」。

NAS 会按文件名中的视频 ID（找不到时按相同的文件名）在下载目录里找到每个视频，并补上本机记录的标题、作者、标签、下载与观看日期，以后也不会重复下载。NAS 上找不到文件的记录会跳过；NAS 已有的视频保留 NAS 的记录，只补“已看”。拷入更多文件后可以再导入一次。

从 v1.5.0 起，导入窗口会按来源站点列出记录数。混合资料库默认只勾选 Iwara，未勾选的记录不会发送到 NAS。请在客户端和 NAS 端都启用 Hanime1，保留文件名中的 `hanime1-编号`。如果视频已改名，两端的文件名需一致，NAS 上还需有与视频同名、含对应 Hanime1 编号的 `.nfo` 文件。目录共用的 `movie.nfo` 不用于确认身份。编号冲突、文件已归属其他记录时会跳过。旧版或未启用该功能的 NAS 仍可导入 Iwara 记录。

导入前客户端会核对 NAS 支持的站点。若无法勾选 Hanime1，请将客户端与 NAS 都升级到 v1.5.0 或更高版本，并在两端启用该站点。

Hanime1 登录与 NAS 下载连接相互独立。客户端只向下载服务器发送所选作品的信息，不会发送 Hanime1 会话。直接使用服务器的 Web 界面登录时，必须通过 HTTPS 或本机地址访问。会话会发送到该 IwaraTool 服务器，仅保存在当前标签页对应的服务端会话内存中。请只在信任的服务器上登录，共用设备上使用完请退出。

在客户端使用 Hanime1 时，本机关注和本机收藏留在当前设备，不会随资料库导入 NAS。直接使用服务器 Web 界面时，两份列表仅保存在当前标签页对应的服务端会话内存中。

## WebAssembly 演示页

Release 中的 `IwaraTool-Web-v<版本>.zip` 是纯静态网站：解压后放到任何静态托管（GitHub Pages、Cloudflare Pages、nginx 目录……）即可，IwaraTool 的 Python 代码在访问者的浏览器里运行。首次加载约下载 20–30 MB（Pyodide 从 jsDelivr CDN 获取），之后由浏览器缓存。

**默认是演示模式**：帖子、作者与封面都是虚构的离线数据，可以随意浏览界面，演示数据不会保存；演示视频无法播放。

**连接你自己的 NAS 后**可登录 Iwara、观看视频，并把下载交给 NAS（「设置 → 下载」，连接后页面会重新加载）。由于浏览器的安全限制，这有几个前提：

- Iwara 的接口只接受来自其官网的跨站请求，所以页面通过 NAS 的 `/relay` 访问 Iwara（只转发到 Iwara 的域名，需要配对令牌）；
- HTTPS 页面不能访问 `http://` 地址或局域网 IP：NAS 需要一个 **HTTPS 域名**（反向代理 + 证书、Cloudflare Tunnel、Tailscale Funnel 等）；
- NAS 需允许页面所在的网站：`IWARATOOL_WEB_ALLOWED_ORIGINS` 默认已包含官方演示页 `https://moeary.github.io`，自行部署的页面请把它的地址加进去。

连接信息与设置保存在当前浏览器的 IndexedDB 中，清除网站数据会一并删除。

部署在子路径时（如 `https://<用户>.github.io/IwaraTool/`），从源码重新构建并指定路径：

```sh
pixi run build --platform web --base-url /IwaraTool/
```

页面使用 `#/settings` 这样的地址，静态托管无需配置重写规则。
