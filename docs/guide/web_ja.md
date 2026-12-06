# Web 版：サーバー（Docker / NAS）と WebAssembly ページ

[中文](./web.md) | [English](./web_en.md) | [README に戻る](../readme/readme_ja.md)

IwaraTool をブラウザーで使う方法は 2 つあります。

| | サーバー版 | WebAssembly ページ |
| --- | --- | --- |
| 動作場所 | NAS / サーバー（Docker またはソース） | 閲覧者自身のブラウザー（Pyodide） |
| ダウンロード・ライブラリ・ルール・修復・ツール | ✅ ファイルはサーバーに保存され、「この端末に保存」もできます | ❌ |
| 閲覧・検索・購読・再生・ログイン | ✅ | ✅ |
| 設定と購読の保存先 | サーバーのデータフォルダー | ブラウザー（IndexedDB） |
| 必要なもの | 常時稼働するマシン | 静的サイトのホスティング + 中継 |

## サーバー版（Docker）

イメージは GHCR の `ghcr.io/moeary/iwaratool` です（`linux/amd64` と `linux/arm64`）。タグは `1.4.0` のような個別バージョン、`1.4` のようなマイナーバージョン、正式版に追従する `latest` です（プレリリースは個別バージョンのみ）。ffmpeg と aria2 を同梱しています。

1. リポジトリの [`docker-compose.yml`](../../docker-compose.yml) を空のフォルダーに保存します。
2. `IWARATOOL_WEB_PASSWORD` を自分のパスワードに変えます。必要に応じて `PUID` / `PGID`、ポート、ボリュームも変更します。
3. 次を実行します。

```sh
docker compose up -d
```

ブラウザーで `http://<サーバー>:8550` を開き、パスワードでログインします。タブごとに独立したセッションになり、すべてのタブがダウンロードキュー・ライブラリ・アカウントを共有します。

compose を使わない場合：

```sh
docker run -d --name iwaratool --restart unless-stopped -p 8550:8550 \
  -e IWARATOOL_WEB_PASSWORD='パスワード' -e PUID=1000 -e PGID=1000 -e TZ=Asia/Tokyo \
  -v "$PWD/data:/data" -v "$PWD/downloads:/downloads" \
  ghcr.io/moeary/iwaratool:latest
```

### フォルダーと権限

- `/data` には設定・履歴・購読・タスク・ログが入ります（デスクトップ版のデータフォルダーに相当）。起動時に `PUID:PGID` の所有になります。
- `/downloads` は既定の保存先です。`PUID:PGID` が書き込める必要があります。NAS では `id -u` / `id -g` で共有フォルダー所有者の ID を調べてください。
- 別のフォルダーに保存したい場合や、修復センターで既存ファイルを整理したい場合は、そのフォルダーをマウントします（例：`/volume1/video:/media`）。さらに `IWARATOOL_WEB_ROOTS=/media` を設定すると、フォルダー選択に表示されます。

サーバー版には「フォルダーを開く」、外部プレーヤー、ウィンドウ関連の機能はありません。完了したファイルを使用中の PC やスマートフォンに保存するには、タスク・ライブラリ・動画のメニューから「この端末に保存」を選びます。ブラウザーがダウンロードします。

### 環境変数

| 変数 | 既定値 | 内容 |
| --- | --- | --- |
| `IWARATOOL_WEB_PASSWORD` | — | アクセスパスワード。**必須**（127.0.0.1 のみで待ち受ける場合は省略可） |
| `IWARATOOL_WEB_PASSWORD_FILE` | — | パスワードをファイルから読む（Docker secrets） |
| `IWARATOOL_WEB_NO_AUTH` | `0` | `1` でパスワードなし。独自の認証プロキシ（Authelia など）の背後でのみ使用 |
| `IWARATOOL_WEB_HOST` / `IWARATOOL_WEB_PORT` | `0.0.0.0` / `8550`（イメージ内） | 待ち受けアドレスとポート |
| `IWARATOOL_WEB_ROOTS` | — | フォルダー選択に追加するフォルダー（`:` 区切り） |
| `PUID` / `PGID` / `UMASK` | `1000` / `1000` / `022` | 実行ユーザー・グループと新規ファイルの権限 |
| `TZ` | — | タイムゾーン（ログやファイル名の日付） |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | `X-Forwarded-*` を信頼するリバースプロキシ |
| `IWARATOOL_WEB_RELAY_KEY` | — | WebAssembly ページ用の `/relay` を有効にする（後述） |
| `IWARATOOL_WEB_RELAY_ORIGINS` | — | 中継を使えるサイト（`,` 区切り）。未設定なら制限なし |
| `FLET_SESSION_TIMEOUT` | `600` | 切断後にセッションを保持する秒数 |
| `IWARATOOL_WEB_LOG_LEVEL` | `warning` | サーバーのログレベル |

ログイン状態は Cookie で 30 日間保持されます。パスワードを変えると、すべてのブラウザーでログインし直しになります。設定 → ストレージに「このブラウザーをサインアウト」があります。パスワードを続けて間違えると応答が遅くなり、10 回失敗すると 15 分間ロックされます。

### リバースプロキシ（HTTPS）

画面は WebSocket で通信するため、プロキシは `Upgrade` ヘッダーを転送する必要があります。プロキシが同じホストにある場合は `FORWARDED_ALLOW_IPS="*"`（またはプロキシのアドレス）を設定してください。IwaraTool が HTTPS を認識し、Cookie に `Secure` を付けます。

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
    proxy_buffering off;          # 動画を必要な分だけ配信
}
```

### 更新

```sh
docker compose pull && docker compose up -d
```

新しいバージョンが出ると、画面の更新通知にもこのコマンドが表示されます。`/data` のデータはそのまま残ります。

### Docker を使わない場合：ソースから実行

```sh
git clone https://github.com/Moeary/IwaraTool.git && cd IwaraTool
IWARATOOL_WEB_PASSWORD='パスワード' pixi run web -- --host 0.0.0.0
```

`pixi run web-demo` を使うと、デモデータでローカルに試せます。ffmpeg と aria2（任意）はサーバーに各自インストールしてください。

systemd で常駐させる例（パスは環境に合わせて変更）：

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

## WebAssembly ページ

リリースの `IwaraTool-Web-v<バージョン>.zip` は静的サイトです。展開して、GitHub Pages、Cloudflare Pages、nginx のフォルダーなど任意の静的ホスティングに置くだけで動きます。IwaraTool の Python は閲覧者のブラウザー内で動くため、サーバープロセスは不要です。初回は約 20–30 MB を読み込みます（Pyodide は jsDelivr CDN から取得）。以降はブラウザーがキャッシュします。

このページでは閲覧・検索・購読・ログイン・再生ができます。ダウンロード・ライブラリ・ルール・修復センター・ツールには、デスクトップ版かサーバー版が必要です。設定・購読・検索履歴はブラウザーの IndexedDB に保存されるため、サイトデータを消去すると一緒に削除されます。

サブパス（例：`https://<ユーザー>.github.io/IwaraTool/`）に置く場合は、パスを指定してソースからビルドします。

```sh
pixi run build --platform web --base-url /IwaraTool/
```

アドレスは `#/settings` の形式なので、ホスティング側でリライト設定は要りません。

### 中継（必須）

Iwara の API と画像サーバーは `https://www.iwara.tv` からのクロスサイト要求しか受け付けません。そのため、ページは中継を通してアクセスします。初回アクセス時にページが中継のアドレスとキーを尋ね、使えるかを確認します。後から設定 → ストレージ →「中継を変更」で変更できます。動画は中継を通らず、Iwara の CDN から直接再生されます。

**方法 1：IwaraTool サーバーを使う。** サーバーで `IWARATOOL_WEB_RELAY_KEY` に十分長いランダムな文字列を設定します。あわせて `IWARATOOL_WEB_RELAY_ORIGINS` でページを置くサイトに限定することをお勧めします。ページには `https://<サーバー>/relay` とキーを入力します。中継は Iwara のドメインにだけ転送し、アクセスパスワードは不要です。

**方法 2：Cloudflare Worker（無料）。**

1. Cloudflare のダッシュボードで Workers & Pages → 作成 → Worker を開きます。[`scripts/relay/cloudflare-worker.js`](../../scripts/relay/cloudflare-worker.js) を貼り付けてデプロイします。
2. Worker の「設定 → 変数とシークレット」でシークレット `RELAY_KEY` を追加します。任意で、変数 `ALLOWED_ORIGINS` にページのサイトを追加できます（`,` 区切り）。
3. ページに `https://<名前>.<アカウント>.workers.dev` とキーを入力します。

Iwara 自体も Cloudflare の背後にあるため、Worker からの要求が拒否されることがあります。その場合、確認時に HTTP 403 と表示されます。そのときはサーバーの中継を使ってください。

中継は、自身を通る要求（ログイン後のトークンを含む）を見ることができます。自分でデプロイした中継だけを使い、キーは大切に保管してください。
