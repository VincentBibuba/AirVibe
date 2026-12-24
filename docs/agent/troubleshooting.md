# Troubleshooting AirVibe (for agents)

Back to the [map](../../AGENT_GUIDE.md). Always start with the two checks that change nothing:

```sh
airvibe doctor --json   # [{name, status: ok|warn|fail, detail, fix}]: apply each fix that needs no money, sign-in or admin rights
airvibe selftest        # its own engine on a free port + a bundled clip: proves the engine and the speech model
```

Then find the symptom below: run the check, apply the fix, run `airvibe doctor` again. A fix that needs the user
(a sign-in, a purchase, administrator rights, a physical key or microphone) is theirs: tell them the one step.

## The engine and the app

| Symptom | Check | Fix |
|---|---|---|
| The overlay says the engine is offline | `airvibe config path` (`engine_running`); `airvibe doctor` "Port" line | Ask the user to start AirVibe from a terminal with `airvibe serve` to see the error; fix what it names |
| "port is taken" | `airvibe doctor` "Port" | Another program holds it: `airvibe config path` shows the port; set `api_port` in config.toml (and `--port` for the installer), then the user restarts AirVibe |
| An API call returns 401 | the header name and the `api-token` file of the same data folder | Send `x-airvibe-token` with the file's content; a second data folder (`AIRVIBE_DATA`) has its own token |
| A setting does not take effect | `airvibe config get <key> --json` (`set`, `restart`) | `restart: true` keys apply after the user restarts AirVibe; a value in `vibe.json` wins for the session settings: change it with `airvibe config set`, not by hand |
| The app's shortcuts do nothing; "hotkey taken" | `airvibe doctor` "Shortcuts" | Another program (often a second AirVibe) holds them: the user quits it, or `airvibe config set hotkeys.shot <another>` |
| The engine keeps crashing | the user starts `airvibe serve` in a terminal | Fix the error it prints; a broken PyTorch: run the installer with `--reinstall` |

## Keys and dictation

| Symptom | Check | Fix |
|---|---|---|
| Holding the talk key does nothing | `airvibe config get vibe.ptt_key`; `airvibe doctor` "Hotkeys", "Key …", "Other key tools" | Set a key that fits: `airvibe setup --keys list`, then `airvibe config set vibe.ptt_key <name>`; macOS: the app needs Accessibility (the user allows it) |
| Holding Right Shift flips 中/英 | `airvibe doctor` "Key Right Shift" | A Chinese input method uses Shift: `airvibe setup --keys one` (Right Ctrl talks) or `--keys mouse` |
| No dictation key | `airvibe config get vibe.dictate_key` (empty with `--keys one`) | Say "type: …" / "输入：…", or `airvibe config set vibe.dictate_key <name>` |
| Dictation types the raw words, no clean-up | `airvibe doctor` "Clean-up model"; `airvibe config get vibe.dictate_verbatim` | Verbatim off: `airvibe config set vibe.dictate_verbatim false`; a missing key variable: the user sets it (never ask for the key); or `airvibe config set roles.fast.provider claude_code` |
| Nothing is typed into one app | which app (some refuse synthetic keys: elevated or some full-screen apps) | Not fixable from AirVibe; dictate into another window and paste |
| Wrong words for names | `airvibe config get stt.hotwords` | `airvibe config set stt.hotwords "<names>"`; corrections the user makes are learned |

## Speech recognition

| Symptom | Check | Fix |
|---|---|---|
| Empty or wrong-language text | `airvibe config get languages`; `airvibe config get stt.engine`; the window marks languages the engine does not know | `airvibe config set languages zh,en` (only the ones spoken); a fitting engine: `airvibe setup --recommend --languages zh,en` |
| Slow text on a computer without a GPU | `airvibe doctor` "Memory", "GPU" | `airvibe config set stt.engine sense_voice`, `airvibe setup --download`; the user restarts AirVibe |
| "Speech model … not downloaded" | `airvibe doctor` "Speech model" | `airvibe setup --download` (resumes; `HF_ENDPOINT=https://hf-mirror.com` in mainland China) |
| PyTorch sees no CUDA GPU | `airvibe doctor` "PyTorch" | Run the installer again with `--reinstall`; an old NVIDIA driver: the user updates it |
| Out of memory, other apps stutter | `airvibe doctor` "Memory" | A smaller engine (`sense_voice`, `funasr_nano`, or `stt.model Qwen/Qwen3-ASR-0.6B`); AirVibe also switches by itself when memory runs out |
| No microphone | `airvibe doctor --mic` | The user picks or allows a microphone in the system settings |

## Agents

| Symptom | Check | Fix |
|---|---|---|
| Commands go nowhere | `airvibe doctor` agent lines; `airvibe config get vibe.agent`, `vibe.driver` | `airvibe setup --agent <name>`; the sign-in (`claude` then `/login`, `codex login`) is the user's |
| "Codex, …" says it is not installed | `airvibe doctor` "Codex CLI" | `npm i -g @openai/codex @agentclientprotocol/codex-acp` (ask first: it installs software) |
| Gemini refuses | `airvibe doctor` sign-in line | The user sets `GEMINI_API_KEY` (a free AI Studio key) and restarts AirVibe |
| Orca: nothing happens | `airvibe doctor` "Orca", "Command bot" | Orca running; `airvibe setup --agent orca`; `vibe.orca_cli` points to its `orca` |
| T3 Code: no project | `airvibe doctor` "T3 Code project" | `airvibe setup --agent t3code --workdir <folder>` |
| The agent edits without asking | `airvibe config get vibe.permission_mode` | `airvibe config set vibe.permission_mode manual` (edits and most commands are refused and shown; with Claude Code they cannot be allowed by voice) or `acceptEdits` |

## The skill and the docs

| Symptom | Check | Fix |
|---|---|---|
| doctor: "Agent skill … outdated / missing" | `airvibe skill status` | `airvibe skill install` |
| The settings reference misses a key | `python -m airvibe.settings_doc --check` (from `engine/`) | `python -m airvibe.settings_doc --write` |
