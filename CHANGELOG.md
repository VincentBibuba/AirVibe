# Changelog

Notable changes of AirVibe, newest first, in the form of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## 0.1.0

The first release: a setup program for Windows 10/11. It is not signed; there is no macOS app in it.

- First public preview: local speech recognition (Qwen3-ASR, Fun-ASR-Nano, SenseVoice, Whisper) picked by the
  computer, dictation into any window, voice commands to Claude Code, Codex, Gemini CLI, Antigravity, Orca and
  T3 Code, the overlay, the console and the settings window in English, Chinese and Japanese.
- Install by asking your AI ([INSTALL_FOR_AI.md](INSTALL_FOR_AI.md)); `install.ps1` / `install.sh` with a JSON
  result line; `uninstall.ps1` / `uninstall.sh`.
- `airvibe config` reads and changes every setting from a terminal; a generated settings reference and an agent
  manual ([AGENT_GUIDE.md](AGENT_GUIDE.md)); the AirVibe skill for Claude Code, Codex and Gemini CLI.
