# IwaraTool

![logo](../iwaratool_logo.png)

<p align="center">
  <a href="https://github.com/Moeary/IwaraTool/releases"><img alt="Release" src="https://img.shields.io/github/v/release/Moeary/IwaraTool?color=9b8cf2"></a>
  <a href="https://github.com/Moeary/IwaraTool/actions/workflows/test.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/Moeary/IwaraTool/test.yml?branch=dev&label=tests"></a>
  <img alt="License" src="https://img.shields.io/badge/License-MIT-f4a6c8">
  <br>
  <a href="https://www.python.org/"><img alt="Python" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white"></a>
  <a href="https://flet.dev/"><img alt="Flet" src="https://img.shields.io/badge/Flet-1.2.0-7B61FF"></a>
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

[English](../../readme.md) | [简体中文](./readme_zh.md)

IwaraTool は **Iwara** と **Hanime1**（任意で有効化、18+）に対応する動画プレイヤー兼一括ダウンローダーです。**ASMR.one** の音声作品の再生とダウンロード、**DLsite** で購入した音声作品のオンライン再生、自分の **Jellyfin** や **Emby** サーバーの再生にも対応しています（いずれも任意）。ログインせずに公開動画を再生したり、検索条件を保存したり、ダウンロードを NAS に任せたりできます。Windows、macOS、Linux、Android のほか、Docker でサーバーに設置してブラウザーからも使えます。

**[v1.6.7 の更新内容](../releases/v1.6.7.md)** · [字幕の翻訳](../guide/usage_ja.md#音声作品の字幕を翻訳任意) · [DLsite Play](../guide/usage_ja.md#dlsite-play-で購入した音声作品任意) · [複数のサイト](../guide/usage_ja.md#複数のサイト) · [AI エージェント](../guide/mcp_ja.md) · [Jellyfin と Emby](../guide/usage_ja.md#jellyfin-と-emby任意) · [再生履歴](../guide/usage_ja.md#再生履歴) · [ASMR.one](../guide/usage_ja.md#asmrone-音声作品任意) · [ゲストモード](../guide/usage_ja.md#ゲストモード) · [クイック検索](../guide/usage_ja.md#クイック検索) · [NAS の接続](../guide/web_ja.md)

## プレビュー

![demo](../iwaratool_demo.gif)

各ページ・ダークテーマ・スマートフォンのスクリーンショットは **[プレビュー](../preview.md)** にあります。

## できること

- **サイトの切り替え**　サイドバー上部、スマートフォンではページ上部のサイト名を押します。初期設定は iwara.tv で、iwara.ai とアカウントを共有します。Hanime1（18+、試験機能）、ASMR.one、DLsite Play、Jellyfin、Emby は「設定 → サイトの管理」でオンにします。サイトメニューには使うサイトだけが好きな順番で並び、切り替えたあとに同じ語で検索を続けられます。
- **音声作品を聴く**　ASMR.one では作品、サークル、声優、タグから探せます。再生中は音声バーがページをまたいで残り、字幕があれば歌詞が流れ、ほかのウィンドウの上にも表示できます。プレーヤーの背景は作品の画像で、好きな画像にも変えられます。A-B リピート、時間ブックマーク、再生速度、リピート、スリープタイマーも使えます。選んだファイルは作品ごとのフォルダーに保存され、ライブラリでは 1 作品 1 行でオフライン再生できます。DLsite で購入した音声作品も、ログインすると同じように聴けます（オンラインのみ）。自分の AI サービス（OpenAI または Responses API に対応したもの）を設定すれば、聴きながら字幕を翻訳できます（初期設定ではオフ）。
- **Jellyfin / Emby に接続**　「設定 → サイトの管理」で自分のメディアサーバーのアドレスを入力してログインすると、ライブラリごとの閲覧と絞り込み、一つのライブラリだけの検索ができ、再生位置はサーバーと同期します。字幕、音声トラック、イントロとエンディングのスキップ、カウントダウン後の次のエピソードにも対応します。ホームはカスタマイズでき、よく見るライブラリを先頭に置けます。項目は専用のフォルダーへダウンロードでき、シーズンをまとめて保存することもできます。
- **見たものをたどる**　すべてのサイトの再生を端末の一つの履歴に記録し、項目ごと、または日ごとのタイムライン（サイト別の時間付き）で見られ、よく再生したものの統計もあります。各項目には再生までに通ったページが残り、ワンクリックで見つけた検索やシリーズに戻れます。ホームの「続きを見る」で続きから再生でき、プライバシーモードではタイトルをシステムのメディア操作に出しません。
- **ゲストで保存**　ブックマークした動画は「購読 → 端末の保存」から開けます。Hanime1 では端末上で作者をフォローすることもできます。Iwara にログインすると「購読 → いいねした動画」を確認できます。
- **ホームのカスタマイズ**　購読の新着や人気動画を並べ替えられます。Iwara ではタグやキーワード、Hanime1 では新着、発売順や人気ランキングを選べます。検索では Iwara と Oreno3D の多言語タグ候補を利用したり、Hanime1 のカテゴリーとタグを組み合わせたりできます。
- **クイック検索**　星付きの虫眼鏡、`Ctrl+K`（Mac では `⌘K`）で検索条件に名前を付けて保存できます。次回はそのまま実行するか、キーワードだけを変えられます。保存した検索と履歴はサイトごとに分かれます。
- **続きから再生**　カバーに再生位置が表示されます。内蔵プレイヤーでは画質や再生速度の変更、スクリーンショット、ミニプレイヤーでの再生ができます。リスニングモードでは画面をロックしても音声が続き、スリープタイマーで止められます。Iwara ではログインすると利用可能な場合に元の画質を選べます。
- **一括ダウンロード**　動画を複数選択するか、「ダウンロード」に[対応リンク](../guide/reference_ja.md)を貼り付けます。Iwara では作者や再生リストを購読して新着だけを保存できます。中断したダウンロードの再開や、端末と NAS のライブラリのサイト別表示にも対応しています。
- **再生できるライブラリ**：保存した動画を表・リスト・カバーで表示し、絞り込み、NFO のタグ、前へ / 次へ、連続再生に対応。記録の削除は元に戻せます。低画質で保存した動画はより高い画質で再ダウンロードでき、より良い画質を取得できたときだけ元のファイルを置き換えます。「一時ファイル」ページでは視聴用に一時保存したファイルをまとめて管理できます。
- **欲しいものだけ保存**：ルールで、いいね数・再生数・日付・タグ・タイトルのキーワードで絞り込め、ページごとにルールを記憶できます。
- **好みの名前で保存**：命名プリセットを選ぶかテンプレートを直接編集し、メニューからフィールドを挿入。結果のファイル名をリアルタイムで表示します。
- **リモートの aria2 に任せる**：NAS の aria2 にダウンロードを任せられます。ライブラリでは「リモート」と表示されローカルのファイルとは区別され、カバーはこの PC にキャッシュ。マウント先や HTTP アドレスを指定すれば再生できます。
- **既存ファイルを整理**：修復センターで、保存済みの動画をステップ形式でプレビューしながら一括リネーム・整理できます。古いファイル名の日付で似たタイトルを区別し、状態で一覧を絞り込め、複数の動画に一致した場合は候補から選べます。
- **アップロードの準備**：アップロード圧縮で動画を Iwara の 300 / 600 MB 上限に収め（H.264 + AAC、MP4、720p 以上）、カバープレビューでアップロード後に選べる 16 枚の候補を事前に確認できます。ffmpeg が必要です。
- **どんなウィンドウにも**：広い画面はサイドバー、狭い画面とスマートフォンはドロワーと下部バー。中／英／日の言語、ライト／ダークテーマ、システム通知、Windows のトレイ / macOS の Dock への常駐、ログイン時の自動起動、バックアップ。
- **Android**：スマートフォンやタブレットで閲覧・検索・購読・ダウンロード・再生。ピクチャーインピクチャーと、通知から操作できるバックグラウンド再生に対応。新しい APK はそのまま上書きインストールで更新できます。
- **NAS 版**：Docker で NAS やサーバーに置き、パスワード付きで任意のブラウザーから利用できます。デスクトップ版・Android 版から接続すればダウンロードを NAS に任せ、ライブラリは NAS のファイルを再生します。NAS に HTTPS ドメインがあれば WebAssembly デモページからも接続できます。[NAS と Web 版](../guide/web_ja.md) を参照。
- **AI エージェント**：内蔵の MCP サーバー（初期設定はオフ、デスクトップ版と NAS 版）を有効にすると、Claude Code などから購読の更新、一括ダウンロード、進行確認、ファイルの修復ができます。[AI エージェント](../guide/mcp_ja.md) を参照。

## クイックスタート

1. [Releases](https://github.com/Moeary/IwaraTool/releases) から最新版を取得して起動します。（ファイルの選び方、macOS の初回起動時の警告、プロキシ設定は [インストールと基本の使い方](../guide/install_ja.md) を参照。）
2. Iwara をそのまま使うか、「設定 → サイトの管理」でほかのサイトをオンにしてサイトメニューから切り替えます。アカウントが必要な機能を使うときにログインします。
3. カバーを押すと再生できます。後で見たいときはブックマークを、オフラインで見たいときは「ダウンロード」を押します。
4. 一括保存するには動画を複数選択するか、「ダウンロード」にリンクを貼り付けます。タスクとルールを確認して開始し、完了後は「ライブラリ」から開きます。

詳細：[インストール](../guide/install_ja.md) · [使用ガイド](../guide/usage_ja.md) · [リファレンス（対応 URL、命名プレースホルダー、ソースからのビルド）](../guide/reference_ja.md) · [ローカルデータとキャッシュ](../guide/data_ja.md) · [NAS と Web 版：Docker サーバー・アプリの接続・WebAssembly デモ](../guide/web_ja.md) · [AI エージェント（MCP）](../guide/mcp_ja.md) · [Wiki](https://github.com/Moeary/IwaraTool/wiki)

## フィードバック

問題や欲しい機能があれば、アプリの「設定 → 情報 → フィードバック」で「問題を報告」または「機能を提案」を押してください。バージョン・プラットフォーム・設定が入力済みのフォームが GitHub で開きます。「ログを書き出す」で作る zip はアカウント・トークン・ユーザー名を含まないので、そのまま添付できます。[issue を直接作成](https://github.com/Moeary/IwaraTool/issues/new/choose) することもできます。アプリが起動しないときは [インストール · よくある質問](../guide/install_ja.md#よくある質問) を参照してください。

## 貢献

PRは大歓迎です！
変更は `dev` ブランチ向けに提出し、英語、簡体字中国語、日本語の UI 文言を同期してください。提出前にテスト一式を実行し（ビルドとテストのコマンドは [リファレンス](../guide/reference_ja.md#ソースから実行--ビルド) を参照）、UI の変更には可能であればスクリーンショットまたは短い録画を添付してください。

## ライセンス

MIT License。

**本プログラムをダウンロードした時点で、MIT ライセンスを遵守することに同意したものとみなされます。詳細は LICENSE ファイルを参照してください。**

1. 本プロジェクトを違法、公序良俗に反する目的、または法令に違反する目的で使用することを禁止します。違反した使用により生じた損害については、ユーザーが全責任を負うものとします。
2. 本プロジェクトで提供されるパッケージ版およびスクリプトは、個人の学習および研究目的のみに使用されるものであり、許可なく商用での再配布や転売を行うことはできません。
3. プロジェクトの管理者は、法令またはコミュニティのフィードバックに基づき、いつでもサービスおよびサポートを更新、中断、または終了する権利を留保します。

## 特別感謝

[hare1039](https://github.com/hare1039) 氏の [iwara-dl](https://github.com/hare1039/iwara-dl/tree/master) プロジェクトから貴重な参考とインスピレーションをいただきました。特に X-Version 署名計算とダウンロードリンク解析の実装詳細は、本プロジェクトの開発に大きな推進力となりました。
