# AirVibe

**English** · [简体中文](README.zh-CN.md) · [日本語](README.ja.md)

Run your coding agents without leaving what you're doing.

Give them work, watch how it goes, and answer in one sentence when one of them asks. The window you are working in keeps
the focus the whole time.

![Demo: the talk key is held and two tasks are said; two agents work while someone goes on writing; one of them asks, is answered with "number one, the third option", and both finish](docs/images/demo-en.gif)

A real run; "x4" and "x8" mark what plays faster. [The whole window, with sound](docs/images/demo-en.mp4) (mp4, 0.9 MB).

- **An overlay shows how every task is going.** It stays on top of the program you are in, one line per task: working,
  needs you, done or failed. No switching between windows to find out.
- **Hold a key and say what you want done.** "Add a delete command to the notes app, and fix the failing date test": two
  tasks that do not depend on each other go to two agents, which work at the same time.
  You get one summary at the end, read aloud if you like.
- **When an agent needs a decision from you, the overlay shows the question.** Answer in one sentence, "number one, the
  third option" or in your own words, and that agent goes on.

AirVibe starts and runs the agents itself: Claude Code, Codex, Antigravity or DSH (DeepSeek Harness), on Windows; macOS
is a preview. Gemini CLI, Orca and T3 Code work with limits ([agents](docs/en/agents.md)).

> Status: an early preview. A personal project,
> maintained on a best-effort basis: [issues](https://github.com/VincentBibuba/AirVibe/issues) are welcome, answers may take a while.

![The overlay: state, Verbatim, Announce, screenshot, settings, console; a command box with Talk, Always on and conversation mode](docs/images/overlay-en.png)

**What does not work yet**

- The overlay does not see a Claude Code or Codex you opened yourself in a terminal or an editor.
- With Claude Code in permission mode `manual`, a refused step is shown, but saying yes does not allow it: change the mode.
- With T3 Code, questions and approvals are answered in T3 Code.
- From the second task on, an agent in a git repository works in its own copy (a worktree); you merge it in the console.

## Also in it

- **Dictation into any window.** Hold the dictation key, talk, let go: the words are typed where the cursor is (an
  editor, a terminal, an agent's prompt). A fast model cleans them up first (fillers out, "three, no, four"
  becomes "four"), or switch "Verbatim" on to type exactly what was heard.
- **Chinese, Japanese, English, and all three in one sentence.** Speech recognition runs on your own computer;
  the installer picks the model from your GPU and what you speak. It learns the words you correct.
- **Conversation mode.** Replies are read aloud in a spoken form, then AirVibe listens for your answer.
- **The app speaks your language**: Chinese (simplified or traditional), Japanese or English.

**Two manuals.** [For users](docs/en/user-guide.md): the overlay and the settings window, no commands.
[For agents](AGENT_GUIDE.md): what your AI agent reads to check, tune, fix or change AirVibe for you.

## Download for Windows

**[AirVibe-Setup-0.1.2.exe](https://github.com/VincentBibuba/AirVibe/releases/download/v0.1.2/AirVibe-Setup-0.1.2.exe)** (115 MB, Windows 10/11, 64-bit; [all releases](https://github.com/VincentBibuba/AirVibe/releases)). It is free and needs no
administrator rights, Git or Node.js. The first start asks a few questions and downloads Python, the speech model and
the packages they need (about 0.6 GB on the disk).

**The file is not signed**, because a certificate costs money every year. So Windows warns about it: a blue window says
"Windows protected your PC" and names an unknown publisher. Click **More info**, then **Run anyway**. The browser may
warn before that, that the file is not commonly downloaded: keep it (Edge: **...** > **Keep** > **Show more** > **Keep
anyway**). If Smart App Control is on (some
Windows 11 PCs), Windows can block the file with no way to continue: install from the source instead.

To check that you have the file published here, run this in PowerShell in the download folder and compare:

```powershell
Get-FileHash .\AirVibe-Setup-0.1.2.exe
# SHA-256: 998fec8baad2ffdf600a83a4034cd142a1350a65aca93cfe10f81986fa1fad73
```

What the pages ask, and installing without a window: [setup](docs/en/setup.md).

## Install from the source

**Windows 10/11** (PowerShell; [Git](https://git-scm.com/download/win) needed, and
[Node.js](https://nodejs.org/) 18+ for the overlay app):

```powershell
git clone https://github.com/VincentBibuba/AirVibe.git AirVibe
cd AirVibe
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

It checks the PC, installs Python through [uv](https://docs.astral.sh/uv/), the engine and the speech model that
fits your GPU, asks once which keys you want to hold, wires the first coding agent it finds, installs the overlay
app and ends with a check. No administrator rights are needed. Then double-click the **AirVibe** shortcut in that folder
(AirVibe.cmd does the same with a short console window).

**macOS (preview, run on one real Mac so far)**: install Node.js 18+, the same clone, then `bash install.sh --yes`,
double-click **AirVibe.command** and allow the app under Accessibility ([macOS](docs/en/macos.md)).

Options, mirrors for mainland China, updating and removing: [setup](docs/en/setup.md).

## Install by asking your AI

In Claude Code or Codex, say:

```text
Install AirVibe https://github.com/VincentBibuba/AirVibe
```

The agent follows [INSTALL_FOR_AI.md](INSTALL_FOR_AI.md): it looks at your computer, asks you once (your
languages, which agent AirVibe should drive, which keys to hold), installs from the source, and checks the result (the engine's self-test included). It asks before anything
that costs money, signs in or needs administrator rights.

## Using it

| Key or phrase | What happens |
|---|---|
| hold the **talk key** | a command for your agent |
| hold the **dictation key** | dictate into the focused window |
| "task two, …" / "new session, …" / "type: …" / "undo" | a session, a new session, typing, undo ([agents](docs/en/agents.md)) |
| Ctrl+Alt+O (Cmd+Option+O) | console: every session's steps and tool calls |
| the ⚙ button on the overlay | settings: every switch, with a search box |

The installer picks the keys and names them at the end. Without a Chinese input method, Right Shift talks and
Right Ctrl dictates; with one (Shift switches 中/英 there), Right Ctrl talks to the agent and you dictate by
starting with "type:" / "输入：", or set a dictation key in the settings window. On a Mac, Right Option talks and
Right Command dictates. Which keys fit your computer and why: [keys](docs/en/keys.md). API keys only ever come
from environment variables.

## Safety

Speech can be misheard, and by default your agent decides by itself which files to edit and which commands to
run (permission mode `auto`). Watch the overlay or the console while it works, use the agent in a git
repository so changes can be reverted, and say "undo" to put back the last step's files. Undo covers only the
files Claude Code changed with its edit tools: files an agent changed by running shell commands cannot be undone by
voice, so go back with git (`git diff`, `git restore`). For less freedom, set Settings > Vibe > Permission mode to
`acceptEdits` (edits files; most commands are refused), `manual` (edits and most commands are refused and shown to you;
you cannot allow one by voice yet) or `plan` (plans only).

## Speech engine by computer

The installer picks **SenseVoice-Small on the CPU on every computer**: one 0.24 GB model and no PyTorch, so the
install stays small (Whisper small for a language it does not know: anything but Chinese, Japanese, English and
Korean). With an NVIDIA GPU, a GPU engine is more accurate, above all when you switch language within a sentence,
but it downloads PyTorch (about 4.5 GB): pick it in the setup window, or later in settings, by what your computer
runs:

| Your computer | The most accurate engine it runs |
|---|---|
| NVIDIA GPU with 8 GB or more, 16 GB of RAM | Qwen3-ASR-1.7B (Fun-ASR-Nano for Japanese only, Whisper for English only) |
| NVIDIA GPU with 4 to 7 GB, 16 GB of RAM | Qwen3-ASR-0.6B (Whisper for English only) |
| No NVIDIA GPU (or a Mac), more than 8 GB of RAM | Fun-ASR-Nano (ONNX) on the CPU; SenseVoice-Small with fewer than 8 CPU threads |
| 8 GB of RAM | SenseVoice-Small on the CPU, the one model loaded |

Measured error rates and speeds: [engines](docs/en/engines.md).

## Computer requirements

What AirVibe takes during five minutes of use, measured with `bench/footprint.py` on 4 CPU cores: the engine with
its speech model and the overlay app together. Next to it AirVibe leaves about 5.5 GB for Windows (about 3 GB in
use on an 8 GB laptop, [Notebookcheck](https://www.notebookcheck.net/Microsoft-to-optimize-Windows-11-for-PCs-with-8GB-of-RAM.1357708.0.html)), the other apps you keep open, such as Teams (about 2 GB,
[Windows Latest](https://www.windowslatest.com/2026/06/11/microsoft-claims-ms-teams-is-more-responsive-now-but-it-still-eats-your-pcs-ram-doing-nothing/); Zoom 1 to 1.5 GB, [Zoom](https://developers.zoom.us/docs/video-sdk/system-requirements/)) and a browser (about 1 GB).

| | Computer | Speech engine | AirVibe's RAM | GPU memory | CPU while in use, 4 cores |
|---|---|---|---|---|---|
| Minimum | 8 GB of RAM, 4 cores, no GPU (from 5.5 GB with a warning that RAM is tight) | SenseVoice-Small | 1.0 GB | none | 9.9 % (0.3 % idle) |
| No GPU | 16 GB of RAM, 8 threads or more | Fun-ASR-Nano (ONNX) | 1.9 GB | none | 29.5 % (0.3 % idle) |
| Laptop GPU | 16 GB of RAM, NVIDIA GPU with 4 to 7 GB | Qwen3-ASR-0.6B | about 3.4 GB * | 1.8 GB * | 7.2 % for the speech engine * |
| Recommended | 16 GB of RAM, NVIDIA GPU with 8 GB or more | Qwen3-ASR-1.7B | about 5.6 GB * | 4.4 GB * | 7.2 % for the speech engine * |
| Not supported | less than 5.5 GB of RAM (a 4 GB computer) | none | Windows and your other apps leave no room | | |

\* The speech engine measured on its own on an RTX 5070 Ti; the RAM adds what the overlay app and the rest of the
engine took in the rows above (0.6 GB). GPU memory is what PyTorch reserved; the CUDA runtime takes a little
more. When memory is short when AirVibe starts, or runs out while it works, AirVibe switches to a smaller speech
engine for that run and says so; no speech is lost. `airvibe doctor` says whether the configured engine fits this
computer, and the settings window marks the recommended one.

### Download and disk space

The setup downloads Python (25 to 50 MB), the engine's packages (77 MB), SenseVoice-Small (0.24 GB) and the
overlay app's Electron. The data folder takes about 0.6 GB. A GPU engine, if you pick one, adds PyTorch (about 4.5 GB on disk) and its model (1.9 to 4.7 GB).

## Platforms

| | Windows 10/11 | macOS | Linux |
|---|---|---|---|
| Engine, agents, `airvibe doctor`, `airvibe selftest` | yes | yes (CI, Apple Silicon) | yes (CI) |
| Microphone | yes | yes (untested on a real Mac) | yes (with libportaudio2) |
| Hold-to-talk and dictation keys, typing into windows | yes | yes, with the Accessibility permission (untested on a real Mac) | no |
| Overlay app | yes | yes (from the source) | runs, untested |
| Screen context (text around the cursor, screenshots) | yes | no (needs Screen Recording) | no |
| Speech model | NVIDIA GPU or CPU | CPU | NVIDIA GPU or CPU |

## Privacy

What leaves your computer and what stays on it is listed in [PRIVACY.md](PRIVACY.md): the clean-up model sees the
dictated text and a little text around the cursor; your agents see your commands; read-aloud text goes to
Microsoft's voices unless you pick the Windows voices. Audio never leaves.

## Docs

For users: [User guide](docs/en/user-guide.md) · [All settings](docs/en/settings.md) ·
[Setup](docs/en/setup.md) · [Keys](docs/en/keys.md) · [Speech engines](docs/en/engines.md) ·
[Agents](docs/en/agents.md) · [Troubleshooting](docs/en/troubleshooting.md) · [macOS](docs/en/macos.md) ·
[Privacy](PRIVACY.md)

For agents: [AGENT_GUIDE.md](AGENT_GUIDE.md) · [Install by AI](INSTALL_FOR_AI.md) ·
[Settings reference](docs/agent/settings-reference.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) ·
[Changelog](CHANGELOG.md) · [Third-party licenses](THIRD_PARTY_LICENSES.md)

## License

Apache-2.0 (see [LICENSE](LICENSE) and [NOTICE](NOTICE)). Copyright AirVibe contributors.
