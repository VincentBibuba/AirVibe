<!-- generated from the settings schema and app/src/i18n by `python -m airvibe.settings_doc --write`; do not edit -->

# Settings reference

Every setting of the settings window, for agents and scripts. Read and change them with `airvibe config` ([tuning](tuning.md)) or the local API (`GET` / `PUT /settings`, [map](../../AGENT_GUIDE.md)). Values are stored in `settings.json` in the data folder (`airvibe config path`), above `config.toml`. Restart = the engine reads it only when it starts; all others apply at once.

## general: Basics

Language and the switches of the app itself

| Key | Type | Default | Values | Restart | Window label | What it changes |
|---|---|---|---|---|---|---|
| `languages` | langs | the system's language(s) | `zh`, `zh-Hant`, `ja`, `en`, `ko`, `es`, `fr`, `de`, `pt`, `ru`, `ar`, `hi`, `id`, `vi`, `th`, `it`, `tr` |  | Your languages | The languages you speak and read: speech recognition decides among these only (one = always that one; switching between several still works); the language below is picked from them |
| `ui_lang` | choice | the system's language(s) | `zh`, `zh-Hant`, `ja`, `en`, `ko`, `es`, `fr`, `de`, `pt`, `ru`, `ar`, `hi`, `id`, `vi`, `th`, `it`, `tr` |  | Language | The language AirVibe speaks and writes notices in, one of your languages; this window follows it (zh, ja, en only) |
| `overlay.click_through` | bool | `false` | true / false |  | Click-through mode | On now or not. Follows the overlay's dot, the tray and Ctrl+Alt+M both ways; switched on by hand it stays on after a restart (the dot still takes a click and switches it off) |
| `overlay.click_through_apps` | apps | `[]` | list of program names (no .exe) |  | Programs that switch click-through on | While one of these is in front, full screen or not, clicks pass through the overlay; off again when it leaves. Switched off by hand, it stays off until that program has left the front. Names without .exe |
| `overlay.opacity` | range | `88` | 30 to 100, step 5 % |  | Overlay opacity | How solid the overlay’s dark background is: lower shows more of the window behind. Only the background changes; text, icons and borders stay solid (below 60% the text gets a soft shadow). The overlay follows while you drag |
| `overlay.text_scale` | range | `100` | 85 to 130, step 5 % |  | Overlay text size | The size of every text on the overlay; 100% = the size it always had. The overlay follows while you drag |
| `app.privacy` | bool | (app state) | true / false |  | Hide the overlay while presenting | While on, the overlay, the console and this window stay out of screen shares, recordings and screenshots; off by default, and your choice is kept (A state of the running app: switch it in the app, not with `airvibe config`.) |
| `app.autostart` | bool | (app state) | true / false |  | Start with Windows | Open AirVibe when you sign in (A state of the running app: switch it in the app, not with `airvibe config`.) |

## vibe: Vibe

Voice commands to a coding agent

| Key | Type | Default | Values | Restart | Window label | What it changes |
|---|---|---|---|---|---|---|
| `app.always` | bool | (app state) | true / false |  | Microphone always on | Always listening; only speech that starts with a wake word is a command (Ctrl+Alt+Shift+Space; not saved: off at start) (A state of the running app: switch it in the app, not with `airvibe config`.) |
| `vibe.permission_mode` | choice | `auto` | `auto`, `acceptEdits`, `manual`, `plan` |  | Permission mode | Whether the agent asks before it edits files or runs commands (also in the tray) |
| `vibe.workdir` | text | `""` | a folder |  | Working folder | The project the agent works in; empty = Documents\AirVibe (made on first use) |
| `vibe.model` | text | `""` | text |  | Model for Claude Code | Empty = Claude Code's default |
| `vibe.wake_words` | list | `["Claude", "Cloud", "克劳德", "克劳迪", "クロード"]` | list of text | yes | Wake words | With the microphone always on, only speech that starts with one is a command; empty = everything is |
| `vibe.wake_window_s` | number | `10.0` | number | yes | Seconds awake | After the wake word alone, or after a command, this long needs no wake word |
| `vibe.hotwords` | list | `[]` | list of text | yes | Hotwords for commands | Your project and tool names, to recognise them |
| `vibe.overlay_done_max` | int | `3` | whole number ≥ 0 |  | Finished items on the overlay | How many finished ones the overlay's Vibe list shows (0 = none; working and waiting ones always show) |
| `overlay.fold_after_s` | choice | `60` | `30`, `60`, `120`, `300`, `0` |  | Fold the overlay after | In Vibe, the overlay folds into a small pill after this long without input; it opens when something needs you, or with ⤢ |
| `overlay.mini_width` | range | `480` | 280 to 1600, step 10 px |  | Folded pill width | How wide the folded Vibe pill is; wider shows more of each session's name. You can also drag the pill's left or right edge |
| `overlay.mini_height` | range | `360` | 100 to 1200, step 10 px |  | Folded pill height | The most height the folded pill takes; with many sessions it scrolls inside. You can also drag its bottom edge |
| `vibe.worktrees` | bool | `true` | true / false |  | A worktree per parallel session | In a git repository sessions 2, 3... each work in their own git worktree |
| `vibe.orchestrator` | bool | `true` | true / false |  | Session 0 hands out work | A command that names no session goes to session 0, which gives it to the others (with Orca: the Hub bot) |
| `vibe.max_parallel` | auto_int | `auto` | `auto`, or 1 to 100 |  | Sessions working at the same time | How many sessions may work at once: 1 to 100, or auto = by free memory (at least 2, 4 GB kept free). Tasks over that wait and start when a session finishes |
| `vibe.keep_audio` | bool | `false` | true / false | yes | Keep command audio | Each command's audio and text in the data folder's vibe_audio (local, to check recognition) |

## dictate: Dictation

Hold a key and talk: the text is typed at the cursor

| Key | Type | Default | Values | Restart | Window label | What it changes |
|---|---|---|---|---|---|---|
| `vibe.dictate_verbatim` | bool | `false` | true / false |  | Verbatim (no cleanup) | Every dictation is typed exactly as heard, no AI clean-up (also on the overlay, the console and the tray) |
| `vibe.dictate_polish` | bool | `true` | true / false | yes | Clean up with AI before typing | The fast model removes fillers and adds punctuation first |
| `vibe.dictate_stream` | bool | `true` | true / false | yes | Live text while talking | What is recognised so far shows under the overlay |
| `vibe.dictate_rewrite` | bool | `true` | true / false | yes | Selected text + speech = rewrite | With text selected, what you say is an instruction to change it (Esc cancels) |
| `vibe.dictate_learn` | bool | `true` | true / false | yes | Learn the words you correct | The field is read again a few seconds after typing (never password fields) |
| `vibe.dictate_send` | choice | `off` | `off`, `said`, `always` | yes | Press Enter after dictating | For input fields that send on Enter |
| `vibe.dictate_context` | bool | `true` | true / false | yes | Use the text around the cursor | The clean-up sees the app, the window title and the text near the cursor |

## voice: Sound

Where AirVibe makes sound: how loud, what is read, and when it stays quiet

| Key | Type | Default | Values | Restart | Window label | What it changes |
|---|---|---|---|---|---|---|
| `vibe.master_volume` | level | `1.0` | 0 to 1 (0.6 = 60 %) |  | Master volume | Scales all the volumes below; Play goes through each one that can be heard |
| `vibe.mute_all` | bool | `false` | true / false |  | Mute all | No sound at all; the sliders stay where they are |
| `vibe.announce_volume` | level | `1.0` | 0 to 1 (0.6 = 60 %) |  | Announcement volume | Finished work, questions waiting for you, answers to your commands |
| `vibe.talk_volume` | level | `1.0` | 0 to 1 (0.6 = 60 %) |  | Conversation reply volume | Replies read aloud in conversation mode; at 0% they are not read and AirVibe does not listen afterwards |
| `vibe.ask_volume` | level | `0.6` | 0 to 1 (0.6 = 60 %) |  | Ask sound volume | The one sound when something starts waiting for you |
| `vibe.announce` | bool | `false` | true / false |  | Voice announcements | Finished work and questions waiting for you are read out, one at a time (also the overlay's button, the tray, or "announcements on / off") |
| `vibe.ask_sound` | text | `""` | text |  | Ask sound file | With announcements off, one sound when a chat or bot starts waiting; path to a .wav / .mp3, empty = built-in |
| `app.talk` | bool | (app state) | true / false |  | Conversation mode | Replies are read aloud, then AirVibe listens for your answer (also the overlay's Talk button; not saved) (A state of the running app: switch it in the app, not with `airvibe config`.) |
| `vibe.talk` | bool | `false` | true / false | yes | Conversation mode on at start | AirVibe starts with conversation mode on |
| `vibe.talk_listen_s` | number | `8.0` | number | yes | Seconds to wait for you | After reading, how long conversation mode listens (0 = not at all) |
| `vibe.talk_barge_voice` | bool | `false` | true / false | yes | Speaking stops the voice | Use a headset: on speakers it hears itself |
| `vibe.talk_max_chars` | int | `300` | whole number ≥ 0 | yes | Read at most this many characters | The rest of a long reply is on screen |
| `vibe.talk_tts` | choice | `edge` | `edge`, `auto`, `windows` | yes | Voice | For conversation mode and announcements. The neural voices come from edge-tts; when offline, this PC's voices read |
| `vibe.talk_rate` | number | `1.5` | number | yes | Speaking speed | 1 = normal, 1.5 = 1.5x (0.5–3) |
| `vibe.quiet_hours` | bool | `false` | true / false |  | Quiet hours | Every day, by this computer's clock |
| `vibe.quiet_start` | time | `00:00` | a time of day, HH:MM |  | Start | Later than the end crosses midnight (23:00 to 07:00) |
| `vibe.quiet_end` | time | `09:00` | a time of day, HH:MM |  | End | Sound comes back at this time |
| `app.quiet_override` | bool | (app state) | true / false |  | Sound on for now | Only inside quiet hours: sound as usual until this window ends, then quiet again by itself (also in the tray; not saved) (A state of the running app: switch it in the app, not with `airvibe config`.) |

## notify: Notifications

A message to your phone when work ends while you are away

| Key | Type | Default | Values | Restart | Window label | What it changes |
|---|---|---|---|---|---|---|
| `vibe.notify_cmd` | list | `[]` | list of text | yes | Command for a phone message when away | Run when work ends while you are away; {text} is the message, e.g. ntfy, publish, my-topic, {text}; empty = none |
| `vibe.notify_away_s` | number | `300.0` | number | yes | Seconds idle = away | No keyboard or mouse input for this long (0 = always send) |

## models: Models and speech

The speech engine and the language models

| Key | Type | Default | Values | Restart | Window label | What it changes |
|---|---|---|---|---|---|---|
| `stt.engine` | choice | `qwen3_asr_gpu` | `qwen3_asr_gpu`, `funasr_nano_gpu`, `whisper`, `funasr_nano`, `sense_voice` | yes | Speech engine | Only the selected one is loaded. Qwen3 / Fun-ASR need PyTorch with CUDA and their package; without them Whisper is used |
| `stt.model` | text | `large-v3-turbo` | text | yes | Speech model | Usually leave as is: Whisper uses large-v3-turbo, the others their own default |
| `stt.hotwords` | list | `[]` | list of text |  | Recognition hotwords | Names, companies, terms, to recognise them |
| `preload_stt` | bool | `true` | true / false | yes | Load the speech model at start | The first words are faster; it takes memory until it is unloaded (next setting) |
| `stt_rest_after_min` | choice | `30` | `10`, `30`, `120`, `0` |  | Unload the speech model after | When nobody has spoken for this long, the speech model leaves memory (several GB with a GPU model). It loads again as soon as you hold the talk or dictation key; what you say meanwhile is recorded, and recognised once it is ready |
| `roles.fast.provider` | choice | `""` | `anthropic`, `claude_code`, `deepseek`, `gemini`, `groq`, `ollama`, `openai`, `openrouter` |  | Fast model: provider | Cleans up dictation and rewrites a selection; claude_code = your own Claude subscription |
| `roles.fast.model` | text | `""` | text |  | Fast model: name | e.g. claude-haiku-5-5 |
| `polish_cap_usd` | number | `1.0` | number |  | AI cleanup cost cap (USD) | With API billing: once dictation cleanup has cost this much since AirVibe started, the words are typed as heard without a model; a restart of AirVibe resets it |

## advanced: Advanced

Rarely needed

| Key | Type | Default | Values | Restart | Window label | What it changes |
|---|---|---|---|---|---|---|
| `vibe.driver` | choice | `airvibe` | `airvibe`, `orca` | yes | Who runs the sessions | airvibe = AirVibe starts Claude Code itself; orca = sessions are Orca chats and bots, AirVibe is the voice layer |
| `vibe.orca_hub` | text | `""` | text | yes | Orca Hub bot | With Orca: the bot that takes commands naming no session |
| `vibe.orca_agent` | text | `claude` | text | yes | Agent of a new Orca chat | With Orca: claude, codex, antigravity, dsh or another agent id Orca knows |
| `vibe.orca_cli` | text | `""` | text | yes | Path to orca.exe | Empty = found on its own |
| `vibe.orca_poll_s` | number | `5.0` | number | yes | Seconds between checks for a waiting chat | With Orca (0 = never) |
| `vibe.agent` | text | `""` | text |  | Agent for new sessions | Empty = Claude Code; the name of an ACP agent (codex, gemini...) runs every new session on it, session 0 too |
| `vibe.acp_agents` | agents | `{}` | name -> command (`vibe.acp_agents.<name>` sets one) | yes | Other agents (ACP) | One per line: name = the command that starts it over ACP, e.g. dsh = dsh --profile acp. The name is what you set as the agent and say in commands |
| `vibe.acp_fallback` | text | `""` | text |  | Agent when the plan runs low | At the warning level the work moves to this ACP agent; empty = off |
| `vibe.acp_permissions` | choice | `ask` | `ask`, `allow` |  | An ACP agent asks permission | Refuse and ask you, or allow once |
| `vibe.gemini_model` | text | `gemini-3-flash-preview` | text |  | Gemini CLI model | A Flash model keeps a free API key within its daily quota; empty = Gemini CLI's own choice |
| `vibe.budget_warn` | number | `0.9` | number |  | Usage warning level | Plan usage at which you are told once (0–1, 0 = never) |
| `vibe.budget_tight` | number | `0.9` | number |  | Usage level for one task at a time | From here session 0 hands out one task at a time (0 = off) |
| `vibe.budget_stop` | number | `0.98` | number |  | Usage level to stop | From here no new work is handed out (0 = off) |
| `vibe.max_listen_s` | number | `30.0` | number |  | Longest listen | Safety stop of hold-to-talk (seconds) |
| `vibe.silence_stop_s` | number | `1.5` | number |  | Silence that ends a command | Seconds of silence after you started speaking |
| `vibe.dictate_learn_after_s` | number | `8.0` | number | yes | Learning: seconds before reading again | Time for you to correct the text |
| `vibe.dictate_learn_repeat` | int | `2` | whole number ≥ 0 | yes | Learning: corrections needed | A correction is kept once you made it this many times |
| `vibe.vocab_file` | text | `""` | text | yes | Vocabulary file | Where learned words live; empty = vocabulary.json in the data folder |

## hotkeys: Hotkeys

A change works at once; the keys below are fixed

| Key | Type | Default | Values | Restart | Window label | What it changes |
|---|---|---|---|---|---|---|
| `hotkeys.shot` | accel | `Ctrl+F12` | a shortcut like Ctrl+F12, or empty |  | Screenshot key | Same as the 📷 button on the overlay: the screen under the mouse goes with the next command. A combination such as Ctrl+F12; the app takes this key for itself, so not F12 alone (Chrome DevTools); empty = off |
| `vibe.ptt_key` | key | `shift_r` | one key name (shift_r, f14, pause, a...) |  | Hold-to-talk key | Hold this key alone to say a command (Vibe), let go to send it. One key name: shift_r, f14, pause...; empty = off |
| `vibe.dictate_key` | key | `""` | one key name (shift_r, f14, pause, a...) |  | Hold-to-dictate key | Hold and talk; on release the text is typed at the cursor. One key name, e.g. alt_r, f13; empty = no dictation key |
| `vibe.dictate_raw_key` | key | `""` | one key name (shift_r, f14, pause, a...) |  | Verbatim dictation key | Dictation with this key is typed as heard, no AI clean-up (needs a dictation key); empty = off |
| `vibe.shot_key` | key | `""` | one key name (shift_r, f14, pause, a...) |  | One-key screenshot (the key is not taken) | One key name, e.g. pause, scroll_lock, f13. The press still reaches the app in front, so f12 also opens Chrome DevTools; usually leave it empty and use the screenshot key above |
