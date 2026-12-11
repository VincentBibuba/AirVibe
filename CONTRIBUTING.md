# Contributing

Thanks for looking. Everyone here follows the [code of conduct](CODE_OF_CONDUCT.md). A few things make reviews
quick:

## Set up

```powershell
.\setup.ps1 -NoModel            # Windows: venv, packages, overlay app; no model download
cd engine
uv pip install --python .venv\Scripts\python.exe pytest pytest-asyncio ruff
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\ruff check airvibe tests
```

On macOS / Linux `./setup.sh` installs the engine and runs the tests (the voice parts are Windows-only).

## Before you open a pull request

- Changed `engine/pyproject.toml`? Run `uv lock` in `engine` and commit `engine/uv.lock` with it.
- Tests and ruff pass; for app changes `npx eslint@10.14.0 app/src`, `python tools/check_dom_ids.py` and the
  type check (`cd app`, `npm ci --ignore-scripts`, `npx tsc -p .`; the windows' API is in `app/src/types.d.ts`).
- New behaviour has a test. Hardware (mic, GPU, UI Automation, other agents) is faked in tests; see
  `engine/tests/fake_acp.py` and `engine/tests/test_dictation_flow.py` for the patterns.
- `python tools/leak_check.py` passes: no personal paths, addresses, keys or tokens in code, tests or docs.
- `python tools/check_real_input.py` passes: tests, tools and CI scripts never press real keys or move the real
  mouse (SendInput, keybd_event, pyautogui, pynput controllers, SendKeys, AutoHotkey, ...; `--rules` lists them),
  because they would act on whatever window has the focus on the machine that runs them. Fake the keyboard as
  `engine/tests/test_dictation_flow.py` does. A file that really has to do it carries a comment
  `allow-real-input: <reason>`; the check prints every such file with its reason.
- Say in the description what you checked by hand (which app you dictated into, which agent you drove).

## Where things are

| Path | What |
|---|---|
| `engine/kanpe/vibe_hub.py` | command routing: session numbers, "new session", agents by name, Orca bots |
| `engine/kanpe/vibe.py` | Claude Code sessions, push-to-talk, the speech settings |
| `engine/kanpe/acp_agent.py` | Codex / Gemini / Antigravity through ACP |
| `engine/kanpe/orca_driver.py`, `orca_voice.py` | Orca chats and bots, questions read out and answered |
| `engine/kanpe/dictation.py`, `polish.py`, `rewrite.py`, `vocab.py` | dictation, clean-up, rewrite of a selection, learned words |
| `engine/kanpe/talk.py` | conversation mode: replies read aloud (Windows voices, edge-tts), listening, barge-in |
| `engine/kanpe/stt/` | VAD and the speech engines |
| `engine/kanpe/doctor.py`, `agent_setup.py`, `models.py` | `airvibe doctor`, `airvibe setup` |
| `app/src/` | Electron: overlay, console, settings window |

## Note for maintainers

This repository is generated from an upstream repository by an export script; pull requests are welcome
here and are carried upstream by the maintainer.
