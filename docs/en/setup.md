**English** · [简体中文](../zh-CN/setup.md) · [日本語](../ja/setup.md)

# Install AirVibe

## With the installer

**Windows**: download `AirVibe-Setup-<version>.exe` from [Releases](https://github.com/VincentBibuba/AirVibe/releases)
and double-click it. The pages: welcome, the install folder (default `%LOCALAPPDATA%\Programs\AirVibe`, no
administrator rights), **Options** (the data folder for the speech models and Python, 0.7 to 12 GB; another drive
is suggested when C: has little room; desktop and Start-menu shortcuts; start with Windows), and finish (start
AirVibe now). The first start opens the setup window: your languages, the speech engine (the recommended one
marked, with its size and the PC it suits), the download in the background, the keys, your coding agent and a
microphone test. Everything can be changed later in the settings window.

The file is not signed: when Windows says "Windows protected your PC", click **More info**, then **Run anyway**. The
[README](../../README.md#download-for-windows) has the file's SHA-256.

**macOS** (preview): the `.dmg` is not published yet; until it is, install [from the source](macos.md). It will work like
this: open the `.dmg`, drag AirVibe into Applications, right-click it there and choose **Open**
(once; on macOS 15: System Settings > Privacy & Security > **Open Anyway**). The first start runs the same setup,
plus the Accessibility permission and "Open at login".

## Silent install (scripts and agents)

Every page has a flag, so a script or an AI agent can install without a window:

```powershell
AirVibe-Setup-0.1.2.exe /S /SETUP /ENGINE=auto /LANGS=zh,en /AGENT=claude /DATADIR="D:\AirVibe"
```

| Flag | What it does |
|---|---|
| `/S` | silent: no pages, the defaults or the flags below |
| `/DATADIR="D:\AirVibe"` | the data folder (speech models, Python, settings); a folder that already holds other files gets an `AirVibe` folder inside it |
| `/NODESKTOP`, `/NOSTARTMENU` | no desktop or Start-menu shortcut |
| `/AUTOSTART` | start with Windows |
| `/SETUP` | also set up the speech engine now (no window): Python, packages, model, self-test; the exit code and `<data folder>\install-result.json` say how it went |
| `/LANGS=zh,en` `/ENGINE=auto` `/KEYS=auto` `/AGENT=auto` `/WORKDIR="D:\code\app"` `/CHINA` `/NOMODEL` | with `/SETUP`: the languages, the engine, the keys, the agent, its project folder (default Documents\AirVibe), mainland-China mirrors, no model download yet |
| `/RUN` | start AirVibe afterwards |
| `/D=C:\Apps\AirVibe` | the install folder (last on the line, no quotes) |

## By asking your AI

In Claude Code, Codex, GitHub Copilot, Cursor or any coding agent with a terminal, say:

```text
Install AirVibe https://github.com/VincentBibuba/AirVibe
```

The agent follows [INSTALL_FOR_AI.md](../../INSTALL_FOR_AI.md): it looks at your computer, asks you once (the
languages you speak, which agent AirVibe should drive, which keys to hold), installs, and checks the result with
`airvibe doctor` and `airvibe selftest`. It asks before anything that costs money, signs in or needs administrator
rights, and it never asks for an API key.

## By hand on Windows

```powershell
git clone https://github.com/VincentBibuba/AirVibe.git AirVibe
cd AirVibe
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

The installer checks the PC, installs Python through [uv](https://docs.astral.sh/uv/), the engine and the
speech model that fits your GPU, asks once which keys you want to hold, wires the first coding agent it finds,
installs the overlay app (Node.js 18+ needed) and ends with `airvibe doctor`. Then double-click
the **AirVibe** shortcut (AirVibe.cmd does the same with a short console window).

## By hand on macOS

The macOS version is a preview: it was run on one real Mac so far (iMac M1, 8 GB, macOS 14.5), without the microphone,
real keys and pasting ([macOS](macos.md)).

```sh
git clone https://github.com/VincentBibuba/AirVibe.git AirVibe
cd AirVibe
bash install.sh --yes
```

It installs the engine and a CPU speech model, the overlay app when Node.js 18+ is installed, and writes
**AirVibe.command**. Double-click it, then allow the app under Accessibility (see [macOS](macos.md)).

## Options

| Option (`install.ps1` / `install.sh`) | `setup.ps1` | What it does |
|---|---|---|
| `--languages zh` (`ja`, `en`, default `mixed`) | `-Languages zh` | The speech engine that is best for that language ([engines](engines.md)) |
| `--backend codex` | `-Agent codex` | Which agent to wire ([agents](agents.md)) |
| `--keys mouse` | `-Keys mouse` | Which keys to hold ([keys](keys.md)) |
| `--data-dir D:\AirVibe` | `-DataDir D:\AirVibe` | Settings, models and caches on another drive |
| `--china` | `-China` | Mirrors reachable from mainland China |
| `--dry-run` | | Show the plan, change nothing |

## From mainland China

`--china` (or `setup.ps1 -China`) uses hf-mirror.com for the speech models, the Tsinghua PyPI mirror, npmmirror
for Python and Electron. PyTorch's CUDA wheels still come from download.pytorch.org (about 3 GB).

## Update and remove

Installed with the installer: run a newer installer over it (settings, learned words and models are kept).
Remove it in Settings > Apps > AirVibe > Uninstall; it asks whether to delete the data folder too (No keeps it
for a later install). Silently: `"%LOCALAPPDATA%\Programs\AirVibe\Uninstall AirVibe.exe" /S` (add
`/DELETEDATA` to delete what AirVibe put in the data folder; your own files there stay). On macOS drag AirVibe from Applications to the Trash and delete
`~/Library/Application Support/AirVibe`.

From source (a clone or a ZIP):

Update:

- A clone: `git pull`, then the same install command again. Settings, learned words and models are kept.
- A ZIP download: download the new ZIP, unpack it over the old folder (or next to it), and run the install
  command again in it.

Remove: quit AirVibe (tray > **Quit AirVibe**), then in the AirVibe folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1 --dry-run    # see what would go
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1               # remove it (asks once)
```

On macOS or Linux: `bash uninstall.sh --dry-run`, then `bash uninstall.sh`. Add `--keep-data` to keep your
settings and learned words, `--models` to also delete the speech models in the Hugging Face cache.

| What | Where | Removed by the uninstall script |
|---|---|---|
| Settings, learned words, the dictation log, CPU speech models | the data folder: `%LOCALAPPDATA%\AirVibe`, `~/Library/Application Support/AirVibe`, or your `--data-dir` | yes (not with `--keep-data`) |
| The app's own settings (window sizes) | `%APPDATA%\airvibe`, `~/Library/Application Support/airvibe` | yes |
| "Start with Windows" | an entry in the user's Run key that starts this folder's app | yes |
| The AirVibe skill for your agents | `~/.claude/skills/airvibe`, `~/.agents/skills/airvibe` (only the ones AirVibe installed) | yes |
| The engine's Python packages and the app's Electron | `engine/.venv`, `app/node_modules` in the AirVibe folder | yes |
| GPU speech models (Qwen3-ASR, Fun-ASR-Nano, Whisper) | the Hugging Face cache, `%USERPROFILE%\.cache\huggingface` or `HF_HOME` | only with `--models` (other tools may share it) |
| uv, the Python it installed, its cache | `%USERPROFILE%\.local\bin\uv.exe`, `uv python dir`, `uv cache dir` | no: `uv cache clean`, `uv python uninstall --all`, then delete uv if nothing else uses it |
| Worktrees of parallel sessions | `vibe-2`, `vibe-3`... inside your own git repositories | no: `git worktree list`, then `git worktree remove vibe-2` |
| The AirVibe folder itself | where you cloned or unpacked it | no: delete it last |

What `--yes` changes: with `--yes` the installers ask nothing. When uv is missing they install it into your
user profile, and uv's installer adds `~/.local/bin` (`%USERPROFILE%\.local\bin` on Windows) to your PATH for
good. Nothing is installed system-wide and no administrator rights are used; Node.js is installed only with
`--install-node`, after you agreed.
