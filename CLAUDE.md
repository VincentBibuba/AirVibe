# Instructions for AI agents

**Asked to install AirVibe?** Read [INSTALL_FOR_AI.md](INSTALL_FOR_AI.md). In short: ask the user the questions
of its step 4 in one message, then on Windows download the installer from the latest release, run it silently
(`AirVibe-Setup-<v>.exe /S /SETUP ...`) and read `<data folder>/install-result.json`. On macOS and Linux install from
source: `install.sh` with `--yes --dry-run` first; the last line of the output is `AIRVIBE_INSTALL_RESULT {json}`.

**Anything after the install** (check it, change a setting, fix a problem, change the code): read
[AGENT_GUIDE.md](AGENT_GUIDE.md). It maps the tool (engine, app, data folder, port, API and its token header)
and links the settings reference, `airvibe config` recipes, troubleshooting and the module map in
[docs/agent/](docs/agent/). Agents that load skills get the same as `skills/airvibe/SKILL.md`.

Always: ask the user before anything that costs money, signs in or needs administrator rights; never put an
API key into the chat, a command you show or a file; never send real key presses, clicks or recordings to test
(use `airvibe selftest`); do not restart the user's running AirVibe unless they ask.
