[English](../en/troubleshooting.md) · [简体中文](../zh-CN/troubleshooting.md) · **日本語**

# トラブルシューティング

まず `airvibe doctor`（`--mic` を付けるとマイクで 1.5 秒録音）と `airvibe selftest` を実行してください：doctor は問題ごとに対処を 1 つ
示し、selftest はマイクなしでエンジンを起動して付属の音声を文字起こしします。

## インストール

| 症状 | 対処 |
|---|---|
| `setup.ps1 cannot be loaded because running scripts is disabled` | `powershell -ExecutionPolicy Bypass -File .\setup.ps1` で実行します（設定は恒久的には変わりません）。 |
| SmartScreen やウイルス対策ソフトがスクリプトを止める | 右クリック › プロパティ › 許可する。エンジンはキーフックと擬似キー入力（押して話す、音声入力）を使うので、止められたら `engine\.venv\Scripts\python.exe` を許可してください。 |
| `uv` を入れたのに「認識されません」 | 新しいターミナルを開きます（PATH が変わったため）。 |
| Python やパッケージがダウンロードできない | ファイアウォールの内側や中国本土では `--china` を付けます。 |
| `npm ci` が Electron のダウンロードで失敗する | `--china` で Electron のミラーを使います。プロキシも確認（`npm config get proxy`）。アプリがなくてもエンジンは動きます。 |
| Node.js がない、または古い | nodejs.org から Node.js 18 以上（LTS）を入れ、新しいターミナルでインストーラーをもう一度。 |

## 音声モデルと GPU

| 症状 | 対処 |
|---|---|
| doctor：PyTorch が CUDA の GPU を認識しない | `--reinstall` を付けてインストーラーをもう一度（Windows：`setup.ps1 -Reinstall`）。 |
| RTX 50 シリーズ：「sm_120 is not compatible」 | `--reinstall` で cu128 版が入ります。`nvidia-smi` の CUDA が古ければ先に NVIDIA ドライバーを更新。 |
| GPU のない PC で文字が数秒遅れる | `airvibe setup --stt sense_voice --download`（1 指示 0.1 秒、精度は少し下がる）。 |
| 他のアプリがカクつく、「out of memory」 | `airvibe setup --stt qwen3_asr_gpu --model Qwen/Qwen3-ASR-0.6B`、または Whisper（`--stt whisper`）。 |
| モデルのダウンロードが止まる | もう一度実行（続きから再開）。中国本土では `HF_ENDPOINT=https://hf-mirror.com` を設定。 |

## マイクとキー

| 症状 | 対処 |
|---|---|
| doctor：既定のマイクがない | Windows：設定 › システム › サウンド › 入力、プライバシー › マイク › デスクトップアプリを許可。Mac：システム設定 › サウンド › 入力、プライバシーとセキュリティ › マイク。 |
| 右 Shift を押すと中/英が切り替わる | 中国語 IME が Shift で切り替えています：`airvibe setup --keys mouse` か `--keys one`。 |
| フィルターキーの確認が出る | Windows：設定 › アクセシビリティ › キーボード › フィルターキー：ショートカットをオフに。または別のキー。 |
| キーで開発者ツールが開く、ページが再読み込みされる | 単独の F1〜F12 は手前のアプリに届きます：F13〜F24 か組み合わせを使います（[キー](keys.md)）。 |
| 特定のアプリに入力されない | 擬似キー入力を受け付けないアプリがあります（一部の全画面アプリ、管理者として動くアプリ）。Mac ではアクセシビリティでアプリを許可。 |
| 名前などがいつも間違う | `[vibe] hotwords` に追加。入力された語を 1〜2 回直すと AirVibe が覚えます。 |
| AI の整形で意味が変わった | 「そのまま入力」をオン（オーバーレイ、トレイ、コンソール）。 |

## エージェント

| 症状 | 対処 |
|---|---|
| Claude Code が見つからない、サインインしていない | `npm i -g @anthropic-ai/claude-code` のあと、ターミナルで `claude` と `/login`。 |
| 「Codex、…」でエージェントが入っていないと言われる | `npm i -g @agentclientprotocol/codex-acp`。 |
| Gemini がリクエストを断る | `GEMINI_API_KEY` に AI Studio の無料キーをご自身で設定し、新しいターミナルで AirVibe を起動し直します。 |
| T3 Code：サーバーが動いていない、プロジェクトがない | T3 Code を起動。`airvibe setup --agent t3code --workdir <フォルダ>` でフォルダをプロジェクトに追加します。 |
| Orca：CLI が見つからない | Orca を一度起動するか、`[vibe] orca_cli` に `orca` 実行ファイルの場所を設定。 |

## アプリとエンジン

| 症状 | 対処 |
|---|---|
| オーバーレイにエンジン未接続と出る | ターミナルで `airvibe serve` を実行してエラーを確認。 |
| doctor：ポートが使われている | `--port <別の番号>` を付けてインストーラーをもう一度。 |
| このアプリのショートカットが効かず、ログに「hotkey taken」 | ほかのアプリ（よくあるのは 2 つ目の AirVibe）が使っています：終了するか、設定ウィンドウでキーを変更。 |
| 全画面アプリでオーバーレイが隠れる | そのアプリをボーダーレスウィンドウにするか、コンソールウィンドウを使います。 |
| macOS：アプリが開かない、キーが効かない | [macOS](macos.md) を参照：署名なしアプリの開き方と、アクセシビリティの許可。 |
