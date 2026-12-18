# Tuning AirVibe

Back to the [map](../../AGENT_GUIDE.md). Every setting of the settings window can be read and changed from the
terminal; the [settings reference](settings-reference.md) lists them all (generated from the schema, so it is
always complete).

## The settings CLI

```sh
airvibe config list                      # key, value, "(set)" when the user changed it
airvibe config list --json               # [{key, value, default, set, type, group, restart}]
airvibe config list --group hotkeys      # one section of the window (the "group" of list --json)
airvibe config get vibe.ptt_key          # the value as plain text (lists and booleans as JSON)
airvibe config get vibe.ptt_key --json   # {key, value, default, set, type, group, restart}
airvibe config set overlay.opacity 70    # validated against the schema
airvibe config reset overlay.opacity     # back to config.toml's value, else the default
airvibe config path                      # data folder, settings.json, config.toml, api-token, port, engine running?
```

- **Running engine**: `set` and `reset` go through `PUT /settings`, exactly like a change in the settings window,
  so the overlay, the keys and the sessions follow at once. The result says `"applied": "engine"`, and
  `"restart_needed": true` for the few keys the engine reads only at start (column Restart in the reference).
  Restarting is the user's call: tell them, do not restart AirVibe yourself.
- **No engine running**: the value goes into `settings.json` (`"applied": "file"`); the engine reads it when it
  starts. `--offline` forces this even when the engine runs.
- **Values**: booleans `true/false` (or `on/off`, `yes/no`, `1/0`); numbers as digits; lists as `"a, b c"`
  (commas separate items), as several words (one item each) or as a JSON list (`'["a", "b"]'`); `"[]"` empties a
  list. A key name is pynput's (`shift_r`, `ctrl_r`, `f14`, `pause`, `alt_r`, `cmd_r`, a letter).
- **Exit codes**: 0 done; 2 unknown key, a value the schema refuses, or an app state (`app.*`, switched only in
  the app); 1 anything else (the engine did not answer, a file could not be written). With `--json` the result
  or the error is one JSON object on stdout: `{"ok": false, "error": "...", "code": 2}`.

The same through the API (the engine running; the token never printed):

```powershell
$t = Get-Content "$env:LOCALAPPDATA\AirVibe\api-token"
$body = @{ values = @{ 'overlay.opacity' = 70 } } | ConvertTo-Json
Invoke-RestMethod -Method Put http://127.0.0.1:8770/settings -Headers @{ 'x-airvibe-token' = $t } -ContentType 'application/json' -Body $body
```

`PUT /settings` answers `{"saved": true, "restart": [keys that need a restart], "values": {...}}`, or 400 with the
reason. `config.toml` is the user's hand-written file: change it only for what the window does not have
(tables such as `[vibe.acp_agents]`, `[vibe] corrections`, `talk_voices`, `api_port`), keep its comments, and
tell the user the engine reads it at start.

## Recipes

### Change the hold-to-talk key or the dictation key

```sh
airvibe setup --keys list              # the presets that fit this computer, the recommended one marked
airvibe setup --keys mouse             # a preset: talk F14 (a mouse button), dictate Right Ctrl
airvibe config set vibe.ptt_key pause  # or one key: talk
airvibe config set vibe.dictate_key ctrl_r
airvibe config set vibe.dictate_key "" # no dictation key ("type: ..." still dictates)
airvibe doctor                         # "Hotkeys" and "Key ..." lines: what the keys clash with
```

The keys work the moment they are saved. With a Chinese input method do not use `shift_r` (Shift switches
中/英); [keys](../en/keys.md) explains every choice.

### Switch the speech engine

```sh
airvibe setup --recommend                       # JSON: the engine that fits this computer and why
airvibe config set stt.engine sense_voice       # qwen3_asr_gpu | funasr_nano_gpu | whisper | funasr_nano | sense_voice
airvibe setup --download                        # fetch the configured model (resumes; asks nothing)
airvibe doctor                                  # "Speech engine", "Speech model", "Memory"
```

It needs a restart of AirVibe. The GPU engines need PyTorch with CUDA: run the installer again with `--engine
<name>` instead (it installs PyTorch, about 3 GB: ask the user first). `stt.model` picks the Whisper size or
a Hugging Face id.

### Change the languages

```sh
airvibe config set languages zh,ja,en    # codes: zh, zh-Hant, ja, en, ko, es, fr, de, pt, ru, ar, hi, id, vi, th, it, tr
```

Recognition picks among the new ones at once. SenseVoice and Fun-ASR-Nano know only some of them (the window marks
the others); `airvibe setup --recommend --languages zh,ja,en` says which engine fits.

### Change the overlay's opacity or text size

```sh
airvibe config set overlay.opacity 70      # 30 to 100, step 5
airvibe config set overlay.text_scale 110  # 85 to 130, step 5
```

### Let clicks pass through the overlay while a program is in front

```sh
airvibe config get overlay.click_through_apps                   # e.g. ["code"]
airvibe config set overlay.click_through_apps "code, figma"     # the whole list: names without .exe
```

`set` replaces the list: read it first and add to it.

### Switch the agent backend

```sh
airvibe setup --agent codex --workdir "<project folder>"   # claude | codex | gemini | antigravity | orca | t3code
airvibe doctor                                             # installed and signed in?
```

`airvibe setup --agent` checks the agent, writes `vibe.agent` / `vibe.driver` and says what the user must still
do (a sign-in runs in their own terminal). Changing `vibe.agent` alone (`airvibe config set vibe.agent gemini`)
also works for agents that are already set up. Any other ACP agent: add its command line under
`[vibe.acp_agents]` in config.toml, then `airvibe config set vibe.agent <its name>`.

### Fewer tokens: session 0

With Claude Code and every agent started over ACP (Codex, Antigravity, Gemini CLI, DSH) a command that names no session goes to session 0 first (`vibe.orchestrator`,
on by default); it hands the work to other sessions and reports back, so one command is three turns. Session 0
was about half of each command's tokens when measured (two turns of 27,000 to 29,000 tokens around a worker
turn of about 56,000; the [agents page](../en/agents.md#session-0-on-the-other-agents) has the numbers of the other
agents, where three very small tasks took four times the tokens of one session). When the user wants to
spend less:

```sh
airvibe config set vibe.orchestrator false   # applies at once; a command without a number goes to the last session
```

Or leave it on and tell the user to name the session ("1号，…", "1番、…", "task one, …"), which skips session 0
for that command. T3 Code has no session 0; with Orca its command bot does that job (`airvibe setup --agent orca`
prints the rules that make it split work).

Several sessions of Antigravity or Gemini CLI stop at each permission they ask for. When the user wants them to work
without that, and has the project under git: `airvibe config set vibe.acp_permissions allow`.

### How many sessions work at once

Session 0 opens more sessions when a request has independent parts. `vibe.max_parallel` is how many may work at the
same time (1 to 100; tasks over that wait in a queue). `auto`, the default, looks at the free memory when a task
starts: 0.75 GB per session, 4 GB kept free, never below 2. Each session also uses the plan's limits: on a small plan
set 2 or 3.

```sh
airvibe config set vibe.max_parallel 3      # applies at once; auto = by free memory
```

### Change the voice

```sh
airvibe config set vibe.talk_tts windows   # edge (Microsoft's neural voices, online) | auto | windows (offline)
airvibe config set vibe.talk_rate 1.2
airvibe config set vibe.announce true      # read out digests and what waits on the user
```

`edge` uses the edge-tts package, which talks to an unofficial, unpublished Microsoft endpoint: it may stop
working and it sends the text to be read to Microsoft. `windows` stays on the computer. A particular voice per
language: `talk_voices` in config.toml (`zh = "Xiaoxiao"`). These need a restart.

### Change the volume

```sh
airvibe config set vibe.master_volume 0.5     # 0 to 1 (0.5 = 50 %); multiplies the three below
airvibe config set vibe.announce_volume 0.3   # announcements: finished work, questions, answers to commands
airvibe config set vibe.talk_volume 0.8       # replies read aloud in conversation mode
airvibe config set vibe.ask_volume 0.6        # the sound when something starts waiting for the user
airvibe config set vibe.mute_all true         # no sound at all; the volumes keep their values
```

All of them apply at once, also to what is being read. A kind of sound at 0 is not read at all, and at
`talk_volume` 0 conversation mode does not listen after a reply. "I hear nothing": check `vibe.mute_all`, the two volumes
that apply, and quiet hours (`vibe.quiet_hours`), which win over every volume.

### Dictation: clean-up model, verbatim, send

```sh
airvibe config set vibe.dictate_verbatim true            # type exactly what was heard (applies at once)
airvibe config set roles.fast.provider gemini            # the clean-up model: anthropic, claude_code, deepseek, gemini, groq, ollama, openai, openrouter
airvibe config set roles.fast.model gemini-2.5-flash
airvibe config set vibe.dictate_send said                # press Enter after dictation: off | said ("... send it") | always
```

The provider's key comes from its environment variable (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, ...), set by the
user; `airvibe doctor` says whether it is set. `claude_code` and `ollama` need no key.

### Wake words and hotwords

```sh
airvibe config set vibe.wake_words "Claude, 小助手"   # restart needed
airvibe config set stt.hotwords "pytest, FastAPI, Kubernetes" # words recognition should prefer; at once
```

## After a change

`airvibe config get <key>` shows the value now; `airvibe doctor` checks the whole tool. Nothing else needs to run.
