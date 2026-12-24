"""Find what would break AirVibe before it is needed: checked once when the engine starts.

Each problem is a code plus details, so the overlay can say it in the user's language:
  no_mic, low_disk(free_gb), stt_failed(error), no_claude, claude_broken(error),
  no_key(env).
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .childenv import child_env

log = logging.getLogger(__name__)


def check_audio() -> list[dict]:
    if sys.platform != "win32":
        return []
    from .audio.capture import default_mic

    problems = []
    try:
        mic = default_mic()
        if mic.channels < 1:
            problems.append({"code": "no_mic"})
    except Exception as e:  # noqa: BLE001 - no default input device, driver error
        problems.append({"code": "no_mic", "error": str(e)[:120]})
    return problems


def check_disk(data_dir: Path, min_free_gb: float = 2.0) -> list[dict]:
    try:
        free = shutil.disk_usage(data_dir).free / 1e9
    except OSError:
        return []
    return [{"code": "low_disk", "free_gb": round(free, 1)}] if free < min_free_gb else []


def check_models(cfg) -> list[dict]:
    """Model providers the config uses: the Claude Code CLI must run; API providers need their key variable."""
    from .llm.providers import _find_claude_exe
    from .llm.router import PRESETS

    problems = []
    seen = set()
    for targets in cfg.roles.values():
        for t in targets:
            if t.provider == "claude_code" and "claude" not in seen:
                seen.add("claude")
                exe = _find_claude_exe() or shutil.which("claude")
                if not exe:
                    problems.append({"code": "no_claude"})
                    continue
                try:
                    r = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=20, check=False,
                                       env=child_env())
                    if r.returncode != 0:
                        problems.append({"code": "claude_broken", "error": (r.stderr or r.stdout)[:120]})
                except (OSError, subprocess.TimeoutExpired) as e:
                    problems.append({"code": "claude_broken", "error": str(e)[:120]})
            else:
                env = t.api_key_env or (PRESETS.get(t.provider) or (None, None, None))[2]
                if env and env not in seen:
                    seen.add(env)
                    if not os.environ.get(env):
                        problems.append({"code": "no_key", "env": env})
    return problems


def check_stt(engine, timeout_s: float = 240) -> list[dict]:
    """The speech model loads (it does so in the background from the engine's start). With ``preload_stt`` off, or
    ``AIRVIBE_NO_PRELOAD``, nobody asked for it yet, and the check does not load it either (D107)."""
    if engine is None or not hasattr(engine, "get") or not getattr(engine, "started", True):
        return []
    try:
        engine.get(timeout=timeout_s)
    except Exception as e:  # noqa: BLE001
        return [{"code": "stt_failed", "error": str(e)[:160]}]
    return []


def run(cfg, engine) -> list[dict]:
    problems = check_disk(cfg.data_dir) + check_audio() + check_models(cfg) + check_stt(engine)
    if problems:
        log.warning("preflight problems: %s", problems)
    return problems
