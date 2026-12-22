"""The environment of the programs AirVibe starts (the ``claude`` CLI, ``orca``, ACP agents).

AirVibe may be started from a shell inside a Claude Code session or an Orca agent (a restart by hand, a test).
That shell carries the session's identity: ``ORCA_AGENT_SESSION_ID`` and the other ``ORCA_*`` variables make
the ``orca`` CLI act as that agent (``--from airvibe`` was refused as "a different caller"), and ``CLAUDECODE``,
``CLAUDE_CODE_*`` and ``CLAUDE_PID`` make a ``claude`` process think it is a child of that session. Every
program AirVibe starts gets the environment without them, so AirVibe behaves the same whoever launched it.

A few ``CLAUDE_CODE_*`` variables are user settings rather than a session's identity (where Git Bash is, which
cloud the CLI uses, a long-lived login token); they are kept.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping

STRIP_PREFIXES = ("ORCA_", "CLAUDE_CODE_")
STRIP_NAMES = frozenset({"CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT", "CLAUDE_AGENT_SDK_VERSION"})
KEEP = frozenset({
    "CLAUDE_CODE_GIT_BASH_PATH",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
    "CLAUDE_CODE_OAUTH_TOKEN",
})


def how_to_set(name: str, value: str = "<key>") -> str:
    """The one line that sets a variable for the user for good, as this system does it."""
    if sys.platform == "win32":
        return f"setx {name} {value}"
    return f"echo 'export {name}={value}' >> {'~/.zshrc' if sys.platform == 'darwin' else '~/.profile'}"


def inherited(name: str) -> bool:
    """True for a variable that belongs to the session AirVibe was started from (dropped for children)."""
    key = name.upper()
    if key in KEEP:
        return False
    return key in STRIP_NAMES or key.startswith(STRIP_PREFIXES)


def child_env(base: Mapping[str, str] | None = None, **extra: str) -> dict[str, str]:
    """``base`` (default: this process's environment) without the launcher's session variables, plus ``extra``."""
    env = {k: v for k, v in (os.environ if base is None else base).items() if not inherited(k)}
    env.update(extra)
    return env
