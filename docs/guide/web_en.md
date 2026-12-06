# Web: the Server (Docker / NAS) and the WebAssembly Page

[中文](./web.md) | [日本語](./web_ja.md) | [Back to README](../../README.md)

IwaraTool runs in a browser in two ways:

| | Server | WebAssembly page |
| --- | --- | --- |
| Runs on | your NAS or server (Docker or source) | the visitor's own browser (Pyodide) |
| Downloads, library, rules, repair, tools | ✅ files stay on the server and can be saved to your device | ❌ |
| Browse, search, subscribe, play, sign in | ✅ | ✅ |
| Settings and subscriptions live in | the server's data folder | the browser (IndexedDB) |
| Needs | an always-on machine | any static host + a relay |

## The server (Docker)

The image is on GHCR as `ghcr.io/moeary/iwaratool`, for `linux/amd64` and `linux/arm64`. Tags: exact versions such as `1.4.0`, minor versions such as `1.4`, and `latest`, which follows the stable release (pre-releases get only their exact version). ffmpeg and aria2 are included.

1. Save the repository's [`docker-compose.yml`](../../docker-compose.yml) in an empty folder.
2. Set `IWARATOOL_WEB_PASSWORD` to your own password. Adjust `PUID` / `PGID`, the port and the volumes as needed.
3. Run:

```sh
docker compose up -d
```

Open `http://<server>:8550` and sign in with the password. Each browser tab is its own session. All tabs share one download queue, library and account.

Without compose:

```sh
docker run -d --name iwaratool --restart unless-stopped -p 8550:8550 \
  -e IWARATOOL_WEB_PASSWORD='your password' -e PUID=1000 -e PGID=1000 -e TZ=Europe/Berlin \
  -v "$PWD/data:/data" -v "$PWD/downloads:/downloads" \
  ghcr.io/moeary/iwaratool:latest
```

### Folders and permissions

- `/data` holds settings, history, subscriptions, tasks and logs (the desktop app's data folder). It is handed to `PUID:PGID` at start.
- `/downloads` is the default download folder and must be writable by `PUID:PGID`. On a NAS, use `id -u` / `id -g` to find the IDs of the share's owner.
- To download into other folders, or to tidy existing files in the Repair Center: mount them (for example `/volume1/video:/media`) and set `IWARATOOL_WEB_ROOTS=/media`. The folder picker will then list them.

The server has no "Open folder", external player or window features. To get a finished file onto the computer or phone you are using, open the menu of a task, a library entry or a video and choose "Save to this device". The browser then downloads it.

### Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `IWARATOOL_WEB_PASSWORD` | — | access password, **required** (optional only when listening on 127.0.0.1) |
| `IWARATOOL_WEB_PASSWORD_FILE` | — | read the password from a file (Docker secrets) |
| `IWARATOOL_WEB_NO_AUTH` | `0` | `1` = no password; use only behind your own sign-in proxy (Authelia…) |
| `IWARATOOL_WEB_HOST` / `IWARATOOL_WEB_PORT` | `0.0.0.0` / `8550` (in the image) | address and port |
| `IWARATOOL_WEB_ROOTS` | — | extra folders for the folder picker, `:` separated |
| `PUID` / `PGID` / `UMASK` | `1000` / `1000` / `022` | user, group and new-file mode |
| `TZ` | — | time zone for logs and dates in file names |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | reverse proxies whose `X-Forwarded-*` headers are trusted |
| `IWARATOOL_WEB_RELAY_KEY` | — | turns on `/relay` for the WebAssembly page (see below) |
| `IWARATOOL_WEB_RELAY_ORIGINS` | — | sites allowed to use the relay, `,` separated; any when unset |
| `FLET_SESSION_TIMEOUT` | `600` | seconds a disconnected session is kept |
| `IWARATOOL_WEB_LOG_LEVEL` | `warning` | server log level |

Sign-in is kept in a cookie for 30 days. Changing the password signs every browser out. Settings → Storage has "Sign this browser out". Wrong passwords slow down; after 10 failures sign-in is locked for 15 minutes.

### Reverse proxy (HTTPS)

The interface talks over a WebSocket, so the proxy must pass the `Upgrade` header. When the proxy runs on the same host, set `FORWARDED_ALLOW_IPS="*"` (or the proxy's address). IwaraTool then sees HTTPS and marks the cookie `Secure`.

Caddy:

```
iwara.example.com {
    reverse_proxy 127.0.0.1:8550
}
```

nginx:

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
    proxy_buffering off;          # videos stream on demand
}
```

### Updating

```sh
docker compose pull && docker compose up -d
```

When a new version is out, the update notice in the interface shows this command. Your data in `/data` stays.

### Without Docker: from source

```sh
git clone https://github.com/Moeary/IwaraTool.git && cd IwaraTool
IWARATOOL_WEB_PASSWORD='your password' pixi run web -- --host 0.0.0.0
```

`pixi run web-demo` tries it locally with demo data. Install ffmpeg and aria2 (optional) on the server yourself.

As a systemd service (adjust the paths):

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

## The WebAssembly page

`IwaraTool-Web-v<version>.zip` in the release is a static site. Unzip it onto any static host: GitHub Pages, Cloudflare Pages, an nginx folder and so on. IwaraTool's Python runs in the visitor's browser, so no server process is needed. The first visit downloads about 20–30 MB (Pyodide comes from the jsDelivr CDN), which the browser then caches.

The page browses, searches, subscribes, signs in and plays. Downloads, the library, rules, the Repair Center and the tools need the desktop app or the server. Settings, subscriptions and search history are kept in the browser's IndexedDB, so clearing the site's data removes them.

For a sub-path (such as `https://<user>.github.io/IwaraTool/`), build from source with that path:

```sh
pixi run build --platform web --base-url /IwaraTool/
```

The page uses addresses like `#/settings`, so the host needs no rewrite rules.

### The relay (required)

Iwara's API and image host accept cross-site requests only from `https://www.iwara.tv`, so the page reaches them through a relay. On the first visit the page asks for the relay's address and key and checks that the relay works. You can change it later under Settings → Storage → Change the relay. Videos play straight from Iwara's CDN, not through the relay.

**Option 1: your IwaraTool server.** Set `IWARATOOL_WEB_RELAY_KEY` on the server to a long random string. You should also set `IWARATOOL_WEB_RELAY_ORIGINS` to the site that serves the page. In the page, enter `https://<server>/relay` and the key. The relay forwards only to Iwara's domains and does not need the access password.

**Option 2: a Cloudflare Worker (free).**

1. In the Cloudflare dashboard, open Workers & Pages → Create → Worker. Paste [`scripts/relay/cloudflare-worker.js`](../../scripts/relay/cloudflare-worker.js) and deploy.
2. Under the Worker's Settings → Variables and Secrets, add a secret named `RELAY_KEY`. Optionally add a variable `ALLOWED_ORIGINS` with the page's site (`,` separated).
3. In the page, enter `https://<name>.<account>.workers.dev` and the key.

Iwara itself sits behind Cloudflare and may block requests from Workers; the check then shows HTTP 403. If that happens, use the server's relay instead.

A relay sees the requests that pass through it, including your sign-in token. Use only a relay you deployed yourself, and keep its key private.
