# Privacy

**English** · [简体中文](PRIVACY.zh-CN.md) · [日本語](PRIVACY.ja.md)

AirVibe runs on your computer. There is no AirVibe server, account or telemetry.

## Stays on your machine

- **Audio.** The microphone is recorded only while you hold a key (or with the always-on mic switched on) and
  is transcribed by a local model. Audio is not kept unless you set `keep_audio = true` in `[vibe]` (then each
  command's audio and text go to `<data folder>\vibe_audio`).
- **The keyboard hook.** To notice your talk and dictation keys, AirVibe watches the keyboard while it runs (a
  system-wide key hook on Windows, the Accessibility permission on a Mac). It reacts only to the keys you set;
  it does not record or store other keys.
- **What you dictated.** `dictation_log.jsonl` in the data folder: what was heard, what was typed, the app and
  window title, for every dictation, with no size limit. Not the text around the cursor. Clear it with
  **`airvibe config clear-dictation-log`**, or delete the file.
- **Learned words.** `vocabulary.json`: pairs like "绘画 -> 会话", nothing else.
- **Sessions.** `vibe_sessions.json`, `vibe_state.json`: which agent sessions ran, their first command, so
  they can continue after a restart. File backups for "undo" in `<data folder>\undo`.
- **Your agents' transcripts.** The agents keep their own records of each session where they always do (Claude
  Code in `~/.claude/projects`, Codex in `~/.codex/sessions`, and so on); AirVibe reads Claude Code's to continue
  a session and does not copy them. Delete them in the agent's own way.
- **The engine's API** listens on 127.0.0.1 only and needs a per-install token (`api-token`).

The data folder is `%LOCALAPPDATA%\AirVibe` (Windows), `~/Library/Application Support/AirVibe`
(macOS) unless you set `AIRVIBE_DATA`; `airvibe config path` prints it. Delete it to remove everything
([uninstall](docs/en/setup.md#update-and-remove)).

## Leaves your machine, and to whom

| What | Goes to | When |
|---|---|---|
| Your spoken commands (as text) and screenshots you attach | the coding agent you use (Anthropic via Claude Code, OpenAI via Codex, Google via Gemini or Antigravity, or whatever runs inside Orca / T3 Code) | when you give a command |
| The dictated text, the app and window title, up to 600 characters before and 200 after the cursor (and any selected text), your hotwords | the clean-up model in `[[roles.fast]]` (your Claude Code plan, or the API whose key you set) | each dictation, unless clean-up is off or "Verbatim" is on |
| Selected text and your instruction | the same model | when you rewrite a selection by voice |
| What is read aloud: an agent's reply in conversation mode, and with voice announcements on the digests, questions and confirmations | Microsoft's online voice service, through edge-tts | only while one of the two is on (both are off by default); `talk_tts = "windows"` never goes online, and offline the Windows voices read instead |
| Model downloads | Hugging Face (or the mirror you set) | once, at setup |

**The text around the cursor** is read through Windows UI Automation and never from password fields. Terminals
and fields that cannot be read are dictated into without context. The text near the cursor can still hold
something secret (an API key in an open `.env` file, a token in a terminal): switch **Verbatim** on, or
`airvibe config set vibe.dictate_context false`, before dictating next to secrets.

**edge-tts** is a community package that uses the endpoint of Microsoft Edge's read-aloud feature. It is not an
official, documented Microsoft API: it may change or stop working, and its use is governed by Microsoft's terms,
not by a contract with you. Choose the Windows voices (`talk_tts = "windows"`, or Settings > Voice and sounds) to
keep read-aloud text on your computer.

## Your agents' own terms

Each agent provider has its own data policy (for example, free tiers of some APIs may use prompts to improve
their models). AirVibe does not change what you agreed to with them.
