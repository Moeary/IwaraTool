# 网页版：服务器（Docker / NAS）与 WebAssembly 页面

[English](./web_en.md) | [日本語](./web_ja.md) | [返回 README](../readme/readme_zh.md)

IwaraTool 有两种在浏览器里使用的方式：

| | 服务器版 | WebAssembly 页面 |
| --- | --- | --- |
| 运行在哪里 | 你的 NAS / 服务器（Docker 或源码） | 访问者自己的浏览器（Pyodide） |
| 下载、资料库、规则、修复、工具 | ✅ 文件保存在服务器上，可再“保存到本机” | ❌ |
| 浏览、搜索、订阅、播放、登录 | ✅ | ✅ |
| 设置与订阅保存在 | 服务器的数据目录 | 浏览器（IndexedDB） |
| 需要 | 一台常开的机器 | 任意静态网站托管 + 一个中转 |

## 服务器版（Docker）

镜像发布在 GHCR：`ghcr.io/moeary/iwaratool`，支持 `linux/amd64` 与 `linux/arm64`。标签：`1.4.0` 这类具体版本、`1.4` 这类小版本，以及跟随正式版的 `latest`（预发布版只有具体版本标签）。镜像内已带 ffmpeg 与 aria2。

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
| `PUID` / `PGID` / `UMASK` | `1000` / `1000` / `022` | 运行身份与新文件权限 |
| `TZ` | — | 时区，影响日志与文件名中的日期 |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | 信任哪些反向代理的 `X-Forwarded-*` 头 |
| `IWARATOOL_WEB_RELAY_KEY` | — | 开启 `/relay`，供 WebAssembly 页面使用（见下文） |
| `IWARATOOL_WEB_RELAY_ORIGINS` | — | 允许使用中转的网站，`,` 分隔；不填则不限 |
| `FLET_SESSION_TIMEOUT` | `600` | 断线后保留会话的秒数 |
| `IWARATOOL_WEB_LOG_LEVEL` | `warning` | 服务器日志级别 |

登录状态用 Cookie 保存 30 天；修改密码后所有浏览器都需要重新登录。设置 → 存储里有“退出此浏览器的登录”。连续输错密码会逐渐变慢，10 次后锁定 15 分钟。

### 反向代理（HTTPS）

界面通过 WebSocket 通信，代理必须转发 `Upgrade` 头。代理与容器在同一台机器时，设置 `FORWARDED_ALLOW_IPS="*"`（或代理的地址），让 IwaraTool 识别 HTTPS 并给 Cookie 加上 `Secure`。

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

## WebAssembly 页面

Release 中的 `IwaraTool-Web-v<版本>.zip` 是一个纯静态网站：解压后放到任何静态托管（GitHub Pages、Cloudflare Pages、nginx 目录……）即可，IwaraTool 的 Python 代码在访问者的浏览器里运行，不需要服务器进程。首次加载约下载 20–30 MB（Pyodide 从 jsDelivr CDN 获取），之后由浏览器缓存。

页面能浏览、搜索、订阅、登录与播放；下载、资料库、规则、修复中心与工具需要桌面版或服务器版。设置、订阅与搜索历史保存在当前浏览器的 IndexedDB 中，清除网站数据会一并删除。

部署在子路径时（如 `https://<用户>.github.io/IwaraTool/`），从源码重新构建并指定路径：

```sh
pixi run build --platform web --base-url /IwaraTool/
```

页面使用 `#/settings` 这样的地址，静态托管无需配置重写规则。

### 中转（必需）

Iwara 的接口与图片服务器只接受来自 `https://www.iwara.tv` 的跨站请求，所以页面必须通过一个中转访问它们。首次打开时页面会询问中转地址与密钥并检查是否可用；之后可在“设置 → 存储 → 更换中转”中修改。视频直接从 Iwara 的 CDN 播放，不经过中转。

**方式一：用你的 IwaraTool 服务器。** 在服务器上设置 `IWARATOOL_WEB_RELAY_KEY`（一段足够长的随机字符串），建议同时用 `IWARATOOL_WEB_RELAY_ORIGINS` 限定页面所在的网站。页面中填写 `https://<服务器地址>/relay` 与这个密钥。中转只转发到 Iwara 的域名，且不需要访问密码。

**方式二：Cloudflare Worker（免费）。**

1. 在 Cloudflare 控制台选择 Workers & Pages → 创建 → Worker，把 [`scripts/relay/cloudflare-worker.js`](../../scripts/relay/cloudflare-worker.js) 的内容粘贴进去并部署；
2. 在 Worker 的“设置 → 变量和机密”中添加机密 `RELAY_KEY`；可选添加变量 `ALLOWED_ORIGINS`（页面所在网站，`,` 分隔）；
3. 在页面中填写 `https://<名称>.<账户>.workers.dev` 与密钥。

Iwara 本身也在 Cloudflare 之后，可能会拦截来自 Worker 的请求（检查时显示 HTTP 403）。遇到这种情况，请改用服务器中转。

中转能看到经过它的请求，包括登录后的令牌：请只使用你自己部署的中转，并保管好密钥。
