# リファレンス：プラットフォーム、URL、内部動作、ビルド

[English](./reference_en.md) | [简体中文](./reference.md) | [README に戻る](../readme/readme_ja.md)

多くのユーザーには不要な詳細をまとめています。README には使い始めに必要な内容だけを残しています。

## プラットフォームの注意

- **Windows**：[Releases](https://github.com/Moeary/IwaraTool/releases) から `IwaraTool-Windows-amd64-<バージョン>.zip` を取得し、展開して `IwaraTool.exe` を実行します。データはプログラム横の `data/` に保存されるため、旧バージョンのフォルダーに展開すればそのデータを引き継げます。トレイアイコンとログイン時の自動起動に対応しています。
- **macOS** は Apple シリコン版の ZIP を提供し、Apple シリコンのランナーでビルドと起動確認を行います（Intel 版は v1.4.0 が最後です）。ZIP を展開し、`IwaraTool.app` を「アプリケーション」にドラッグしてください。初回起動とプロキシ設定は [インストールと基本の使い方](./install_ja.md) を参照してください。
  - データは `~/Library/Application Support/IwaraTool/`、既定の保存先は `~/Downloads/IwaraTool/` です。
  - 更新時は `.app` を置き換えてください。データは保持されます。
- **Android**：`IwaraTool-Android-<バージョン>.apk`。すべてのリリースを同じ長期署名鍵で署名しているため、新しい APK を上書きインストールしてそのまま更新でき、データも残ります。
- **Linux** 向けの x86-64 ZIP は Ubuntu 24.04 でビルドします。依存パッケージは [インストールと基本の使い方](./install_ja.md#linuxインストールと更新) を参照してください。

## 対応 URL

```text
https://www.iwara.tv/profile/username
https://www.iwara.tv/profile/username/videos
https://www.iwara.tv/playlist/xxxxxxxx
https://www.iwara.tv/video/xxxxxxxx
https://www.iwara.tv/videos?sort=date
https://www.iwara.tv/videos?tags=2d&sort=likes
https://api.iwara.tv/videos?tags=2d&sort=date
```

Hanime1 を有効にすると、検索とダウンロードで動画リンク `https://hanime1.me/watch?v=<数字の ID>` を使えます。検索画面の「カテゴリーとタグ」で条件を組み合わせます。広い画面ではカテゴリーと並び順を直接選べます。サイトの `/search` リンクで検索条件を復元できます。

ASMR.one を有効にすると、ダウンロード画面で作品リンク `https://asmr.one/work/RJ<番号>` を使えます。作品のおすすめファイルがまず待機リストに並びます。検索画面で RJ 番号を検索すると、その作品が直接見つかります。

`sort`：`date`、`trending`、`popularity`、`views`、`likes`。

`tags` の詳細は [タグ索引](../iwara_tags.md) を参照してください。

## 命名テンプレート

命名テンプレートは、各動画をダウンロードフォルダー内のどこに保存するかを決めます。ルール編集画面ではプリセットを選ぶか、フィールドを順に選んでその間の文字（`_`、`-`、スペース、または `/` で次のフォルダー階層）を入力して組み立てられます。完全なテンプレートも直接編集でき、リアルタイムでプレビューされます。

| プレースホルダー | 意味 |
| --- | --- |
| `{author}` | 作者アカウントID（例：`user154126`） |
| `{username}` | 作者ニックネーム |
| `{title}` / `{id}` / `{slug}` | 動画タイトル / ID / URLスラッグ |
| `{YYYY-MM-DD}` `{date}` / `{YYYY}` / `{MM}` / `{DD}` | 公開日とその年・月・日 |
| `{quality}` | 保存した画質 |
| `{views}` `{likes}` `{comments}` | 再生数・いいね数・コメント数 |
| `{duration}` | 長さ（秒） |
| `{rating}` | レーティング |

末尾には自動で `.mp4` が付きます。Windows の予約名、長すぎるパス、使えない文字は自動で修正されます。

## 内部動作

- **ダウンロードエンジン**：`X-Version` 署名計算、画質フォールバック（`Source -> 540 -> 360`）、ステートマシン制御による URL 失効の軽減。任意で aria2 RPC。
- **信頼性**：ダウンロードのサイズ・レジューム検証、API リクエストのバックオフ再試行と間隔制御、SQLite WAL、ローテーションログ（`data/logs/`）。
- **永続化**：タスクキューは安全終了後に自動復元され、履歴と購読は SQLite に保存されます。[ローカルデータとキャッシュ](./data_ja.md) を参照してください。
- **検索**：Iwara ライブ API と Oreno3D ブリッジ。タグ候補は同梱の英中日辞書から提供されます。
- **API メモ**：[API_ja.md](../API_ja.md)。

## ソースから実行 / ビルド

依存関係は [pixi](https://pixi.prefix.dev/latest/) で管理されています。

```shell
pixi install
pixi run start        # プログラムを実行
pixi run demo         # オフラインデモ：架空のデータで、実データには触れません
pixi run demo-guest   # ゲストで端末の保存とフォローを試す
pixi run demo-dual    # 2 サイトの模擬アカウントと一時ライブラリ
pixi run test         # テストを実行
pixi run test-dart    # ビルド時に加える Dart コントロールのテスト（Flutter が必要）
pixi run build        # このシステムのデスクトップ版を dist/ にパッケージ（macOS は --install でテスト版をインストール）
pixi run apk          # Android APK をビルド（Android SDK が必要）
pixi run screenshots  # デモデータで各ウィンドウサイズのスクリーンショット
pixi run pages        # デモの全ページを順に開き（スマホ・タブレット・デスクトップ）、描画できないものを列挙
pixi run i18n         # UI テキストを集計して翻訳を確認
pixi run crawl        # タグデータを取得（docs/iwara_tags.md を更新）
pixi task list        # すべてのタスクを表示
```

コード規約：1 つの `.py` ファイルは 500 行以内とし、長くなったら役割ごとに分けて、読みやすさと保守しやすさを保ちます。`scripts/tests/core/test_file_length.py` が確認します。以前から超えているファイルはそこに一覧があり、短くすることだけができます。

`pixi run demo-guest` はゲストとして Hanime1 を開きます。デモを終了すると保存とフォローの内容は消えます。

`pixi run demo-asmr` は ASMR.one のオフラインデモを開きます。作品、サークル、トラックはすべて架空で、トラックは FFmpeg で生成した音です。字幕、テキスト、画像も付いているので、再生、歌詞、ダウンロード、ライブラリを試せます。

macOS の `pixi run start` はプロジェクトのアイコン付き開発用クライアントを `build/dev-client/` に作成します。初回は少し時間がかかります。`pixi run demo-dual` は両サイトの模擬アカウントと一時データを使います。サイト切り替え、保存、購読、いいねの一覧を試せます。FFmpeg と libx264 が使える場合は、端末で生成した 12 秒のテスト動画の再生とダウンロードもできます。実際のログイン情報は不要です。

macOS または Linux で最初のコマンドを実行すると、ゲストとして Hanime1 の端末のリストを開けます。残りのコマンドは模擬アカウントで順に Hanime1 のホーム、検索、購読と Iwara のいいねした動画を開きます。`demo-dual` でサイトを指定しない場合、購読関連の画面は Iwara で開きます。

```sh
pixi run demo-guest --route /subscriptions
pixi run demo-dual --route /home
pixi run demo-dual --route /search
IWARATOOL_DEMO_SITE=hanime1 pixi run demo-dual --route /subscriptions
pixi run demo-dual --route /subscriptions/likes
pixi run demo-asmr --route /detail/video/asmr-900104
```

`pixi run build` は `flet build` でこのシステム向けのデスクトップ版をパッケージします（`--platform apk` は Android。Android SDK が必要で、通常は CI でビルドします。`--platform web` は WebAssembly の静的ページを作り、`scripts/tools/web_smoke.py` でヘッドレス Chrome で起動を確認できます。[Web 版](./web_ja.md) を参照）。サーバー版は `pixi run web` で起動します。Android のリリースは 1 つの長期署名鍵で署名します。`FLET_ANDROID_SIGNING_KEY_STORE`（.jks のパス）、`FLET_ANDROID_SIGNING_KEY_STORE_PASSWORD`、`FLET_ANDROID_SIGNING_KEY_ALIAS` を設定してビルドすると、スクリプトが APK の証明書を `scripts/tools/build.py` の `RELEASE_CERT_SHA256` と照合します。CI はリポジトリの secrets `ANDROID_KEYSTORE_BASE64`・`ANDROID_KEYSTORE_PASSWORD`・`ANDROID_KEY_ALIAS` を使い、タグでのリリース時に鍵がなければ失敗します。
