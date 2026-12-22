# GitHub Copilot instructions for AirVibe

If the user asks you to install or set up AirVibe, follow [INSTALL_FOR_AI.md](../INSTALL_FOR_AI.md) at the
repository root: one round of questions, then on Windows the latest release's installer, silently (`/S /SETUP`), and its
`install-result.json`; on macOS and Linux its steps 1 to 9 from source.

For anything after the install (checking it, changing a setting with `airvibe config`, fixing a problem, changing
the code), read [AGENT_GUIDE.md](../AGENT_GUIDE.md) and the pages it links in [docs/agent/](../docs/agent/).

Ask before anything that costs money, signs in or needs administrator rights; never put an API key into the
chat or a file; never send real key presses or clicks to test.
