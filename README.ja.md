# AirVibe

[English](README.md) · [简体中文](README.zh-CN.md) · **日本語**

声でコーディングエージェントに話しかける。AirVibe は Claude Code、Codex、Antigravity、DSH（DeepSeek Harness）のためのローカルな
音声レイヤーで、Windows と macOS で動きます：

- **どのウィンドウにも音声入力。** 音声入力キーを押して話し、離すと、カーソル位置（エディタ、ターミナル、エージェントの入力欄）に入力
  されます。先に高速なモデルが整えます（言いよどみを除き、「3つ、いや4つ」は「4つ」に）。「そのまま入力」をオンにすると聞こえたとおりに
  入力します。
- **声でエージェントに指示。** 話すキーを押して「テストを実行して」/「2号，修一下登录页」/「新しいセッション、READMEを直して」と
  話します。AirVibe がエージェントのセッションを動かし、それぞれの様子を小さな
  オーバーレイに表示し、必要なら結果を読み上げます。
- **一言で、複数のセッションが同時に。** 番号のない指示は分けて複数のセッションが同時に進め、最後にまとめて伝えます。
- **会話モード。** 返答を話し言葉で読み上げ、そのあとあなたの答えを聞きます。
- **中国語・日本語・英語、1 文で混ぜても。** 音声認識は自分の PC で動きます。インストーラーが GPU と話す言語からモデルを選びます。直した
  言葉は覚えます。
- **アプリはあなたの言語で表示**：中国語（簡体字・繁体字）、日本語、英語。

> 状態：初期のプレビュー版です。個人のプロジェクトで、できる範囲で
> 対応します。[Issue](https://github.com/VincentBibuba/AirVibe/issues) は歓迎しますが、返事に時間がかかることがあります。

![オーバーレイ：状態、そのまま入力、読み上げ、スクリーンショット、設定、コンソール。下に指示の入力欄と、話す・常時オン・会話のボタン](docs/images/overlay-ja.png)

**説明書は 2 つ。** [利用者向け](docs/ja/user-guide.md)：オーバーレイと設定画面の使い方。コマンドは不要です。
[エージェント向け](AGENT_GUIDE.md)：AI エージェントがこれを読んで、AirVibe の確認・調整・修理・改造をあなたの代わりに行います。

## Windows 版のダウンロード

**[AirVibe-Setup-0.1.0.exe](https://github.com/VincentBibuba/AirVibe/releases/download/v0.1.0/AirVibe-Setup-0.1.0.exe)**（115 MB、Windows 10/11 64 ビット。[すべてのリリース](https://github.com/VincentBibuba/AirVibe/releases)）。無料で、管理者権限も、Git や
Node.js の準備も要りません。初回起動でいくつか質問があり、そのあと Python、音声モデル、必要なパッケージ（ディスク上で約 0.6 GB）をダウンロードします。

**このファイルには署名がありません。** 証明書に毎年お金がかかるためです。そのため Windows が警告を出します。青い画面に
「Windows によって PC が保護されました」と表示され、発行元は不明になります。**詳細情報**、**実行** の順にクリックしてください。その前に
ブラウザーが「一般的にダウンロードされていません」と警告することもあるので、保存を選びます
（Edge：**…** > **保存** > **詳細表示** > **保持する**）。スマート アプリ コントロールがオンの
Windows 11 では、続ける手段がないままブロックされることがあります。その場合はソースからインストールしてください。

ここで公開したファイルかどうかは、ダウンロードしたフォルダーの PowerShell で次を実行し、値を比べると確認できます：

```powershell
Get-FileHash .\AirVibe-Setup-0.1.0.exe
# SHA-256: bbac1f1b93a0ce44084bb89e91f7638da09434ce55c5703830f306fd379ba5dc
```

各画面の内容と、画面を出さないインストール：[インストール](docs/ja/setup.md)。

## ソースからインストール

**Windows 10/11**（PowerShell。[Git](https://git-scm.com/download/win) が必要で、オーバーレイのアプリには
[Node.js](https://nodejs.org/) 18 以上も必要です）：

```powershell
git clone https://github.com/VincentBibuba/AirVibe.git AirVibe
cd AirVibe
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

PC を調べ、[uv](https://docs.astral.sh/uv/) で Python、エンジン、GPU に合った音声モデルを入れ、押したいキーを一度だけ聞き、見つかった
最初のコーディングエージェントにつなぎ、オーバーレイのアプリを入れて、最後に動作を確認します。管理者権限は要りません。終わったら
フォルダー内の **AirVibe** ショートカットをダブルクリックします（AirVibe.cmd でも起動できますが、コンソールが一瞬表示されます）。

**macOS（プレビュー版、実機で動かしたのはまだ 1 台）**：Node.js 18 以上を入れ、同じようにクローンして `bash install.sh --yes` を
実行し、**AirVibe.command** をダブルクリックして、アクセシビリティでこのアプリを許可します（[macOS](docs/ja/macos.md)）。

オプション、中国本土向けのミラー、更新と削除：[インストール](docs/ja/setup.md)。

## AI に頼んでインストール

Claude Code か Codex にこう言います：

```text
Install AirVibe https://github.com/VincentBibuba/AirVibe
```

エージェントは [INSTALL_FOR_AI.md](INSTALL_FOR_AI.md) に従い、PC を調べ、一度だけまとめて質問し（言語、AirVibe に動かしてほしい
エージェント、押すキー）、ソースからインストールして、結果（エンジンのセルフテストを
含む）を確認します。お金がかかること、サインイン、管理者権限が要ることは必ず先に聞きます。

## 使い方

| キーや言葉 | 起きること |
|---|---|
| **話すキー**を押す | エージェントへの指示 |
| **音声入力キー**を押す | 手前のウィンドウに音声入力 |
| 「2番、…」/「新しいセッション、…」/「入力して：…」/「元に戻して」 | セッション指定、新しいセッション、入力、取り消し（[エージェント](docs/ja/agents.md)） |
| Ctrl+Alt+O（Cmd+Option+O） | コンソール：各セッションの手順とツール呼び出し |
| オーバーレイの ⚙ ボタン | 設定：すべてのスイッチ、検索欄つき |

キーはインストーラーが選び、最後に表示します。中国語の入力方式がなければ右 Shift で話し、右 Ctrl で音声入力します。中国語の入力方式が
ある場合（Shift で中/英が切り替わる）、右 Ctrl がエージェントに話すキーになり、音声入力は「入力：」と言ってから話すか、設定画面で
音声入力キーを別に決めます。Mac では右 Option で話し、右 Command で音声入力します。あなたの PC に合うキーとその理由：
[キー](docs/ja/keys.md)。API キーは環境変数からだけ読みます。

## 安全のために

音声は聞き間違えることがあります。また初期設定では、どのファイルを変えどのコマンドを実行するかをエージェントが自分で決めます（権限
モード `auto`）。作業中はオーバーレイかコンソールを見て、元に戻せるよう git リポジトリで使ってください。「元に戻して」で直前の手順の
ファイルを戻せます。戻せるのは Claude Code が編集ツールで変えたファイルだけで、エージェントがコマンドを実行して変えたファイルは声では
戻せません。そのときは git（`git diff`、`git restore`）で戻してください。毎回承認したいなら、設定 › Vibe › 権限モード を `manual`
（計画だけなら `plan`）にします。

## PC ごとの音声エンジン

インストーラーは**どの PC でも CPU の SenseVoice-Small を選びます**。モデルは 0.24 GB の 1 つだけで PyTorch も入れないので、
インストールが小さく済みます（中・日・英・韓以外の言語には Whisper small）。NVIDIA GPU があれば GPU エンジンのほうが正確で、特に文の
途中で言語が切り替わるときに差が出ますが、PyTorch（約 4.5 GB）をダウンロードします。必要ならセットアップ画面か、あとで設定から選んで
ください。PC ごとに動く、いちばん正確なエンジン：

| PC | 動くいちばん正確なエンジン |
|---|---|
| NVIDIA GPU 8 GB 以上、メモリ 16 GB | Qwen3-ASR-1.7B（日本語だけなら Fun-ASR-Nano、英語だけなら Whisper） |
| NVIDIA GPU 4〜7 GB、メモリ 16 GB | Qwen3-ASR-0.6B（英語だけなら Whisper） |
| NVIDIA GPU なし（または Mac）、メモリ 8 GB 超 | CPU で Fun-ASR-Nano（ONNX）。CPU が 8 スレッド未満なら SenseVoice-Small |
| メモリ 8 GB | CPU で SenseVoice-Small、読み込むのはこのモデルだけ |

実測した誤り率と速さ：[エンジン](docs/ja/engines.md)。

## 動作に必要な PC

5 分間使ったときに AirVibe が使う量を `bench/footprint.py` で 4 コアに絞って実測しました（エンジンと音声モデル、オーバーレイ
アプリの合計）。ほかのアプリ用に約 5.5 GB を残します：Windows（8 GB のノート PC で約 3 GB、[Notebookcheck](https://www.notebookcheck.net/Microsoft-to-optimize-Windows-11-for-PCs-with-8GB-of-RAM.1357708.0.html)）、
同時に開いているほかのアプリ（Teams 約 2 GB、[Windows Latest](https://www.windowslatest.com/2026/06/11/microsoft-claims-ms-teams-is-more-responsive-now-but-it-still-eats-your-pcs-ram-doing-nothing/)、Zoom 1〜1.5 GB、[Zoom](https://developers.zoom.us/docs/video-sdk/system-requirements/)）、
ブラウザー（約 1 GB）。

| | PC | 音声エンジン | AirVibe のメモリ | GPU メモリ | 使用中の CPU（4 コア） |
|---|---|---|---|---|---|
| 最低 | メモリ 8 GB、4 コア、GPU なし（5.5 GB からメモリ不足の警告つきで動作） | SenseVoice-Small | 1.0 GB | 使わない | 9.9 %（待機中 0.3 %） |
| GPU なし | メモリ 16 GB、8 スレッド以上 | Fun-ASR-Nano（ONNX） | 1.9 GB | 使わない | 29.5 %（待機中 0.3 %） |
| ノート PC の GPU | メモリ 16 GB、NVIDIA GPU 4〜7 GB | Qwen3-ASR-0.6B | 約 3.4 GB * | 1.8 GB * | 音声エンジン 7.2 % * |
| 推奨 | メモリ 16 GB、NVIDIA GPU 8 GB 以上 | Qwen3-ASR-1.7B | 約 5.6 GB * | 4.4 GB * | 音声エンジン 7.2 % * |
| 非対応 | メモリ 5.5 GB 未満（4 GB の PC など） | なし | Windows とほかのアプリで埋まる | | |

\* RTX 5070 Ti で音声エンジンだけを測りました。メモリには上の行で測ったオーバーレイアプリとエンジンの残りの分（0.6 GB）を足しています。GPU メモリは PyTorch が確保した量で、CUDA ランタイムがもう少し使います。
起動時にメモリが足りないとき、動作中にメモリが尽きたときは、その回だけ小さい音声エンジンに切り替えて知らせます。音声は失われません。
`airvibe doctor` は設定中のエンジンがこの PC に合うかを示し、設定画面はおすすめのエンジンに印を付けます。

### ダウンロード量とディスク容量

インストール時に Python（25〜50 MB）、エンジンのパッケージ（77 MB）、SenseVoice-Small（0.24 GB）、オーバーレイアプリの Electron を
ダウンロードします。データフォルダーは約 0.6 GB です。GPU エンジンを選ぶと、PyTorch（ディスク上で
約 4.5 GB）とそのモデル（1.9〜4.7 GB）が加わります。

## 対応プラットフォーム

| | Windows 10/11 | macOS | Linux |
|---|---|---|---|
| エンジン、エージェント、`airvibe doctor`、`airvibe selftest` | 対応 | 対応（CI、Apple シリコン） | 対応（CI） |
| マイク | 対応 | 対応（実機の Mac では未確認） | 対応（libportaudio2 が必要） |
| 押して話すキー・音声入力キー、ウィンドウへの入力 | 対応 | アクセシビリティの許可で対応（実機の Mac では未確認） | 非対応 |
| オーバーレイアプリ | 対応 | 対応（ソースから） | 動くが未確認 |
| 画面のコンテキスト（カーソル付近の文字、スクリーンショット） | 対応 | 非対応（画面収録が必要） | 非対応 |
| 音声モデル | NVIDIA GPU または CPU | CPU | NVIDIA GPU または CPU |

## プライバシー

PC の外に出るもの・PC に残るものは [PRIVACY.ja.md](PRIVACY.ja.md) に書いてあります：整形モデルは音声入力の文字とカーソル付近の少しの文字を、
エージェントはあなたの指示を見ます。読み上げる文はマイクロソフトの音声サービスに送られます（Windows の音声を選んだ場合を除く）。
音声は外に出ません。

## ドキュメント

利用者向け：[使い方](docs/ja/user-guide.md) · [全設定](docs/ja/settings.md) ·
[インストール](docs/ja/setup.md) · [キー](docs/ja/keys.md) · [音声エンジン](docs/ja/engines.md) ·
[エージェント](docs/ja/agents.md) · [トラブルシューティング](docs/ja/troubleshooting.md) · [macOS](docs/ja/macos.md) ·
[プライバシー](PRIVACY.ja.md)

エージェント向け（英語）：[AGENT_GUIDE.md](AGENT_GUIDE.md) · [AI によるインストール](INSTALL_FOR_AI.md) ·
[設定リファレンス](docs/agent/settings-reference.md) · [開発に参加](CONTRIBUTING.md) · [セキュリティ](SECURITY.md) ·
[変更履歴](CHANGELOG.md) · [サードパーティのライセンス](THIRD_PARTY_LICENSES.md)

## ライセンス

Apache-2.0（[LICENSE](LICENSE) と [NOTICE](NOTICE) を参照）。著作権者は AirVibe contributors です。
