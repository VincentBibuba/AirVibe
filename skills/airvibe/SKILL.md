---
name: airvibe
description: Check, tune, fix or modify AirVibe, the overlay and voice control for coding agents on this computer. Use when the user asks about AirVibe - whether it works, why the hold-to-talk or dictation key, the overlay, speech recognition or an agent session does not work, changing any of its settings (keys, languages, speech engine, opacity, voice, agent backend, click-through apps), or changing its code.
---

# AirVibe

AirVibe is a local engine (Python, `airvibe serve`, 127.0.0.1) plus an overlay app (Electron) that turns speech
into commands for coding agents and dictation into any window. The full agent manual is `AGENT_GUIDE.md` at the
root of the AirVibe clone; read the part you need instead of guessing.

`airvibe` below is `engine\.venv\Scripts\airvibe` (Windows) or `engine/.venv/bin/airvibe` (macOS / Linux) in the
clone. Where the clone is: `.installed-by-airvibe` next to this file holds `<clone>/skills/airvibe`.

## Rules

- Ask the user before anything that costs money, signs in, or needs administrator rights.
- Never print, paste or store an API key; check only whether its variable is set.
- Never send real key presses, mouse clicks or recordings to test. Use `airvibe selftest`.
- Do not restart or stop the user's running AirVibe unless they ask; `airvibe config set` applies changes live.

## Check the state

```sh
airvibe doctor            # every part, one fix per problem (--json for a list of {name, status, detail, fix})
airvibe selftest          # starts its own engine on a free port, transcribes a bundled clip
airvibe config path       # data folder, settings.json, config.toml, token file, port, engine running?
```

The running engine: `GET http://127.0.0.1:<port>/health` (no token) answers `{"ok": true}`. Every other call
needs the header `x-airvibe-token: <contents of api-token in the data folder>`; never echo the token.

## Read and change settings

```sh
airvibe config list [--json] [--group hotkeys]
airvibe config get vibe.ptt_key
airvibe config set vibe.ptt_key f14          # validated; the running engine applies it at once
airvibe config reset vibe.ptt_key
```

Every key, its type, range, default and whether it needs a restart: `docs/agent/settings-reference.md`
(generated from the schema; `docs/agent/settings.schema.json` is the same as JSON Schema). Recipes for common
changes: `docs/agent/tuning.md`. Exit codes: 0 done, 2 unknown key or a value the schema refuses, 1 other errors.

## Common faults

`docs/agent/troubleshooting.md` lists them as symptom -> check -> fix. The usual ones:

- No reaction to the talk key: `airvibe doctor` "Hotkeys" and "Key ..." lines; the overlay app must be running.
- Wrong or empty transcripts: `airvibe config get languages`, `airvibe config get stt.engine`, doctor's "Speech
  model" and "Memory" lines.
- Agent does nothing: doctor's agent and sign-in lines; the user signs in themselves.
- Dictation types raw text: doctor's "Clean-up model" line (`roles.fast.*`, an API key variable not set).

## Change the code

Start at `docs/agent/code.md`: the module map, where to add a speech engine, an agent backend or a setting,
the coding rules, and which tests to run. After a change: `ruff check airvibe tests` and the related
`pytest` files in `engine/` (with `AIRVIBE_NO_KEYHOOK=1`), then `airvibe doctor` and `airvibe selftest`.
