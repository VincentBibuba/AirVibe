# Changelog

Notable changes of AirVibe, newest first, in the form of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## 0.1.2

Repairs only. **You have 0.1.1 or 0.1.0 and want to remove it together with its data? Install 0.1.2 over it first**
(see the first point).

- Uninstalling "with the data" no longer deletes your own `*.log`, `*.log.1` and `vibe_*.json` files that lie directly in
  AirVibe's data folder, a `server.log` or `vibe_plan.json` for example. Up to 0.1.1 it deleted every file with such a
  name there. AirVibe uses a folder of its own, so this concerns only files put into it afterwards. An uninstall that
  keeps the data was never affected. What lies in the folders AirVibe makes there (`models`, `cache`, `sessions` and
  the others) still goes with them.
- When you answer an agent's question and give it more work in the same breath, it gets your answer. Before, it could get
  the new work as if that were the answer.
- A long text (over 4096 characters) selected in a classic Windows edit field is rewritten whole. Before, only its first
  part was read and all of it replaced. An emoji before the selection no longer shifts what is read.
- Japanese dictated with SenseVoice, the model for computers without a graphics card, is typed without spaces between the
  words.
- A question that contains a web address or a file pattern such as `logs/*.log` arrives whole on the overlay and in the
  voice. Before, the address and the stars were missing.
- What an agent is doing, and the note that a sentence was not taken as a command, stay in sight above a long reply. The
  line of a task that could not run says why, without the words meant for the agent that hands out the work.

## 0.1.1

- A question AirVibe asks you before it hands the work out is shown like any other: the ❓ line, the sound and "Needs
  you". Before, it was only in the text of the reply, under "Done".
- An answer without the task's number ("the third option") reaches the agent that asked. Before, it could wait for ever
  behind that agent's own question. The task also keeps its name on the overlay after a short answer.
- A result is no longer lost, or told late, when the session that hands out the work fails at that moment.
- Dictation: a sentence said again a moment later is written down. Before, it could disappear.
- Dictation: Escape pressed just as a rewrite of selected text is ready stops it.
- The question of an agent no longer covers the input box when the overlay is at its full height: what is above it gets
  smaller and scrolls. What a finished agent reports takes two lines, without its raw marker; click it for all of it.
- The speech model leaves memory when nobody has spoken for 30 minutes, and loads again as soon as you hold a key and
  speak; what you say meanwhile is recorded, and recognised once it is ready. The time is in the settings, under Models
  and speech: 10 minutes, 30 minutes, 2 hours, never. Before, it stayed loaded as long as AirVibe ran, also with "Load
  the speech model at start" off.
- The line of a session keeps text such as `<id>` and `a -> b` whole, and a question is shown without leftover `**`; a
  question that an agent wrote in bold is recognised too.
- Dictation: text selected in a classic Windows edit field (the old Notepad, many dialogs) is rewritten as you say.
  Before, the instruction itself was typed over it.
- The first set-up shows its warnings about the keys also when a running program has a Chinese or Japanese name.
- `airvibe selftest` no longer says "still loading the speech model" after the model is loaded.
- The manuals say what the permission mode `manual` does with Claude Code: a refused step is shown, and you cannot allow
  it by voice yet.

## 0.1.0

The first release: a setup program for Windows 10/11. It is not signed; there is no macOS app in it.

- First public preview: local speech recognition (Qwen3-ASR, Fun-ASR-Nano, SenseVoice, Whisper) picked by the
  computer, dictation into any window, voice commands to Claude Code, Codex, Gemini CLI, Antigravity, Orca and
  T3 Code, the overlay, the console and the settings window in English, Chinese and Japanese.
- Install by asking your AI ([INSTALL_FOR_AI.md](INSTALL_FOR_AI.md)); `install.ps1` / `install.sh` with a JSON
  result line; `uninstall.ps1` / `uninstall.sh`.
- `airvibe config` reads and changes every setting from a terminal; a generated settings reference and an agent
  manual ([AGENT_GUIDE.md](AGENT_GUIDE.md)); the AirVibe skill for Claude Code, Codex and Gemini CLI.
