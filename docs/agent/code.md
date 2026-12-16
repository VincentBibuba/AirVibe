# Changing the code of AirVibe

Back to the [map](../../AGENT_GUIDE.md). [CONTRIBUTING.md](../../CONTRIBUTING.md) has the set-up for a human
contributor; this page is the short version for an agent.

## Module map

Engine (`engine/airvibe/`, Python 3.12):

| Module | One line |
|---|---|
| `cli.py` | the `airvibe` command: setup, doctor, selftest, config, skill, devices, serve |
| `config.py` | `config.toml` + `settings.json` -> `Config`; the data folder and the port |
| `settings.py` | the settings schema (every row of the settings window), validation, `settings.json` |
| `config_cli.py` | `airvibe config`: the schema from a terminal (live through `PUT /settings`, else the file) |
| `settings_doc.py` | the generated settings reference and user pages |
| `api/server.py` | the local API and WebSocket the app talks to (127.0.0.1, token) |
| `vibe.py` | Claude Code sessions, push-to-talk, the speech settings of Vibe mode |
| `vibe_hub.py` | several sessions at once: numbers, "new session", agents by name, spoken digests |
| `acp_agent.py` | Codex, Gemini CLI, Antigravity and any ACP agent as sessions |
| `orca_driver.py`, `orca_voice.py` | Orca chats and bots as sessions; what Orca waits on, by voice |
| `t3_driver.py` | T3 Code threads as sessions |
| `keys.py`, `keyadvice.py` | the held keys (pynput); which keys fit this computer |
| `dictate.py`, `dictation.py` | dictation: speech to text typed into the focused window, and the dictation log |
| `polish.py`, `rewrite.py`, `vocab.py` | the clean-up model, rewriting a selection, words learned from corrections |
| `focus_context.py`, `screen.py` | the app and text around the cursor; screenshots |
| `talk.py`, `chime.py`, `notify.py`, `waiting.py` | conversation mode and the voice; the ask sound; phone notices; what waits on the user |
| `stt/` | the speech engines (`base.py` interface, `qwen3.py`, `funasr_nano.py`, `whisper.py`, `sherpa.py`), VAD, streaming |
| `engines.py`, `models.py`, `memguard.py` | building the configured engine; which model fits this computer and fetching it; memory |
| `llm/` | the model router (`router.py` presets and roles) and provider adapters |
| `languages.py`, `overlay_look.py`, `foreground.py` | the user's languages; the overlay's look; click-through by program |
| `doctor.py`, `selftest.py`, `preflight.py` | `airvibe doctor`; `airvibe selftest`; checks at engine start |
| `agent_setup.py`, `install_report.py`, `skill.py` | `airvibe setup`; the installers' JSON line; the AirVibe skill for agents |
| `worktrees.py`, `undo.py`, `vibe_history.py` | parallel sessions in git worktrees; undo by voice; past sessions |

App (`app/src/`, Electron): `main.js` (starts the engine, windows, tray, global shortcuts), `preload.js` (the
windows' API, typed in `types.d.ts`), `overlay/`, `console/`, `settings/`, `region/` (drag a screen area),
`i18n/` (every word of the app in `en.json`, `zh.json`, `zh-Hant.json`, `ja.json`), `clickthrough.js`,
`mac.js`.

## Extension points

### Add a setting (it shows in the window, the CLI and the docs)

1. One row in `_schema()` in `engine/airvibe/settings.py`: `_i(group, "section.key", type, ...)` with `type` one of
   `bool`, `int`, `number`, `range` (`min`, `max`, `step`), `choice` (`choices`), `text`, `list`, `apps`, `key`,
   `accel`, `langs`; `restart=True` when the engine reads it only at start.
2. If its value is not a plain `config.toml` value, read it in `values()` the way the rows around it do.
3. The words in all four tables `app/src/i18n/*.json`: `settings.key.<key>` (label), `settings.key.<key>.hint`
   (one line), `settings.choice.<key>:<value>` for each choice.
4. Use it where it applies; if it must apply without a restart, follow the matching branch of `put_settings` in
   `api/server.py`.
5. `python -m airvibe.settings_doc --write` (from `engine/`) regenerates `docs/agent/settings-reference.md`,
   `settings.schema.json` and `docs/<lang>/settings.md`; `airvibe config` takes the key at once.

Tests: `test_settings.py`, `test_i18n_tables.py`, `test_settings_doc.py`, `test_config_cli.py`, `test_api.py`.

### Add a speech engine

1. A class with `transcribe(audio, lang_hint=None, hotwords=None, context=None) -> SttResult` (the
   `SttEngine` protocol in `stt/base.py`), in its own module under `stt/`.
2. Build it in `build_engine()` in `engines.py`; its languages in `ENGINE_LANGS` (`languages.py`); its model,
   size and tier in `models.py` (`choose`, `download`, `is_downloaded`); its memory in `memguard.NEEDS`.
3. Add it to the `stt.engine` choices in `settings.py`, the `--stt` choices in `cli.py`, `--engine` in
   `install.ps1` / `install.sh`, and `settings.choice.stt.engine:<name>` in the four i18n tables.

Tests: `test_stt_engines.py`, `test_stt_pure.py`, `test_models.py`, `test_memguard.py`; never a real microphone.

### Add an agent backend

- Any agent that speaks ACP needs no code: `[vibe.acp_agents]` in config.toml maps a name to its command line,
  `vibe.agent` picks it (`acp_agent.agent_commands`).
- A first-class one: its `AgentInfo` (programs, install and sign-in commands) in `agent_setup.INFO`, its wiring in
  `agent_setup.setup_agent`, its `--agent` choice in `cli.py` and `--backend` in the installers; a driver of its
  own only when it is not ACP (see `orca_driver.py`, `t3_driver.py`), selected by `vibe.driver` in `vibe_hub.py`.

Tests: `test_acp.py` (with `fake_acp.py`), `test_agent_setup.py`, `test_vibe_hub.py`, `test_doctor.py`.

## Coding rules

- Change only what the task needs; no unrelated renames or reformatting.
- API keys only from environment variables, never in files, logs or tests.
- No real key presses, mouse clicks, microphone or GPU in tests: fake them (`test_dictation_flow.py`,
  `fake_acp.py`, `fake_claude.py`). `tools/check_real_input.py` fails on real input.
- Every word a user reads in the app goes through the i18n tables, in all four languages.
- The README and `docs/<lang>/` say the same in English, Simplified Chinese and Japanese
  (`tools/check_docs_i18n.py`); the agent docs are English only.
- `ruff check airvibe tests` (line length 110); for the app `npx eslint@10.14.0 app/src`, `python
  tools/check_dom_ids.py app/src` and `npx tsc -p app`.

## Which tests for which change

Run from `engine/` with `AIRVIBE_NO_KEYHOOK=1` (`.venv\Scripts\python -m pytest -q <files>` on Windows,
`.venv/bin/python -m pytest -q <files>` elsewhere):

| You changed | Run |
|---|---|
| a setting, `settings.py`, the i18n tables | `tests/test_settings.py tests/test_i18n_tables.py tests/test_settings_doc.py tests/test_config_cli.py tests/test_api.py` |
| `config_cli.py`, `cli.py` | `tests/test_config_cli.py` |
| keys, dictation, polish, vocabulary | `tests/test_keys.py tests/test_keyadvice.py tests/test_dictate.py tests/test_dictation_flow.py tests/test_polish.py tests/test_vocab.py` |
| sessions, agents, Orca, T3 Code | `tests/test_vibe.py tests/test_vibe_hub.py tests/test_acp.py tests/test_orca_driver.py tests/test_t3_driver.py` |
| speech engines, models, memory | `tests/test_stt_engines.py tests/test_stt_pure.py tests/test_models.py tests/test_memguard.py tests/test_utterance.py` |
| `api/server.py` | `tests/test_api.py` |
| doctor, setup, the installers, the skill | `tests/test_doctor.py tests/test_agent_setup.py tests/test_install_scripts.py tests/test_skill.py tests/test_selftest.py` |
| the overlay (`app/src/overlay`) | `tests/test_overlay_board.py tests/test_ask_sound.py tests/test_foreground.py` (they run the `tests/js/*.cjs` with Node) |
| docs | `python tools/check_docs_i18n.py`, `python tools/check_links.py`, `python tools/leak_check.py` (from the repository root) |

Before you hand it back: the whole suite once (`pytest -q`), `ruff check airvibe tests`, then

```sh
airvibe doctor      # nothing new marked ✗
airvibe selftest    # "ok": true on its last line
```

`airvibe selftest` starts its own engine on a free port; it does not touch the user's running AirVibe. Tell the user
when the running AirVibe needs a restart to load the new code; do not restart it yourself.
