**English** · [简体中文](../zh-CN/settings.md) · [日本語](../ja/settings.md)

<!-- generated from the settings schema and app/src/i18n by `python -m airvibe.settings_doc --write`; do not edit -->

# Every setting in the settings window

Open the settings window with the ⚙ button on the overlay or from the tray icon. Every change is saved at once; a few take effect after AirVibe restarts (marked below). The search box at the top finds a setting by any word of its name or description. Prefer to ask your AI? See the [user guide](user-guide.md#ask-your-ai-to-change-it).

## Basics

Language and the switches of the app itself

| Setting | What it does |
|---|---|
| **Your languages** | The languages you speak and read: speech recognition decides among these only (one = always that one; switching between several still works); the language below is picked from them. |
| **Language** | The language AirVibe speaks and writes notices in, one of your languages; this window follows it (zh, ja, en only). |
| **Click-through mode** | On now or not. Follows the overlay's dot, the tray and Ctrl+Alt+M both ways; switched on by hand it stays on after a restart (the dot still takes a click and switches it off). |
| **Programs that switch click-through on** | While one of these is in front, full screen or not, clicks pass through the overlay; off again when it leaves. Switched off by hand, it stays off until that program has left the front. Names without .exe. |
| **Overlay opacity** | How solid the overlay’s dark background is: lower shows more of the window behind. Only the background changes; text, icons and borders stay solid (below 60% the text gets a soft shadow). The overlay follows while you drag. From 30 to 100 %. |
| **Overlay text size** | The size of every text on the overlay; 100% = the size it always had. The overlay follows while you drag. From 85 to 130 %. |
| **Hide the overlay while presenting** | While on, the overlay, the console and this window stay out of screen shares, recordings and screenshots; off by default, and your choice is kept. A switch of the running app. |
| **Start with Windows** | Open AirVibe when you sign in. A switch of the running app. |

## Vibe

Voice commands to a coding agent

| Setting | What it does |
|---|---|
| **Microphone always on** | Always listening; only speech that starts with a wake word is a command (Ctrl+Alt+Shift+Space; not saved: off at start). A switch of the running app. |
| **Permission mode** | Whether the agent asks before it edits files or runs commands (also in the tray). Choices: auto (decides itself; recommended) / acceptEdits (edits without asking) / manual (asks every step) / plan (plans only). |
| **Working folder** | The project the agent works in; empty = Documents\AirVibe (made on first use). |
| **Model for Claude Code** | Empty = Claude Code's default. |
| **Wake words** | With the microphone always on, only speech that starts with one is a command; empty = everything is. Takes effect after a restart. |
| **Seconds awake** | After the wake word alone, or after a command, this long needs no wake word. Takes effect after a restart. |
| **Hotwords for commands** | Your project and tool names, to recognise them. Takes effect after a restart. |
| **Finished items on the overlay** | How many finished ones the overlay's Vibe list shows (0 = none; working and waiting ones always show). |
| **Fold the overlay after** | In Vibe, the overlay folds into a small pill after this long without input; it opens when something needs you, or with ⤢. Choices: 30 seconds / 1 minute / 2 minutes / 5 minutes / Never. |
| **Folded pill width** | How wide the folded Vibe pill is; wider shows more of each session's name. You can also drag the pill's left or right edge. From 280 to 1600 px. |
| **Folded pill height** | The most height the folded pill takes; with many sessions it scrolls inside. You can also drag its bottom edge. From 100 to 1200 px. |
| **A worktree per parallel session** | In a git repository sessions 2, 3... each work in their own git worktree. |
| **Session 0 hands out work** | A command that names no session goes to session 0, which gives it to the others (with Orca: the Hub bot). |
| **Sessions working at the same time** | How many sessions may work at once: 1 to 100, or auto = by free memory (at least 2, 4 GB kept free). Tasks over that wait and start when a session finishes. |
| **Keep command audio** | Each command's audio and text in the data folder's vibe_audio (local, to check recognition). Takes effect after a restart. |

## Dictation

Hold a key and talk: the text is typed at the cursor

| Setting | What it does |
|---|---|
| **Verbatim (no cleanup)** | Every dictation is typed exactly as heard, no AI clean-up (also on the overlay, the console and the tray). |
| **Clean up with AI before typing** | The fast model removes fillers and adds punctuation first. Takes effect after a restart. |
| **Live text while talking** | What is recognised so far shows under the overlay. Takes effect after a restart. |
| **Selected text + speech = rewrite** | With text selected, what you say is an instruction to change it (Esc cancels). Takes effect after a restart. |
| **Learn the words you correct** | The field is read again a few seconds after typing (never password fields). Takes effect after a restart. |
| **Press Enter after dictating** | For input fields that send on Enter. Choices: Never / When you end with "send it" / Always. Takes effect after a restart. |
| **Use the text around the cursor** | The clean-up sees the app, the window title and the text near the cursor. Takes effect after a restart. |

## Sound

Where AirVibe makes sound: how loud, what is read, and when it stays quiet

### Volume

Changes apply at once, also to what is playing; 0% = silent

| Setting | What it does |
|---|---|
| **Master volume** | Scales all the volumes below; Play goes through each one that can be heard. From 0 to 100 %. |
| **Mute all** | No sound at all; the sliders stay where they are. |
| **Announcement volume** | Finished work, questions waiting for you, answers to your commands. From 0 to 100 %. |
| **Conversation reply volume** | Replies read aloud in conversation mode; at 0% they are not read and AirVibe does not listen afterwards. From 0 to 100 %. |
| **Ask sound volume** | The one sound when something starts waiting for you. From 0 to 100 %. |

### Announcements

What AirVibe says on its own: finished work and questions waiting for you

| Setting | What it does |
|---|---|
| **Voice announcements** | Finished work and questions waiting for you are read out, one at a time (also the overlay's button, the tray, or "announcements on / off"). |

### Ask sound

One sound when something starts waiting for you while announcements are off

| Setting | What it does |
|---|---|
| **Ask sound file** | With announcements off, one sound when a chat or bot starts waiting; path to a .wav / .mp3, empty = built-in. |

### Conversation mode

Replies are read aloud, then AirVibe listens for your answer

| Setting | What it does |
|---|---|
| **Conversation mode** | Replies are read aloud, then AirVibe listens for your answer (also the overlay's Talk button; not saved). A switch of the running app. |
| **Conversation mode on at start** | AirVibe starts with conversation mode on. Takes effect after a restart. |
| **Seconds to wait for you** | After reading, how long conversation mode listens (0 = not at all). Takes effect after a restart. |
| **Speaking stops the voice** | Use a headset: on speakers it hears itself. Takes effect after a restart. |
| **Read at most this many characters** | The rest of a long reply is on screen. Takes effect after a restart. |

### Reading voice

The voice and speed shared by announcements and conversation mode

| Setting | What it does |
|---|---|
| **Voice** | For conversation mode and announcements. The neural voices come from edge-tts; when offline, this PC's voices read. Choices: Neural voices (online, recommended) / This PC's voices first (starts sooner) / Windows voices only (offline). Takes effect after a restart. |
| **Speaking speed** | 1 = normal, 1.5 = 1.5x (0.5–3). Takes effect after a restart. |

### Quiet hours

No spoken lines and no sounds in this time; recognition, the overlay and replies work as usual, and nothing skipped is played later

| Setting | What it does |
|---|---|
| **Quiet hours** | Every day, by this computer's clock. |
| **Start** | Later than the end crosses midnight (23:00 to 07:00). |
| **End** | Sound comes back at this time. |
| **Sound on for now** | Only inside quiet hours: sound as usual until this window ends, then quiet again by itself (also in the tray; not saved). A switch of the running app. |

## Notifications

A message to your phone when work ends while you are away

| Setting | What it does |
|---|---|
| **Command for a phone message when away** | Run when work ends while you are away; {text} is the message, e.g. ntfy, publish, my-topic, {text}; empty = none. Takes effect after a restart. |
| **Seconds idle = away** | No keyboard or mouse input for this long (0 = always send). Takes effect after a restart. |

## Models and speech

The speech engine and the language models

| Setting | What it does |
|---|---|
| **Speech engine** | Only the selected one is loaded. Qwen3 / Fun-ASR need PyTorch with CUDA and their package; without them Whisper is used. Choices: Qwen3-ASR (GPU; best on mixed languages) / Fun-ASR-Nano (GPU) / Whisper large-v3-turbo (English, fastest) / Fun-ASR-Nano (CPU) / SenseVoice (CPU, fastest). Takes effect after a restart. |
| **Speech model** | Usually leave as is: Whisper uses large-v3-turbo, the others their own default. Takes effect after a restart. |
| **Recognition hotwords** | Names, companies, terms, to recognise them. |
| **Load the speech model at start** | The first words are faster; it takes memory until it is unloaded (next setting). Takes effect after a restart. |
| **Unload the speech model after** | When nobody has spoken for this long, the speech model leaves memory (several GB with a GPU model). It loads again as soon as you hold the talk or dictation key; what you say meanwhile is recorded, and recognised once it is ready. Choices: 10 minutes / 30 minutes / 2 hours / Never. |
| **Fast model: provider** | Cleans up dictation and rewrites a selection; claude_code = your own Claude subscription. Choices: anthropic / claude_code / deepseek / gemini / groq / ollama / openai / openrouter. |
| **Fast model: name** | e.g. claude-haiku-5-5. |
| **AI cleanup cost cap (USD)** | With API billing: once dictation cleanup has cost this much since AirVibe started, the words are typed as heard without a model; a restart of AirVibe resets it. |

## Advanced

Rarely needed

| Setting | What it does |
|---|---|
| **Who runs the sessions** | airvibe = AirVibe starts Claude Code itself; orca = sessions are Orca chats and bots, AirVibe is the voice layer. Choices: AirVibe / Orca. Takes effect after a restart. |
| **Orca Hub bot** | With Orca: the bot that takes commands naming no session. Takes effect after a restart. |
| **Agent of a new Orca chat** | With Orca: claude, codex, antigravity, dsh or another agent id Orca knows. Takes effect after a restart. |
| **Path to orca.exe** | Empty = found on its own. Takes effect after a restart. |
| **Seconds between checks for a waiting chat** | With Orca (0 = never). Takes effect after a restart. |
| **Agent for new sessions** | Empty = Claude Code; the name of an ACP agent (codex, gemini...) runs every new session on it, session 0 too. |
| **Other agents (ACP)** | One per line: name = the command that starts it over ACP, e.g. dsh = dsh --profile acp. The name is what you set as the agent and say in commands. Takes effect after a restart. |
| **Agent when the plan runs low** | At the warning level the work moves to this ACP agent; empty = off. |
| **An ACP agent asks permission** | Refuse and ask you, or allow once. Choices: Ask me / Allow once. |
| **Gemini CLI model** | A Flash model keeps a free API key within its daily quota; empty = Gemini CLI's own choice. |
| **Usage warning level** | Plan usage at which you are told once (0–1, 0 = never). |
| **Usage level for one task at a time** | From here session 0 hands out one task at a time (0 = off). |
| **Usage level to stop** | From here no new work is handed out (0 = off). |
| **Longest listen** | Safety stop of hold-to-talk (seconds). |
| **Silence that ends a command** | Seconds of silence after you started speaking. |
| **Learning: seconds before reading again** | Time for you to correct the text. Takes effect after a restart. |
| **Learning: corrections needed** | A correction is kept once you made it this many times. Takes effect after a restart. |
| **Vocabulary file** | Where learned words live; empty = vocabulary.json in the data folder. Takes effect after a restart. |

## Hotkeys

A change works at once; the keys below are fixed

| Setting | What it does |
|---|---|
| **Screenshot key** | Same as the 📷 button on the overlay: the screen under the mouse goes with the next command. A combination such as Ctrl+F12; the app takes this key for itself, so not F12 alone (Chrome DevTools); empty = off. |
| **Hold-to-talk key** | Hold this key alone to say a command (Vibe), let go to send it. One key name: shift_r, f14, pause...; empty = off. |
| **Hold-to-dictate key** | Hold and talk; on release the text is typed at the cursor. One key name, e.g. alt_r, f13; empty = no dictation key. |
| **Verbatim dictation key** | Dictation with this key is typed as heard, no AI clean-up (needs a dictation key); empty = off. |
| **One-key screenshot (the key is not taken)** | One key name, e.g. pause, scroll_lock, f13. The press still reaches the app in front, so f12 also opens Chrome DevTools; usually leave it empty and use the screenshot key above. |
