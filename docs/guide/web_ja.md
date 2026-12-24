# NAS と Web 版：Docker サーバー・NAS に接続するアプリ・WebAssembly デモ

[中文](./web.md) | [English](./web_en.md) | [README に戻る](../readme/readme_ja.md)

NAS やサーバーで動かす IwaraTool の Docker イメージは、次の 2 つを兼ねます。

- **Web 画面**：任意のブラウザーで `http://<NAS>:8550` を開き、パスワード付きで全機能を使えます。
- **ダウンロードのバックエンド**：デスクトップ版・Android 版（と WebAssembly ページ）は「設定 → ダウンロード → NAS の IwaraTool」から接続し、ダウンロードとライブラリを NAS に任せられます。端末がスリープ中や電源オフでも NAS が保存を続け、ライブラリは NAS のファイルを再生します。

| | ダウンロードとライブラリ | 購読・検索・設定 | 必要なもの |
| --- | --- | --- | --- |
| デスクトップ版 / Android 版（NAS なし） | この端末 | この端末 | — |
| デスクトップ版 / Android 版（NAS に接続） | NAS | この端末 | NAS のアドレス（LAN の IP で可） |
| NAS の Web 画面 | NAS | NAS | ブラウザー |
| WebAssembly デモページ | 接続するまでなし、接続後は NAS | ブラウザー | 接続には NAS の HTTPS ドメイン |

## サーバー版（Docker）

イメージは GHCR の `ghcr.io/moeary/iwaratool` です（`linux/amd64` と `linux/arm64`）。タグは `1.5.0` のような個別バージョン、`1.5` のようなマイナーバージョン、正式版に追従する `latest` です（プレリリースは個別バージョンのみ）。ffmpeg と aria2 を同梱しています。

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
| `IWARATOOL_WEB_NAME` | `IwaraTool-<コンテナ ID>` | 接続したアプリに表示されるサーバー名。コンテナ外ではホスト名 |
| `PUID` / `PGID` / `UMASK` | `1000` / `1000` / `022` | 実行ユーザー・グループと新規ファイルの権限 |
| `TZ` | — | タイムゾーン（画面・ログ・ファイル名の日付と時刻） |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | `X-Forwarded-*` を信頼するリバースプロキシ |
| `IWARATOOL_WEB_ALLOWED_ORIGINS` | `https://moeary.github.io` | このサーバーに接続できる他サイトのページ（WebAssembly ページ）。`,` 区切り、`*` で制限なし、空ならすべて拒否 |
| `FLET_SESSION_TIMEOUT` | `600` | 切断後にセッションを保持する秒数 |
| `IWARATOOL_WEB_LOG_LEVEL` | `warning` | サーバーのログレベル |

ログイン状態は Cookie で 30 日間保持されます。パスワードを変えると、すべてのブラウザーでログインし直しになります。設定 → ストレージに「このブラウザーをサインアウト」があります。パスワードを続けて間違えると応答が遅くなり、10 回失敗すると 15 分間ロックされます。

### リバースプロキシ（HTTPS）

画面は WebSocket で通信するため、プロキシは `Upgrade` ヘッダーを転送する必要があります。プロキシが同じホストにある場合は `FORWARDED_ALLOW_IPS="*"`（またはプロキシのアドレス）を設定してください。IwaraTool が HTTPS を認識して Cookie に `Secure` を付け、ページ上で Hanime1 などへのログインや翻訳用キーの入力ができるようになります。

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

## デスクトップ版 / Android 版を NAS に接続する

1. 上記の手順で NAS にサーバーを置き、アクセスパスワードを設定します。
2. デスクトップ版か Android 版で「設定 → ダウンロード → NAS の IwaraTool」を開きます。アドレス（例：`http://192.168.1.10:8550`、またはリバースプロキシの `https://` ドメイン）とパスワードを入力し、「接続」を押します。

接続すると次のようになります。

- ダウンロード画面には NAS のタスクと確認待ちリストが表示されます。ホーム・検索・動画ページ・購読から追加したダウンロードはすべて NAS が行います。保存には **NAS の** ルール・画質・ファイル名が使われ、NAS の Web 画面で変更できます。その間、この端末の「ルール」画面とダウンロード設定は非表示になります。
- ライブラリには NAS の記録が表示されます。再生・視聴済みの記録・名前の変更・削除・高画質での再取得は NAS 上で行われます。「この端末に保存」は、システムのブラウザーで NAS からファイルをダウンロードします。
- 購読・検索履歴・ホームの欄・その他の設定は、それぞれの端末に残ります。ただし検索結果・購読・動画ページの「保存済み / 移動済み / ダウンロード中」の表示と、動画ページで再生する保存済みのコピーは **NAS の** 記録とタスクに従い、この端末の以前の記録は混ざりません（切断すると再び表示されます）。接続していない間、NAS の記録は一切読みません。
- 端末は一度ペアリングして、端末ごとのトークンを保存します（データフォルダーの `nas_backend.json`）。

同じカードの「切断」を押すと、ダウンロードとライブラリはこの端末に戻ります。NAS のファイルとタスクはそのまま残り、NAS はこの端末をペアリング一覧から外します。

### ペアリング済みの端末

NAS の Web 画面の「設定 → ダウンロード → ペアリング済みの端末」に、接続したことのある端末と、ペアリング日時・最終利用日時・アドレスが並びます。ここで端末を 1 台だけ削除できます（なくしたスマートフォンなど）。ほかの端末には影響せず、削除された端末には接続し直すよう表示されます。NAS のアクセスパスワードを変えると、すべての端末がサインアウトします。一覧は NAS のデータフォルダーの `paired_devices.json` に保存されます。

### この端末のライブラリを NAS に持っていく

接続後も、この端末で以前に保存した動画は端末のライブラリに残り（切断すると再び表示）、自動ではアップロードされません。NAS にも認識させるには:

1. 動画ファイルを NAS の保存先にコピーします（サブフォルダーは自由、ファイル名はそのまま。カバー画像は同じ名前で動画の隣に置きます）。
2. 「設定 → ダウンロード → NAS の IwaraTool」で「端末のライブラリを取り込む」を押します。

NAS はファイル名の動画 ID（見つからなければ同じファイル名）で保存先から各動画を探し、この端末のタイトル・作者・タグ・保存日・視聴日を加えます。以後その動画を再ダウンロードしません。NAS にファイルがない記録は飛ばします。NAS にすでにある動画は NAS の記録を残し、視聴済みだけを加えます。ファイルを追加でコピーしたら、もう一度取り込めます。

v1.5.0 以降の取り込み画面ではサイトごとの件数を確認できます。複数サイトがある場合は初期状態で Iwara だけが選択され、選択していない記録は NAS に送信されません。端末と NAS の両方で Hanime1 を有効にし、ファイル名に `hanime1-<ID>` を残してください。名前を変更した場合は両方でファイル名をそろえ、NAS 側で同名の `.nfo` に対応する Hanime1 の ID を入れてください。フォルダー共通の `movie.nfo` は個々の動画の判定に使いません。ID が一致しない場合や別の記録に登録済みの場合はスキップします。旧版や Hanime1 が無効な NAS でも Iwara の記録は取り込めます。

取り込み前に NAS の対応サイトを確認します。Hanime1 のチェック欄が使えない場合は、アプリと NAS をどちらも v1.5.0 以降に更新し、両方でサイトを有効にしてください。

アプリから NAS にダウンロードを依頼すると、選んだ作品の情報が送信されます。Hanime1 のログイン情報は端末に残ります。サーバーの Web 画面で直接ログインするには、HTTPS または localhost を使います。この場合は IwaraTool サーバーにセッションが送られ、現在のタブ専用のメモリー内に保持されます。信頼できるサーバーを使い、共用端末では使用後にログアウトしてください。

アプリの Hanime1 の保存とフォローは端末に残り、ライブラリを NAS に取り込んでも転送されません。サーバーの Web 画面では、どちらも現在のタブに対応するサーバーのメモリー内にだけ保持されます。

## WebAssembly デモページ

リリースの `IwaraTool-Web-v<バージョン>.zip` は静的サイトです。展開して、GitHub Pages、Cloudflare Pages、nginx のフォルダーなど任意の静的ホスティングに置くだけで動きます。IwaraTool の Python は閲覧者のブラウザー内で動きます。初回は約 20–30 MB を読み込みます（Pyodide は jsDelivr CDN から取得）。以降はブラウザーがキャッシュします。

**最初はデモとして起動します**。投稿・作者・カバーは架空のオフラインデータで、自由に画面を試せます。デモのデータは保存されず、デモの動画は再生できません。

**自分の NAS に接続すると**（「設定 → ダウンロード」。接続後にページが再読み込みされます）、Iwara にログインして動画を視聴し、ダウンロードを NAS に任せられます。ブラウザーのセキュリティ上、次の条件があります。

- Iwara の API は公式サイトからのクロスサイト要求しか受け付けないため、ページは NAS の `/relay` を通して Iwara にアクセスします。中継は Iwara のドメインにだけ転送し、ペアリングのトークンが必要です。
- HTTPS のページからは `http://` のアドレスや LAN の IP に接続できません。そのため NAS には **HTTPS のドメイン** が必要です（証明書付きのリバースプロキシ、Cloudflare Tunnel、Tailscale Funnel など）。
- NAS がページのサイトを許可している必要があります。`IWARATOOL_WEB_ALLOWED_ORIGINS` には公式デモページ `https://moeary.github.io` が最初から含まれています。自分でページを置く場合は、そのアドレスを追加してください。

接続情報と設定はブラウザーの IndexedDB に保存されるため、サイトデータを消去すると一緒に削除されます。

サブパス（例：`https://<ユーザー>.github.io/IwaraTool/`）に置く場合は、パスを指定してソースからビルドします。

```sh
pixi run build --platform web --base-url /IwaraTool/
```

アドレスは `#/settings` の形式なので、ホスティング側でリライト設定は要りません。
