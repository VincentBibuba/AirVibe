**English** · [简体中文](../zh-CN/troubleshooting.md) · [日本語](../ja/troubleshooting.md)

# Troubleshooting

Start with `airvibe doctor` (add `--mic` to record 1.5 s from the microphone) and `airvibe selftest`: doctor prints
one fix per problem, selftest starts the engine and transcribes a bundled clip without a microphone.

## Install

| Symptom | Fix |
|---|---|
| `setup.ps1 cannot be loaded because running scripts is disabled` | Run `powershell -ExecutionPolicy Bypass -File .\setup.ps1` (changes nothing permanently). |
| SmartScreen or the antivirus blocks a script | Right-click > Properties > Unblock. The engine uses a key hook and synthetic key presses (hold-to-talk, dictation); allow `engine\.venv\Scripts\python.exe` if it is flagged. |
| `uv` is installed but "not recognized" | Open a new terminal (PATH changed). |
| Python or packages do not download | Behind a firewall or in mainland China: `--china`. |
| `npm ci` fails while downloading Electron | `--china` sets an Electron mirror; check the proxy (`npm config get proxy`). The engine works without the app. |
| Node.js missing or too old | Install Node.js 18+ (LTS) from nodejs.org, open a new terminal, run the installer again. |

## Speech model and GPU

| Symptom | Fix |
|---|---|
| doctor: PyTorch sees no CUDA GPU | Run the installer again with `--reinstall` (Windows: `setup.ps1 -Reinstall`). |
| RTX 50xx: "sm_120 is not compatible" | `--reinstall` picks the cu128 wheels; update the NVIDIA driver first if `nvidia-smi` shows an older CUDA. |
| Text comes seconds late on a PC without a GPU | `airvibe setup --stt sense_voice --download` (0.1 s per command, a little less accurate). |
| Other apps stutter, or "out of memory" | `airvibe setup --stt qwen3_asr_gpu --model Qwen/Qwen3-ASR-0.6B`, or Whisper (`--stt whisper`). |
| The model download stops | Run it again (it resumes); in mainland China set `HF_ENDPOINT=https://hf-mirror.com`. |

## Microphone and keys

| Symptom | Fix |
|---|---|
| doctor: no default microphone | Windows: Settings > System > Sound > Input, and Privacy > Microphone > allow desktop apps. Mac: System Settings > Sound > Input, and Privacy & Security > Microphone. |
| Holding Right Shift flips 中/英 | A Chinese input method switches on Shift: `airvibe setup --keys mouse` or `--keys one`. |
| A Filter Keys question appears | Windows: Settings > Accessibility > Keyboard > Filter keys: turn off its shortcut; or another key. |
| The key opens DevTools or reloads the page | F1-F12 alone reach the app in front: use F13-F24 or a combination ([keys](keys.md)). |
| Nothing is typed into one app | Some apps refuse synthetic keys (some full-screen apps, apps run as administrator). On a Mac, allow the app under Accessibility. |
| Wrong words for your names | Add them to `[vibe] hotwords`; correct the typed word once or twice and AirVibe learns it. |
| The clean-up changed what you meant | Switch "Verbatim" on (overlay, tray or console). |

## Agents

| Symptom | Fix |
|---|---|
| Claude Code not found or not signed in | `npm i -g @anthropic-ai/claude-code`, then `claude` and `/login` in a terminal. |
| "Codex, …" says the agent is not installed | `npm i -g @agentclientprotocol/codex-acp`. |
| Gemini refuses requests | Set `GEMINI_API_KEY` to a free AI Studio key yourself, open a new terminal, start AirVibe again. |
| T3 Code: no running server or no project | Start T3 Code; `airvibe setup --agent t3code --workdir <folder>` adds the folder. |
| Orca: the CLI is not found | Start Orca once, or set `[vibe] orca_cli` to its `orca` executable. |

## The app and the engine

| Symptom | Fix |
|---|---|
| The overlay says the engine is offline | Run `airvibe serve` in a terminal to see the error. |
| doctor: the port is taken | Run the installer again with `--port <another>`. |
| The app's shortcuts do nothing; the log says "hotkey taken" | Another app holds them (often a second AirVibe): quit it, or change the key in the settings window. |
| The overlay hides behind a full-screen app | Use the app's borderless windowed mode, or the console window. |
| macOS: the app will not open, or the keys do nothing | See [macOS](macos.md): opening an unsigned app, and the Accessibility permission. |
