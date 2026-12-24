[English](../en/setup.md) · [简体中文](../zh-CN/setup.md) · **日本語**

# AirVibe のインストール

## インストーラーで

**Windows**：[Releases](https://github.com/VincentBibuba/AirVibe/releases) から `AirVibe-Setup-<バージョン>.exe` をダウンロードして
ダブルクリックします。画面は、ようこそ、インストール先（既定は `%LOCALAPPDATA%\Programs\AirVibe`、管理者権限は不要）、**オプション**
（音声モデルと Python を置くデータフォルダー、0.7〜12 GB。C ドライブの空きが少ないと別のドライブを提案。デスクトップとスタートメニューの
ショートカット。Windows 起動時に起動）、完了（すぐ AirVibe を起動）。初回起動でセットアップ画面が開きます：話す言語、音声認識エンジン
（おすすめに印、サイズと向いている PC つき）、裏でのダウンロード、キー、コーディングエージェント、マイクのテスト。どれもあとで設定画面から
変えられます。

このファイルには署名がありません。「Windows によって PC が保護されました」と出たら **詳細情報**、**実行** の順にクリックします。
ファイルの SHA-256 は [README](../../README.ja.md#windows-版のダウンロード) にあります。

**macOS**（プレビュー版）：`.dmg` はまだ公開していません。それまでは [ソースから](macos.md) インストールしてください。公開後の手順：`.dmg` を開いて AirVibe を「アプリケーション」にドラッグし、そこで右クリックして **開く** を選びます（最初の
1 回だけ。macOS 15 では システム設定 > プライバシーとセキュリティ > **このまま開く**）。初回起動で同じセットアップに加え、アクセシビリティの
許可と「ログイン時に開く」を聞きます。

## サイレントインストール（スクリプトやエージェント向け）

画面ごとにオプションがあるので、スクリプトや AI エージェントは画面を出さずにインストールできます：

```powershell
AirVibe-Setup-0.1.1.exe /S /SETUP /ENGINE=auto /LANGS=zh,en /AGENT=claude /DATADIR="D:\AirVibe"
```

| オプション | 内容 |
|---|---|
| `/S` | サイレント：画面を出さず、既定値か以下の指定で入れる |
| `/DATADIR="D:\AirVibe"` | データフォルダー（音声モデル、Python、設定）。ほかのファイルが入っているフォルダーなら、その中に `AirVibe` フォルダーを作ります |
| `/NODESKTOP`、`/NOSTARTMENU` | デスクトップ／スタートメニューのショートカットを作らない |
| `/AUTOSTART` | Windows の起動時に起動 |
| `/SETUP` | 音声エンジンもその場でセットアップ（画面なし）：Python、パッケージ、モデル、セルフテスト。結果は終了コードと `<データフォルダー>\install-result.json` |
| `/LANGS=zh,en` `/ENGINE=auto` `/KEYS=auto` `/AGENT=auto` `/WORKDIR="D:\code\app"` `/CHINA` `/NOMODEL` | `/SETUP` と一緒に：言語、エンジン、キー、エージェント、その作業フォルダー（既定は Documents\AirVibe）、中国本土ミラー、モデルを今はダウンロードしない |
| `/RUN` | インストール後に AirVibe を起動 |
| `/D=C:\Apps\AirVibe` | インストール先（行の最後に、引用符なしで） |

## AI に頼む

Claude Code、Codex、GitHub Copilot、Cursor など、ターミナルを使えるコーディングエージェントにこう言います：

```text
Install AirVibe https://github.com/VincentBibuba/AirVibe
```

エージェントは [INSTALL_FOR_AI.md](../../INSTALL_FOR_AI.md) に従って、まず PC を調べ、一度だけまとめて質問し（話す言語、AirVibe
に動かしてほしいエージェント、押すキー）、インストールしてから `airvibe doctor` と `airvibe selftest` で確認します。お金がかかること、
サインイン、管理者権限が要ることは必ず先に聞き、API キーを求めることはありません。

## Windows で手動インストール

```powershell
git clone https://github.com/VincentBibuba/AirVibe.git AirVibe
cd AirVibe
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

インストーラーは PC を確認し、[uv](https://docs.astral.sh/uv/) で Python、エンジン、GPU に合った音声モデルを入れ、押すキーを一度
だけ聞き、見つかった最初のコーディングエージェントにつなぎ、オーバーレイアプリ（Node.js 18 以上が必要）を入れて、最後に `airvibe doctor`
を実行します。あとは **AirVibe** ショートカットをダブルクリックします（AirVibe.cmd でも起動できますが、コンソールが一瞬表示されます）。

## macOS で手動インストール

Mac 版はプレビュー版です。実機で動かしたのはまだ 1 台（iMac M1、8 GB、macOS 14.5）で、マイク、本物のキー、貼り付けは試して
いません（[macOS](macos.md)）。

```sh
git clone https://github.com/VincentBibuba/AirVibe.git AirVibe
cd AirVibe
bash install.sh --yes
```

エンジンと CPU 用の音声モデルを入れ、Node.js 18 以上があればオーバーレイアプリも入れて **AirVibe.command** を作ります。それを
ダブルクリックし、アクセシビリティでアプリを許可してください（[macOS](macos.md)）。

## オプション

| オプション（`install.ps1` / `install.sh`） | `setup.ps1` | 内容 |
|---|---|---|
| `--languages zh`（`ja`、`en`、既定は `mixed`） | `-Languages zh` | その言語に一番合う音声エンジン（[エンジン](engines.md)） |
| `--backend codex` | `-Agent codex` | つなぐエージェント（[エージェント](agents.md)） |
| `--keys mouse` | `-Keys mouse` | 押すキー（[キー](keys.md)） |
| `--data-dir D:\AirVibe` | `-DataDir D:\AirVibe` | 設定・モデル・キャッシュを別のドライブに |
| `--china` | `-China` | 中国本土からつながるミラーを使う |
| `--dry-run` | | 計画を表示するだけで何も変えない |

## 中国本土から

`--china`（または `setup.ps1 -China`）で、音声モデルは hf-mirror.com、Python パッケージは清華大学の PyPI ミラー、Python と Electron は
npmmirror から取得します。PyTorch の CUDA 版は download.pytorch.org からのままです（約 3 GB）。

## 更新と削除

インストーラーで入れた場合：新しいインストーラーをそのまま実行すれば上書きされます（設定、覚えた単語、モデルは残ります）。削除は
「設定 > アプリ > AirVibe > アンインストール」。データフォルダーも消すか聞かれます（「いいえ」なら残り、再インストール時にそのまま
使えます）。サイレント削除：`"%LOCALAPPDATA%\Programs\AirVibe\Uninstall AirVibe.exe" /S`（`/DELETEDATA` で AirVibe が
データフォルダーに作ったものも削除。自分で置いたファイルは残ります）。macOS は「アプリケーション」から AirVibe をゴミ箱に入れ、`~/Library/Application Support/AirVibe` を削除します。

ソースから入れた場合（clone または ZIP）：

更新：

- git で取得した場合：`git pull` してから同じインストールコマンドをもう一度。設定、覚えた言葉、モデルはそのまま残ります。
- ZIP でダウンロードした場合：新しい ZIP を古いフォルダに上書きで展開し（または横に展開し）、その中でインストールコマンドをもう一度。

削除：AirVibe を終了してから（トレイ › **AirVibe を終了**）、AirVibe フォルダで：

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1 --dry-run    # 消えるものを確認
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1               # 削除（一度だけ確認）
```

macOS や Linux では `bash uninstall.sh --dry-run`、続けて `bash uninstall.sh`。`--keep-data` で設定と覚えた言葉を残し、`--models` で
Hugging Face キャッシュの音声モデルも消します。

| 対象 | 場所 | アンインストールで消えるか |
|---|---|---|
| 設定、覚えた言葉、音声入力の記録、CPU 用音声モデル | データフォルダ：`%LOCALAPPDATA%\AirVibe`、`~/Library/Application Support/AirVibe`、または `--data-dir` | 消える（`--keep-data` のときは残る） |
| アプリ自体の設定（ウィンドウの大きさ） | `%APPDATA%\airvibe`、`~/Library/Application Support/airvibe` | 消える |
| 「Windows の起動時に開始」 | このフォルダのアプリを起動するユーザーの Run の項目 | 消える |
| エージェント用の AirVibe スキル | `~/.claude/skills/airvibe`、`~/.agents/skills/airvibe`（AirVibe が入れたものだけ） | 消える |
| エンジンの Python パッケージとアプリの Electron | AirVibe フォルダの `engine/.venv`、`app/node_modules` | 消える |
| GPU 用音声モデル（Qwen3-ASR、Fun-ASR-Nano、Whisper） | Hugging Face キャッシュ、`%USERPROFILE%\.cache\huggingface` または `HF_HOME` | `--models` のときだけ（ほかのツールと共有している場合あり） |
| uv、uv が入れた Python、そのキャッシュ | `%USERPROFILE%\.local\bin\uv.exe`、`uv python dir`、`uv cache dir` | 消えない：`uv cache clean`、`uv python uninstall --all`、ほかで使っていなければ uv も削除 |
| 並行セッションの worktree | 自分の git リポジトリ内の `vibe-2`、`vibe-3`… | 消えない：`git worktree list` のあと `git worktree remove vibe-2` |
| AirVibe フォルダ自体 | クローンまたは展開した場所 | 消えない：最後に自分で削除 |

`--yes` で変わること：`--yes` を付けるとインストーラーは何も聞きません。uv がなければユーザーのフォルダに uv を入れ、uv のインストーラーが
`~/.local/bin`（Windows では `%USERPROFILE%\.local\bin`）を PATH に恒久的に追加します。システム全体には何も入れず、管理者権限も使いません。
Node.js は `--install-node` を付けて同意した場合だけ入れます。
