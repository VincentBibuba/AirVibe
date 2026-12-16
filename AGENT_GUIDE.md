# AirVibe: guide for AI agents

You are an AI agent and the user wants AirVibe checked, tuned, fixed or changed. This is the map;
the details are in [docs/agent/](docs/agent/). To install it, follow [INSTALL_FOR_AI.md](INSTALL_FOR_AI.md)
instead. People who use AirVibe without an agent read [docs/en/user-guide.md](docs/en/user-guide.md).

In the commands, `airvibe` is `engine\.venv\Scripts\airvibe` (Windows) or `engine/.venv/bin/airvibe` (macOS / Linux)
in the clone.

## Rules

- **Ask the user first** before anything that costs money, signs in, needs administrator rights or `sudo`, or
  changes their environment for good (PATH, `setx`, shell profiles).
- **Never print, paste or store an API key.** Keys come from environment variables the user sets; check only
  whether one is set (`[bool]$env:GEMINI_API_KEY`, `test -n "$GEMINI_API_KEY"`). The engine's token
  (`api-token`) is a secret too: read it into a variable, never echo it.
- **No real key presses, mouse clicks or recordings** to test anything: `airvibe selftest` checks the engine and
  the speech model with a bundled clip; the tests use fakes (`tools/check_real_input.py` enforces it).
- **Do not restart or stop the user's running AirVibe** unless they ask. `airvibe config set` changes a running
  engine without a restart; it says when a value needs one.
- Stay inside the clone and the data folder.

## The tool on one screen

| Part | What it is | Where |
|---|---|---|
| Engine | Python 3.12, `airvibe serve`: speech recognition, the agent sessions, the keys, the local API | `engine/airvibe/`, its venv `engine/.venv` |
| App | Electron: starts the engine, shows the overlay, the console, the settings window, the tray | `app/src/` (`main.js` is the main process) |
| Overlay | A small always-on-top window of the app: state, the sessions board, buttons | `app/src/overlay/` |
| Settings window | Every setting, from the engine's schema (`GET /settings`) | `app/src/settings/` |
| Console | Every session's steps and tool calls (Ctrl+Alt+O, Cmd+Option+O on a Mac) | `app/src/console/` |

| Data | Where |
|---|---|
| Data folder | `%LOCALAPPDATA%\AirVibe` (Windows), `~/Library/Application Support/AirVibe` (macOS), `~/.local/share/airvibe` (Linux), or `AIRVIBE_DATA`; `airvibe config path` prints it |
| `config.toml` | hand-written settings (comments kept); tables the window does not edit (`[vibe.acp_agents]`, `corrections`, `api_port`) |
| `settings.json` | what the settings window and `airvibe config` change; laid over `config.toml` |
| `vibe.json` | the session settings the tray changes (permission mode); `airvibe config` keeps it in step |
| `api-token` | the token of the local API |
| `dictation_log.jsonl` | what was heard and typed per dictation (`airvibe config clear-dictation-log` deletes it) |
| `vocabulary.json` | words learned from the user's corrections |
| `models/` | CPU speech models (sherpa-onnx); GPU models are in the Hugging Face cache (`HF_HOME`, default `~/.cache/huggingface`) |

| Port and API | |
|---|---|
| Engine | `http://127.0.0.1:8770` (`AIRVIBE_PORT` or `api_port` in config.toml); never listens beyond this computer |
| Health | `GET /health` without a token: `{"ok": true}` |
| Auth | every other call: header `x-airvibe-token: <api-token>`; the WebSocket `/ws?token=<api-token>` streams events |
| Settings | `GET /settings` (`schema`, `values`, `explicit`), `PUT /settings` with `{"values": {key: value}}` (400 and the reason when the schema refuses a value) |
| Commands | `POST /vibe/send` `{"text": "run the tests", "agent": 2}`, `GET /vibe/summary`, `GET /vibe/history` |

Logs: the engine prints to whatever started it (the app, or a terminal running `airvibe serve`). The quickest
full picture is `airvibe doctor --json`; `airvibe selftest` starts a second engine on a port of its own and says
what fails, without touching the running one.

```powershell
# PowerShell: one API call with the token, without printing it
$t = Get-Content "$env:LOCALAPPDATA\AirVibe\api-token"
Invoke-RestMethod http://127.0.0.1:8770/settings -Headers @{ 'x-airvibe-token' = $t } | Select-Object -ExpandProperty values
```

```sh
# macOS / Linux
t=$(cat "$(engine/.venv/bin/airvibe config path --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["api_token"])')")
curl -s --noproxy "*" -H "x-airvibe-token: $t" http://127.0.0.1:8770/settings
```

## What to read next

| Task | Read |
|---|---|
| Change a setting (keys, languages, engine, opacity, voice, agent...) | [docs/agent/tuning.md](docs/agent/tuning.md) and the generated [settings reference](docs/agent/settings-reference.md) ([JSON Schema](docs/agent/settings.schema.json)) |
| Something does not work | [docs/agent/troubleshooting.md](docs/agent/troubleshooting.md) |
| Change the code | [docs/agent/code.md](docs/agent/code.md) and [CONTRIBUTING.md](CONTRIBUTING.md) |
| Install, update, remove | [INSTALL_FOR_AI.md](INSTALL_FOR_AI.md), [setup](docs/en/setup.md) |
| What leaves the computer | [PRIVACY.md](PRIVACY.md) |

The AirVibe skill (`skills/airvibe/SKILL.md`) is installed for Claude Code (`~/.claude/skills/airvibe`) and for Codex
and Gemini CLI (`~/.agents/skills/airvibe`) by `airvibe setup`; `airvibe skill status` says where, `airvibe doctor`
says whether it is current.
