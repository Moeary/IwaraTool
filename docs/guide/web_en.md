# NAS and Web: the Docker Server, Apps Connected to a NAS, the WebAssembly Demo

[中文](./web.md) | [日本語](./web_ja.md) | [Back to README](../../README.md)

IwaraTool's Docker image on a NAS or server is both:

- **a web interface**: open `http://<NAS>:8550` in any browser and use the whole app behind a password;
- **a download back end**: the desktop and Android apps (and the WebAssembly page) connect to it under Settings → Downloads → IwaraTool on a NAS and hand it the downloads and the library. The NAS keeps downloading while your device sleeps or is off, and the library plays the NAS's files.

| | Downloads and library | Subscriptions, search, settings | Needs |
| --- | --- | --- | --- |
| Desktop / Android app (no NAS) | this device | this device | — |
| Desktop / Android app (NAS connected) | the NAS | this device | an address of the NAS (a LAN IP is fine) |
| The NAS's web interface | the NAS | the NAS | a browser |
| WebAssembly demo page | none until connected, then the NAS | the browser | for connecting: an HTTPS domain for the NAS |

## The server (Docker)

The image is on GHCR as `ghcr.io/moeary/iwaratool`, for `linux/amd64` and `linux/arm64`. Tags: exact versions such as `1.5.0`, minor versions such as `1.5`, and `latest`, which follows the stable release (pre-releases get only their exact version). ffmpeg and aria2 are included.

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
| `IWARATOOL_WEB_NAME` | `IwaraTool-<container ID>` | the server name connected apps show; the host name outside a container |
| `PUID` / `PGID` / `UMASK` | `1000` / `1000` / `022` | user, group and new-file mode |
| `TZ` | — | time zone of the dates and times in the interface, the log and file names |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | reverse proxies whose `X-Forwarded-*` headers are trusted |
| `IWARATOOL_WEB_ALLOWED_ORIGINS` | `https://moeary.github.io` | other sites whose pages (the WebAssembly page) may connect to this server, `,` separated; `*` for any, empty for none |
| `FLET_SESSION_TIMEOUT` | `600` | seconds a disconnected session is kept |
| `IWARATOOL_WEB_LOG_LEVEL` | `warning` | server log level |

Sign-in is kept in a cookie for 30 days. Changing the password signs every browser out. Settings → Storage has "Sign this browser out". Wrong passwords slow down; after 10 failures sign-in is locked for 15 minutes.

### Reverse proxy (HTTPS)

The interface talks over a WebSocket, so the proxy must pass the `Upgrade` header. When the proxy runs on the same host, set `FORWARDED_ALLOW_IPS="*"` (or the proxy's address). IwaraTool then sees HTTPS, marks the cookie `Secure`, and lets you sign in to sites such as Hanime1 and enter the translation key in the page.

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

## Connecting the desktop or Android app to the NAS

1. Deploy the server as above, with an access password.
2. In the desktop or Android app, open Settings → Downloads → IwaraTool on a NAS. Enter the address (such as `http://192.168.1.10:8550`, or your reverse proxy's `https://` domain) and the password, then click Connect.

Once connected:

- The Downloads page shows the NAS's tasks and waiting list. Downloads added from Home, Search, video pages and subscriptions all go to the NAS. They are saved with the **NAS's** rules, quality and file names, which you change in the NAS's web interface. This device's Rules page and its download settings are hidden meanwhile.
- The library shows the NAS's records. Playing, watched marks, renaming, removing and re-downloading in a better quality all happen on the NAS. "Save to this device" downloads the file from the NAS through the system browser.
- Subscriptions, search history, Home rows and other settings stay on each device. The downloaded, moved and queued marks in search results, subscriptions and video pages, and the downloaded copy a video page plays, follow the **NAS's** records and tasks; this device's earlier downloads are not mixed in (they show again after disconnecting). Nothing of the NAS is read while not connected.
- The device pairs once and keeps a token of its own (`nas_backend.json` in the data folder).

The same card can Disconnect. Downloads and the library then go back to this device; the NAS keeps its files and tasks and drops this device from its paired list.

### Paired devices

In the NAS's web interface, Settings → Downloads → Paired devices lists every device that connected, with when it paired, when it was last seen and its address. You can remove one device there (a lost phone, say) without touching the others; a removed device is told to connect again. Changing the NAS's access password signs every device out. The list is kept in `paired_devices.json` in the NAS's data folder.

### Bringing this device's library to the NAS

After connecting, the videos this device downloaded before stay in its own library (shown again after disconnecting); nothing is uploaded on its own. To let the NAS know them too:

1. Copy the video files into the NAS's download folder (any subfolder, same file names; a cover with the same name beside its video).
2. In Settings → Downloads → IwaraTool on a NAS, click Import this device's library.

The NAS finds each video in its download folder by the video ID in the file name, or else by the same file name, and adds this device's title, author, tags, download and watch dates; it will not download those videos again. Records whose files are not on the NAS are left out. A video the NAS already has keeps the NAS's record and only takes the "watched" mark. Import again after copying more files.

Starting with v1.5.0, the import dialog lists the local record count for each site before import. A mixed library starts with only Iwara selected. Records from unchecked sites stay on the device. Enable Hanime1 on both the client and NAS and keep `hanime1-<ID>` in the filename. For a renamed file, keep identical filenames on both devices and a matching `.nfo` with the Hanime1 ID beside the NAS copy. A folder-wide `movie.nfo` cannot identify an individual file. The importer skips conflicting IDs and files assigned to other records. Older NAS versions and servers with Hanime1 disabled can still import Iwara records.

The client checks which sites the NAS supports before import. If the Hanime1 box is unavailable, update both the app and NAS to v1.5.0 or later and enable the site on both devices.

Connecting a native client to a NAS sends information about the videos you select for download. Your Hanime1 sign-in stays on the client. When signing in directly in the web interface, use HTTPS or localhost. The IwaraTool server receives your session and keeps it in memory for the current tab. Only sign in on a server you trust. Sign out when you finish on a shared device.

Local Hanime1 saves and follows stay on the device and are excluded from library imports to a NAS. In the server web interface, both lists live only in server memory for the current tab.

## The WebAssembly demo page

`IwaraTool-Web-v<version>.zip` in the release is a static site. Unzip it onto any static host: GitHub Pages, Cloudflare Pages, an nginx folder and so on. IwaraTool's Python runs in the visitor's browser. The first visit downloads about 20–30 MB (Pyodide comes from the jsDelivr CDN), which the browser then caches.

**It starts as a demo**: posts, authors and covers are made up and offline. You can look around freely, and nothing of the demo is kept. The demo videos do not play.

**With your own NAS connected** (Settings → Downloads; the page reloads after connecting), you can sign in to Iwara, watch videos, and hand downloads to the NAS. The browser's security rules set some conditions:

- Iwara's API accepts cross-site requests only from its own site, so the page reaches Iwara through the NAS's `/relay`. The relay forwards only to Iwara's domains and needs the pairing token.
- An HTTPS page cannot reach `http://` addresses or LAN IPs, so the NAS needs an **HTTPS domain**: a reverse proxy with a certificate, Cloudflare Tunnel, Tailscale Funnel and so on.
- The NAS must let the page's site in. `IWARATOOL_WEB_ALLOWED_ORIGINS` already includes the official demo page, `https://moeary.github.io`. If you host the page yourself, add its address.

The connection and settings are kept in the browser's IndexedDB, so clearing the site's data removes them.

For a sub-path (such as `https://<user>.github.io/IwaraTool/`), build from source with that path:

```sh
pixi run build --platform web --base-url /IwaraTool/
```

The page uses addresses like `#/settings`, so the host needs no rewrite rules.
