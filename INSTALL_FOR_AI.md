# Installing AirVibe: instructions for an AI agent

You are an AI coding agent (Claude Code, Codex, GitHub Copilot, Cursor, Gemini CLI or another) and the user
asked you to install AirVibe from `https://github.com/VincentBibuba/AirVibe`. **On Windows, use the
installer** ([below](#the-quick-way-the-installer)): the same program people double-click, run silently. On macOS and
Linux use steps 1 to 9: the way from source (a clone); the releases hold no macOS app yet. Each step has a command, a check, and what to do if the check fails. Commands are given for Windows (PowerShell)
and for macOS / Linux (a POSIX shell).

AirVibe lets people run coding agents (Claude Code, Codex, Antigravity, DSH, Gemini CLI, Orca or T3 Code) without
leaving what they are doing: an overlay shows every task, holding a key and speaking hands out work, and an agent's
question is answered in one sentence. Speech recognition runs on the user's own machine; dictation is included. On Windows 10/11
everything works. On macOS the keys, dictation and the overlay app work with the Accessibility permission, screen
context does not, and the keys, the paste and the microphone were never tried on a real Mac (see
[macOS today](#macos-today)).

This guide is in English for you. **Talk to the user in the language they write to you in**, and point them to
the README in that language: [English](README.md), [简体中文](README.zh-CN.md), [日本語](README.ja.md) (the
docs are under `docs/en/`, `docs/zh-CN/` and `docs/ja/`).

## Rules for you

- **Ask the user first, and wait for a yes**, before anything that:
  - costs money (a paid plan, a paid API, a subscription);
  - signs in to anything (the user signs in themselves, in their own terminal or browser);
  - needs administrator rights or `sudo` (installing Node.js or Git with winget, Homebrew, system packages);
  - changes the user's environment for good (`setx`, editing `~/.zshrc`, PATH).
- **Never ask for an API key, never paste one into the chat, a command line you show, a log or a file.** If a
  key is needed, tell the user which environment variable to set and let them set it in their own terminal. To
  check it, test only whether it is set (`[bool]$env:GEMINI_API_KEY`, `test -n "$GEMINI_API_KEY" && echo set`).
- **Install only from official sources**: astral.sh for uv, nodejs.org or winget's `OpenJS.NodeJS.LTS` for
  Node.js, git-scm.com or winget's `Git.Git` for Git, this repository for AirVibe.
- **No real key presses, mouse clicks or recordings** to test the install: `airvibe selftest` checks the engine and
  the speech model with a bundled audio file. Do not send keystrokes to the user's desktop.
- Stay inside the folders this guide names (the clone and the data folder). Do not delete or move other files.
- Keep the user's time short: gather the questions of step 4 into one message.

## The quick way: the installer

1. **Ask the user in one message** the five questions of step 4 (languages, agent, project folder, keys, data
   folder), each with its default, plus mainland China when it applies. Skip the dry run: the installer checks
   the machine itself.
2. **Download the latest installer** from the repository's releases (if `$asset` or `$url` comes out empty, there is
   none for this system: stop here and use steps 1 to 9). It is not signed; the release page names its SHA-256
   (`Get-FileHash $exe`):

   ```powershell
   $rel = Invoke-RestMethod https://api.github.com/repos/VincentBibuba/AirVibe/releases/latest
   $asset = $rel.assets | Where-Object name -like 'AirVibe-Setup-*.exe' | Select-Object -First 1
   $exe = Join-Path $env:TEMP $asset.name
   Invoke-WebRequest $asset.browser_download_url -OutFile $exe
   ```

   ```sh
   # macOS (Apple Silicon): the .dmg, copied into /Applications
   url=$(curl -fsSL https://api.github.com/repos/VincentBibuba/AirVibe/releases/latest | grep -o 'https://[^"]*arm64\.dmg' | head -1)
   curl -fL "$url" -o /tmp/AirVibe.dmg && hdiutil attach -nobrowse -quiet /tmp/AirVibe.dmg -mountpoint /tmp/airvibe-dmg
   cp -R /tmp/airvibe-dmg/AirVibe.app /Applications/ && hdiutil detach -quiet /tmp/airvibe-dmg
   ```

3. **Install and set up, silently** (no window; a few minutes: Python, the engine's packages and the speech model are
   downloaded into the data folder):

   ```powershell
   $p = Start-Process -FilePath $exe -Wait -PassThru -ArgumentList '/S', '/SETUP', '/ENGINE=auto', '/LANGS=zh,en', '/AGENT=claude', '/KEYS=auto'
   $p.ExitCode
   Get-Content "$env:LOCALAPPDATA\AirVibe\install-result.json"
   ```

   ```sh
   /Applications/AirVibe.app/Contents/MacOS/AirVibe --setup=headless --engine=auto --languages=zh,en --agent=claude; echo $?
   cat ~/Library/Application\ Support/AirVibe/install-result.json
   ```

   Add as decided: `/DATADIR="D:\AirVibe"` (another drive; the JSON is then in that folder, or in an `AirVibe` folder inside it
   when it already held other files: `HKCU\Software\AirVibe` `DataDir` names it; a drive's root is refused), `/CHINA` (mirrors),
   `/KEYS=one`, `/WORKDIR="<the user's project folder>"` (where the agent works; without it
   a folder of its own, Documents\AirVibe), `/NODESKTOP`, `/NOSTARTMENU`, `/AUTOSTART` (ask first: it starts with Windows), `/D=<folder>` (the
   install folder, last). On macOS the same as `--languages= --engine= --keys= --agent= --workdir= --china`.
4. **Check**: the exit code and `code` in the JSON are those of step 6's table (0 installed and the self-test
   passed). `selftest.stt.heard` is the share of the test clip recognised; `doctor.fail` should be empty;
   `backend_status` `needs_user` means the agent needs its sign-in (step 7). **If it fails**: `<data folder>\setup.log`
   has every command and its output; a download problem is usually fixed by running the same command again with
   `/CHINA` from mainland China, or by retrying later.
5. **Tell the user** as step 9 says, and: start AirVibe from the Start menu or the desktop shortcut (macOS:
   Applications, then allow the microphone and Accessibility); Windows may show "Windows protected your PC" for the
   unsigned installer only when a person double-clicks it. Remove: Settings > Apps > AirVibe, or
   `"%LOCALAPPDATA%\Programs\AirVibe\Uninstall AirVibe.exe" /S` (add `/DELETEDATA` to delete what AirVibe put in
   the data folder, the user's own files there stay: ask first). The uninstaller hands over to a copy of itself and
   its exit code comes at once; the work takes about 15 seconds more, so before reporting it removed, wait until
   `Uninstall AirVibe.exe` and its folder are gone.

The CLI for anything after the install is `<data folder>\runtime\venv\Scripts\airvibe.exe` (macOS:
`<data folder>/runtime/venv/bin/airvibe`): `airvibe doctor`, `airvibe config ...` (AGENT_GUIDE.md).

## Step 1. Look at the machine

Windows (PowerShell):

```powershell
[Environment]::OSVersion.Version; $env:PROCESSOR_ARCHITECTURE
Get-PSDrive -PSProvider FileSystem | Select-Object Name, @{n='FreeGB';e={[math]::Round($_.Free/1e9,1)}}
Get-Command git, uv, node, winget -ErrorAction SilentlyContinue | Select-Object Name, Source
```

macOS / Linux:

```sh
uname -sm; sw_vers 2>/dev/null; df -h "$HOME"
for t in git uv node brew curl; do command -v "$t" || echo "$t: missing"; done
```

**Check**: Windows 10/11 64-bit, or macOS 12+ (Apple Silicon or Intel), or Linux x64. Git is present.
**If it fails**:
- Windows on ARM: not tested; tell the user and stop unless they want to try.
- No Git: ask the user, then Windows `winget install --id Git.Git -e` (administrator prompt), macOS
  `xcode-select --install` (a system dialog the user confirms). Or ask the user to download the repository as a
  ZIP from GitHub and unpack it.
- Windows with less than 15 GB free on C:: ask the user which drive to use (the others are listed above) and
  use it for the clone and for `--data-dir` below. An install takes 1 to 12 GB (step 3 says how much).

## Step 2. Get the code

```sh
git clone https://github.com/VincentBibuba/AirVibe.git AirVibe
cd AirVibe
```

On Windows with a low C: drive, clone onto the chosen drive, e.g. `D:\AirVibe`.

**Check**: `INSTALL_FOR_AI.md`, `install.ps1` and `install.sh` are in the folder.
**If it fails**: a private repository needs the user to be signed in to GitHub (`gh auth login`, done by the
user). Behind the Great Firewall, ask the user for a proxy or a mirror.

## Step 3. Dry run: what this machine gets

Windows:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 --yes --dry-run
```

macOS / Linux:

```sh
bash install.sh --yes --dry-run
```

It changes nothing. The last line is `AIRVIBE_INSTALL_RESULT {json}`. Read from it:

| Field | Meaning |
|---|---|
| `machine.os`, `arch`, `cpu`, `cpu_threads`, `ram_gb`, `ram_free_gb` | the machine (RAM in total and free now) |
| `machine.gpu` | `{name, vram_gb, vram_free_gb, cuda}` of an NVIDIA GPU, or `null`; `apple_silicon` on a Mac |
| `machine.system_language`, `suggested_languages` | the display language, and the `--languages` it suggests |
| `machine.low_disk`, `drives` | less than 15 GB free on the system drive; free space per drive |
| `machine.tools` | git, uv, node, winget, brew found on PATH |
| `plan.engine`, `plan.model`, `plan.tier`, `plan.reason` | the speech engine that fits, its tier (table below) and one sentence saying why: tell it to the user in their language |
| `plan.supported` | false: this computer has too little RAM for AirVibe (`plan.reason` says why; the install stops with exit code 6) |
| `plan.needs_gb` | disk space the install takes |
| `plan.agents` | every coding agent: `installed`, `signed_in` (true / false / null = cannot tell), `install`, `login` |
| `plan.backend` | the agent that would be wired: the first one installed and not signed out |

**Check**: the line exists and `"ok": true`.
**If it fails**: `"stage": "flags"` means a typo in the flags (`error` says which). No JSON line and "no Python
yet": that is fine on a fresh machine; the machine facts are then only in the commands of step 1, and step 6
installs Python. Continue. `"ok": false`, `"stage": "python"` (exit code 3): uv is there but no Python 3.11 to
3.13 is, and a dry run downloads nothing. Same as above: take the machine facts from step 1, recommend from the
tables below, and continue; step 6 brings Python 3.12 through uv (into the user profile, not system-wide).

## Step 4. Decide with the user (one message)

Ask exactly these five, in one message, each with its default in brackets, and say the user may answer "defaults"
(take them all) or change only some. Do not add other questions; the conditional ones at the end come in the same
message only when they apply.

1. **Languages you speak to the computer** [`machine.suggested_languages`, for example `zh,en`]. Codes,
   comma-separated: `zh` (Simplified Chinese), `zh-Hant`, `ja`, `en`, `ko`, `es`, `fr`, `de`, `pt`, `ru`, `ar`,
   `hi`, `id`, `vi`, `th`, `it`, `tr`; `mixed` is short for `zh,ja,en`. Two or more are treated as speech that
   switches language, also within a sentence.
2. **The coding agent AirVibe drives** [the first installed and signed-in one of `plan.agents`, in the table's order;
   none signed in: `none`, dictation only]. Offer only installed agents; say the cost from this table:

   | Agent | `--backend` | Cost and sign-in |
   |---|---|---|
   | Claude Code | `claude` | Needs a Claude plan or an API key (paid): never sign up for the user |
   | Codex CLI | `codex` | A free ChatGPT account works (lower limits). Also needs the adapter: `npm install -g @openai/codex @agentclientprotocol/codex-acp` (ask first) |
   | Orca | `orca` | Free app; must be running; turn Orca's own voice dictation off |
   | T3 Code | `t3code` | Free app running with Claude Code or Codex signed in; its CLI `npm i -g t3` |
   | Gemini CLI | `gemini` | Only with a free API key from https://aistudio.google.com/apikey, set by the user as `GEMINI_API_KEY` (the free "Sign in with Google" tier ended on 2026-06-18) |
   | Antigravity CLI | `antigravity` | Free personal Google account, weekly quota; the user signs in once with `agy`. Asks permission before every command and edit, even to list files: ask the user the permission question below |
   | DeepSeek Harness (DSH) | `dsh` | Billed per use by DeepSeek with the user's own API key (`dsh web`, Settings › Models); runs without its own sandbox (docs/en/agents.md) |
   | GitHub Copilot CLI, Cursor, other IDE agents | (none) | Not a backend: on Windows dictation still types into their chat box like into any window |

3. **The project folder the agent works in** [Documents\AirVibe, a folder of its own made on first use].
   Ask it whenever an agent is chosen (T3 Code needs one); pass it as `--workdir` (`/WORKDIR=` for the installer).
4. **The keys to hold** [`auto`: `one` when a Chinese input method is installed, else `keyboard`]. Windows:

   | `--keys` | Talk to the agent | Dictate | Good for |
   |---|---|---|---|
   | `one` | Right Ctrl | say "输入：…" / "type: …" | a Chinese input method is installed (Shift flips 中/英) |
   | `keyboard` | Right Shift | Right Ctrl | no Chinese input method. Held 8 s, Right Shift may open Filter Keys |
   | `mouse` | F14 (a mouse side button mapped to F14) | Right Ctrl | a mouse with side buttons and its own software |
   | `pause` | Pause | Right Ctrl | a full keyboard with a Pause key |

   Not offered on purpose: Alt alone, Caps Lock, F1-F12 (the held key still reaches the focused window).
   macOS (`auto` picks `keyboard`):

   | `--keys` | Talk to the agent | Dictate | Good for |
   |---|---|---|---|
   | `keyboard` | Right Option | Right Command | every Mac keyboard |
   | `mouse` | F14 (a mouse side button mapped to F14) | Right Command | a mouse with side buttons and its own software |
   | `one` | Right Option | say "输入：…" / "type: …" | one key |

   On a Mac, F1-F12 are media keys, and Caps Lock, Fn / Globe and Control+Space switch the input source.
5. **Where the data goes** [the default folder; when `machine.low_disk` is true: a new folder on the drive with the
   most free space, for example `D:\AirVibe`]. Speech model, Python and settings, 1 to 12 GB. A folder that
   already holds other files is fine: AirVibe makes its own folder inside it and never deletes the user's files.

Only when they apply, in the same message:

- **Node.js 18+** for the overlay app, if `machine.tools.node` is missing (Windows; macOS from the clone): may I
  install Node.js LTS (on Windows winget asks for administrator rights; on a Mac the installer from nodejs.org asks
  for the password)? Without it the engine still works.
- **uv**, if `machine.tools.uv` is missing: may the installer install uv, a small Python manager from astral.sh,
  into the user profile? With `--yes` it does so without asking, and uv's own installer adds its folder
  (`%USERPROFILE%\.local\bin` on Windows, `~/.local/bin` elsewhere) to the user's PATH for good: a lasting change,
  so say so. No administrator rights are needed.
- **Antigravity's permissions**, if they choose Antigravity: it asks before every command and edit, even to list
  files. Which do they want? `ask` (the default): each session stops and waits until they say "task one, yes".
  `allow`: it works without asking, and can then change any file and run any command, so only in a project under git.
  Do not choose for them; with no answer, or "defaults", leave `ask` and tell them it will stop. For `allow`, after
  step 6: `airvibe config set vibe.acp_permissions allow` (`airvibe` as in step 7); it holds for sessions opened after that.
- **Mainland China**: when the system language is Simplified Chinese, ask whether they are in mainland China; if so,
  add `--china` (`/CHINA`): download mirrors for Python, the packages and the speech model.

### Speech engine by PC

`--engine auto` (`/ENGINE=auto`) picks **SenseVoice-Small on the CPU on every PC** whose languages it knows (zh, ja,
en, ko): one 0.24 GB model and no PyTorch, so the whole install stays small. Other languages get Whisper small on
the CPU. When the PC has a GPU that fits a GPU engine, `plan.reason` says so: those engines are more accurate,
especially for mixed languages, but download PyTorch (about 4.5 GB). Offer one only if the user wants it, then pass
it by name (`/ENGINE=qwen3_asr_gpu`, `funasr_nano_gpu`, `whisper`; `--engine` from source). What each PC can run:

| Tier (`plan.tier`) | Machine | Two or more languages, or zh | ja only | en only |
|---|---|---|---|---|
| `gpu` | NVIDIA GPU with 8 GB or more, and 11 GB of RAM or more (a 16 GB laptop) | Qwen3-ASR-1.7B | Fun-ASR-Nano | Whisper large-v3-turbo |
| `gpu-small` | NVIDIA GPU with 4 to 7 GB, and 9 GB of RAM or more | Qwen3-ASR-0.6B | Qwen3-ASR-0.6B | Whisper large-v3-turbo |
| `cpu` | no usable GPU (or a Mac), more than 8 GB of RAM | Fun-ASR-Nano (ONNX) with 8+ CPU threads, else SenseVoice-Small | same | same |
| `cpu-8gb` | 8 GB of RAM or less | SenseVoice-Small (one small model) | same | same |
| `unsupported` | less RAM than the minimum (README: Computer requirements) | stops with exit code 6 | | |

Only the chosen engine's model is downloaded (plus SenseVoice, 0.24 GB, next to a GPU model: AirVibe switches to it
for a run when the GPU or RAM is short, for example while another program holds the GPU). Keep `auto` unless the
user wants something else.

## Step 5. Prerequisites

| Needed | Who installs it | How |
|---|---|---|
| Python 3.12 | the install script, through uv, inside the clone | nothing to do; never install Python system-wide for this |
| uv | the install script with `--yes` (user profile, no administrator rights; it adds `~/.local/bin` to the user's PATH: asked in step 4) | official: https://docs.astral.sh/uv/ |
| Node.js 18+ (Windows overlay app only) | you, after the user said yes | `winget install --id OpenJS.NodeJS.LTS -e`, or the installer from https://nodejs.org; or pass `--install-node` |
| Git | already there (step 2) | |
| A coding agent | the user (sign-in, plans) | step 4's table; `install` and `login` in `plan.agents` |

**Check**: `node --version` prints v18 or newer (Windows, if the overlay is wanted). Open a new terminal after
installing Node.js so PATH is fresh.
**If it fails**: continue with `--no-app`; tell the user the overlay comes once Node.js is there.

## Step 6. Install

Windows:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 --yes --languages mixed --backend auto --engine auto
#   add as decided: --keys one  --workdir "C:\path\to\project"  --data-dir "D:\AirVibe\data"  --china  --no-app
```

macOS / Linux:

```sh
bash install.sh --yes --languages mixed --backend auto --engine auto
#   add as decided: --workdir ~/code/project  --data-dir ~/AirVibe  --china
```

It takes 3 to 15 minutes (packages, then the speech model: 0.2 to 5 GB). It is safe to run again: what is there
is kept. `--china` uses mirrors when GitHub, PyPI or Hugging Face are slow or blocked.

**Check**: the exit code and the last line `AIRVIBE_INSTALL_RESULT {json}`:

| Exit code | Meaning | What you do |
|---|---|---|
| 0 | installed, the self-test passed | step 7 |
| 1 | a step failed | read the lines above the JSON and `docs/en/troubleshooting.md`; fix; run the same command again |
| 2 | a flag is wrong | `error` names it |
| 3 | something must be installed first (uv not on PATH yet) | open a new terminal and run again; or install uv from https://docs.astral.sh/uv/ |
| 4 | the speech model did not download | run again (it resumes); add `--china` in mainland China; check free space |
| 5 | installed, but the self-test failed | `selftest.serve.error` or `selftest.stt.error` and `fix` say why; step 8 |
| 6 | this machine is not supported | tell the user what `error` says |

## Step 7. The coding agent

Read `backend`, `backend_status` and `backend_note` from the JSON.

- `ready`: done.
- `needs_user`: the agent is not installed or not signed in. Tell the user the one command from `backend_note`
  (for example `claude` then `/login`, `codex login`, or setting `GEMINI_API_KEY`); they run it themselves.
  Then run `engine\.venv\Scripts\airvibe setup --agent <name>` (Windows) or `engine/.venv/bin/airvibe setup --agent
  <name>` (macOS / Linux) again.
- `none`: no agent was wired; dictation still works on Windows. Later: `airvibe setup --agent <name>`.

**Check**: `airvibe doctor` (step 8) shows no ✗ on the agent's lines.

## Step 8. Doctor and self-test

The install already ran both; the JSON has `doctor.fail`, `doctor.warn` (each `{name, detail, fix}`) and
`selftest`. With `--backend none`, the checks of the default agent nobody chose are in `doctor.agent_not_wired`
instead: not problems. To run them again:

```powershell
engine\.venv\Scripts\airvibe doctor
engine\.venv\Scripts\airvibe selftest
```

```sh
engine/.venv/bin/airvibe doctor
engine/.venv/bin/airvibe selftest
```

`airvibe selftest` starts the engine on a free port of its own (an AirVibe that is already running is not touched),
checks `/health` and one API call, then transcribes `engine/airvibe/assets/selftest.flac` (11 s of English, a
public-domain recording) with the configured speech engine. Its last line is JSON; `"ok": true` means at least
70 % of the words came back.

**Check**: `selftest.ok` is true; `doctor.fail` is empty or holds only what the user must do.
**If it fails**: apply each `fix` that needs no sign-in, money or administrator rights, then run doctor again.
Typical ones:
- `Speech model ... not downloaded`: `airvibe setup --download`.
- `Speech engine ... needs PyTorch`: run the install again with `--reinstall`.
- `Microphone: no default microphone`: the user connects or picks one (System Settings / Windows sound
  settings). Not an install problem; a machine without a microphone (a CI runner) always shows it.
- `Port ... is taken`: run the install again with `--port <another>`.
- `Shortcuts: another program holds Ctrl+Alt+O, ...` (a warning): normal when another AirVibe is already running
  on this PC; nothing to fix.
- Lines such as `Using CPython 3.12` or Hugging Face's "unauthenticated requests" warning come on stderr and are
  not errors; only the exit code and the JSON line count.
- `Overlay app: Electron is not installed`: Node.js is missing (step 5), or `cd app; npm ci` failed (from
  mainland China set `ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/` first).

## Step 9. Tell the user

Say, in the user's language, in a few lines:

- what was installed and where (the clone, `configured.data_dir`), the speech engine, its tier and why
  (`plan.tier`, `plan.reason`, translated);
- the agent and its state; anything they still have to do (`needs_user`, `doctor.fail` fixes, sign-ins);
- how to start it: double-click the **AirVibe** shortcut (Windows; AirVibe.cmd does the same with a short
  console window) or **AirVibe.command** (macOS) in the clone; on a Mac, then allow it under Accessibility (below);
- their keys: hold `configured.keys.talk` to talk to the agent, `configured.keys.dictate` to dictate into the
  focused window (with `one`: say "输入：…" / "type: …"); Ctrl+Alt+O (Cmd+Option+O on a Mac) opens the console;
- the self-test result (`selftest.stt.text`, how fast);
- which model cleans up dictation before it is typed (`doctor`'s "Clean-up model" line, for example
  `claude_code haiku`): the words heard and the text around the cursor go to that provider. To type exactly what
  was heard instead: the settings window's "Clean up with AI before typing", or
  `airvibe config set vibe.dictate_polish false`;
- that their agent can now look after AirVibe for them: `airvibe setup` installed the AirVibe skill for Claude Code,
  Codex and Gemini CLI, and any agent finds [AGENT_GUIDE.md](AGENT_GUIDE.md) through AGENTS.md. Example: "make
  the AirVibe overlay more transparent". People who prefer buttons read `docs/<lang>/user-guide.md`.

Do not start the app or press the keys yourself; the user does that.

## macOS today

The macOS version is a preview: it was run on one real Mac so far (iMac M1, 8 GB, macOS 14.5), without the microphone,
real keys and pasting.

| Works | Not on macOS |
|---|---|
| The engine, agents, `airvibe doctor`, `airvibe selftest` | Screen context: the text around the cursor, screenshots, a screen area (it needs the Screen Recording permission) |
| Speech recognition on the CPU (SenseVoice or Fun-ASR-Nano as ONNX; no CUDA) | Rewriting a selected text by voice |
| Hold-to-talk and dictation keys, through the app (uiohook) once the user allows it under Accessibility | |
| Typing dictated text: pasted with Cmd+V, the clipboard put back afterwards; without the permission the text waits on the clipboard | |
| The overlay app from the clone (`AirVibe.command`, Node.js 18+) or the .dmg built in CI (not signed with an Apple certificate) | |

**Never tried on a real Mac**: recording from a real microphone, the key hook with real keys, and pasting into
another app (what was seen running: `docs/<lang>/macos.md`). Tell the user so, and ask them to report
what `airvibe doctor` prints if one of them does not work.

After the install on a Mac, tell the user, in their language:

1. Double-click `AirVibe.command` in the clone (it opens the app so that macOS asks for permissions on the
   app's behalf, not the terminal's).
2. When the notice appears, click **Open System Settings** and switch on **Electron** (or **AirVibe** for the
   .dmg) under Privacy & Security > Accessibility; allow the microphone when asked.
3. Keys: Right Option talks, Right Command dictates (`--keys keyboard`), unless they chose otherwise.
4. The .dmg is not signed with an Apple certificate: right-click > Open (macOS 14 and older), or Privacy & Security > Open Anyway (15 and
   newer). Details: `docs/<lang>/macos.md`.

Do not open System Settings or press anything for them. Linux has the engine and the microphone (with
`libportaudio2`: `sudo apt install libportaudio2`, ask first) but no keys or typing.

## Updating and removing

- Update: `git pull` (a ZIP download: download the new ZIP and unpack it over the old folder), then the same
  install command (step 6) again. Settings, learned words and models are kept.
- Remove: ask the user first. Then the user quits AirVibe (tray > Quit), and you run `uninstall.ps1 --dry-run` /
  `bash uninstall.sh --dry-run`, show the list, and with their yes run it with `--yes` (add `--keep-data` to keep
  settings and learned words, `--models` to delete the speech models in the Hugging Face cache too). It removes
  the AirVibe skill it installed, the start-with-Windows entry, the app's folder, the data folder,
  `engine/.venv` and `app/node_modules`; its last line is `AIRVIBE_UNINSTALL_RESULT {json}` and `manual` lists
  what is left to the user (uv and its Python, `vibe-N` worktrees in their repositories, the clone itself).
  Details: [setup](docs/en/setup.md#update-and-remove).

More: [README](README.md) ([简体中文](README.zh-CN.md), [日本語](README.ja.md)) ·
[Troubleshooting](docs/en/troubleshooting.md) · [Keys](docs/en/keys.md) · [macOS](docs/en/macos.md) ·
[Privacy](PRIVACY.md)
