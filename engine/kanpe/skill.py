"""The AirVibe agent skill (``skills/kanpe/SKILL.md`` in the repository) for the user's coding agents.

An Agent Skill tells an agent when and how to check, tune, fix or change AirVibe. ``airvibe setup`` installs it
for the agents that read skills, ``airvibe skill uninstall`` (and the uninstall scripts) removes it, and
``airvibe doctor`` says whether it is installed and current:

* Claude Code: ``~/.claude/skills/kanpe/``
* Codex (and Gemini CLI, which reads the same folder): ``~/.agents/skills/kanpe/``

Agents without skills (GitHub Copilot, Cursor, Orca, T3 Code...) read AGENTS.md, which points to AGENT_GUIDE.md.
A copy is ours when it holds the marker file; another skill of the same name is never touched.
"""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path

NAME = "airvibe"
MARKER = ".installed-by-airvibe"


@dataclass
class Target:
    agent: str  # who reads it
    root: Path  # the agent's skills folder
    found: bool  # the agent is installed (its home folder exists, or it is on PATH)

    @property
    def path(self) -> Path:
        return self.root / NAME


def source(root: Path | None = None) -> Path | None:
    """``skills/kanpe`` of this repository (the public build has it at the root), or None."""
    root = root or Path(__file__).resolve().parents[2]
    d = root / "skills" / NAME
    return d if (d / "SKILL.md").is_file() else None


def targets(home: Path | None = None, which=shutil.which) -> list[Target]:
    home = Path(home) if home else Path.home()
    claude = (home / ".claude").is_dir() or bool(which("claude"))
    agents = any((home / d).is_dir() for d in (".codex", ".gemini", ".agents")) or any(
        which(x) for x in ("codex", "gemini"))
    return [Target("claude", home / ".claude" / "skills", claude),
            Target("codex, gemini", home / ".agents" / "skills", agents)]


def _digest(d: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p for p in d.rglob("*") if p.is_file() and p.name != MARKER):
        h.update(f.relative_to(d).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def state(t: Target, src: Path | None) -> str:
    """``missing`` | ``current`` | ``outdated`` | ``foreign`` (a skill named airvibe that we did not install)."""
    if not (t.path / "SKILL.md").exists():
        return "missing"
    if not (t.path / MARKER).exists():
        return "foreign"
    if src is None:
        return "current"
    return "current" if _digest(t.path) == _digest(src) else "outdated"


def install(home: Path | None = None, src: Path | None = None, which=shutil.which, force_all: bool = False) -> list[str]:
    """Copy the skill for every agent found (``force_all``: for all of them); one line per agent."""
    src = src or source()
    if src is None:
        return ["Agent skill: not part of this build"]
    lines = []
    for t in targets(home, which):
        if not (t.found or force_all):
            continue
        s = state(t, src)
        if s == "foreign":
            lines.append(f"Agent skill for {t.agent}: {t.path} is another skill named airvibe; left as it is")
            continue
        if s == "current":
            lines.append(f"Agent skill for {t.agent}: up to date ({t.path})")
            continue
        if t.path.exists():
            shutil.rmtree(t.path)
        shutil.copytree(src, t.path, ignore=shutil.ignore_patterns("__pycache__", MARKER))
        (t.path / MARKER).write_text(str(src) + "\n", encoding="utf-8")
        lines.append(f"Agent skill for {t.agent}: {'updated' if s == 'outdated' else 'installed'} in {t.path}")
    if not lines:
        lines.append("Agent skill: no agent that reads skills found (AGENTS.md points other agents to AGENT_GUIDE.md)")
    return lines


def uninstall(home: Path | None = None) -> list[str]:
    lines = []
    for t in targets(home, which=lambda _x: None):
        if (t.path / MARKER).exists():
            shutil.rmtree(t.path)
            lines.append(f"Agent skill for {t.agent}: removed {t.path}")
    return lines or ["Agent skill: none installed by AirVibe"]


def status(home: Path | None = None, src: Path | None = None, which=shutil.which) -> list[dict]:
    src = src or source()
    return [{"agent": t.agent, "path": str(t.path), "agent_found": t.found, "state": state(t, src)}
            for t in targets(home, which)]


def add_parser(sub) -> None:
    sp = sub.add_parser("skill", help="the AirVibe skill for your coding agents (Claude Code, Codex, Gemini CLI)")
    ss = sp.add_subparsers(dest="action", required=True)
    p = ss.add_parser("install", help="install or update it for the agents found")
    p.add_argument("--all", action="store_true", help="also for agents that are not installed")
    ss.add_parser("uninstall", help="remove the copies AirVibe installed")
    p = ss.add_parser("status", help="where it is installed and whether it is current")
    p.add_argument("--json", action="store_true")


def main(args) -> int:
    import json

    if args.action == "install":
        print("\n".join(install(force_all=args.all)))
    elif args.action == "uninstall":
        print("\n".join(uninstall()))
    else:
        rows = status()
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=1))
        else:
            for r in rows:
                print(f"{r['agent']}: {r['state']} ({r['path']}){'' if r['agent_found'] else ', agent not found'}")
    return 0
