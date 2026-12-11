"""Every vibe session AirVibe started, to find and continue later.

Claude Code keeps each conversation in ``~/.claude/projects/<dir>/<session id>.jsonl``; since late 2026 the
VS Code extension no longer lists sessions started with ``claude -p`` (all of AirVibe's). So AirVibe keeps its
own list (session id, which number it was, its task) and can reopen one in a terminal with
``claude --resume <id>`` from the directory the conversation ran in.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .childenv import child_env
from .vibe_hub import task_label

log = logging.getLogger(__name__)
MAX_KEPT = 500


def claude_projects_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def find_transcript(session_id: str, root: Path | None = None) -> Path | None:
    root = root or claude_projects_dir()
    if not session_id or not root.exists() or any(c in session_id for c in "/\\."):
        return None
    hits = list(root.glob(f"*/{session_id}.jsonl"))
    return max(hits, key=lambda p: p.stat().st_mtime) if hits else None


def transcript_cwd(path: Path) -> str:
    """The directory the conversation ran in (a worktree for sessions 2+), from its first lines."""
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for _, line in zip(range(80), f, strict=False):
                if '"cwd"' in line:
                    try:
                        cwd = json.loads(line).get("cwd")
                    except ValueError:
                        continue
                    if cwd:
                        return cwd
    except OSError:
        pass
    return ""


class SessionLog:
    def __init__(self, path: Path, projects: Path | None = None) -> None:
        self.path = path
        self.projects = projects
        self.items: dict[str, dict] = {}
        self._by_agent: dict[int, str] = {}  # session number -> its current Claude Code session id
        self._pending: dict[int, str] = {}  # the first command comes before Claude Code says the session id
        try:
            self.items = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.items = {}

    def note(self, ev: dict) -> None:
        """Feed it the hub's events; it keeps what it needs."""
        t, n = ev.get("type"), ev.get("agent")
        if t == "vibe_session" and ev.get("id") and n is not None:
            sid = ev["id"]
            self._by_agent[n] = sid
            rec = self.items.setdefault(sid, {"id": sid, "agent": n, "started": round(time.time()), "task": ""})
            rec.update(agent=n, cwd=ev.get("cwd", rec.get("cwd", "")))
            if n in self._pending:
                self._name(rec, self._pending.pop(n))
            self._save()
        elif t == "vibe_user" and n is not None:
            text = ev.get("text", "")
            if text.startswith("[report from"):
                return
            if n not in self._by_agent:
                self._pending.setdefault(n, text)
                return
            if self._name(self.items.get(self._by_agent[n]), text):
                self._save()

    @staticmethod
    def _name(rec: dict | None, text: str) -> bool:
        """The first real command names the conversation ("好了，继续" does not)."""
        label = task_label(text, 40)
        if rec is None or (rec.get("task") and (len(label) < 8 or rec.get("task_fixed"))):
            return False
        rec["task"] = label
        rec["task_fixed"] = len(label) >= 8
        return True

    def _save(self) -> None:
        if len(self.items) > MAX_KEPT:
            for sid in sorted(self.items, key=lambda s: self.items[s].get("started", 0))[: len(self.items) - MAX_KEPT]:
                self.items.pop(sid, None)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.items, ensure_ascii=False, indent=0), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            log.warning("could not save %s", self.path, exc_info=True)

    def listing(self, live: set[str] | frozenset[str] = frozenset()) -> list[dict]:
        """Newest activity first; each with the transcript's directory, last activity and whether AirVibe
        still has it open (then it must not be resumed elsewhere: two writers would fork it)."""
        out = []
        for rec in self.items.values():
            tp = find_transcript(rec["id"], self.projects)
            last = tp.stat().st_mtime if tp else rec.get("started", 0)
            out.append({**rec, "cwd": (transcript_cwd(tp) if tp else "") or rec.get("cwd", ""),
                        "last": round(last), "exists": tp is not None, "live": rec["id"] in live})
        return sorted(out, key=lambda r: r["last"], reverse=True)


def resume_command(session_id: str, cwd: str, claude: str | None = None) -> list[str]:
    """A terminal window running ``claude --resume <id>`` in ``cwd`` (Windows Terminal when present)."""
    exe = claude or shutil.which("claude") or "claude"
    if sys.platform == "win32":
        if shutil.which("wt.exe"):
            return ["wt.exe", "-d", cwd, exe, "--resume", session_id]
        return ["cmd.exe", "/c", "start", "Claude Code", "/D", cwd, "cmd.exe", "/k", exe, "--resume", session_id]
    if sys.platform == "darwin":
        script = f'tell application "Terminal" to do script "cd {cwd!r} && claude --resume {session_id}"'
        return ["osascript", "-e", script]
    return ["x-terminal-emulator", "-e", "sh", "-c", f"cd {cwd!r} && claude --resume {session_id}; exec sh"]


def open_resume(session_id: str, cwd: str) -> None:
    """Open the terminal. The engine runs inside its launcher's job object, which ends every child with the
    engine: the terminal breaks away from it, so restarting AirVibe does not close it (Windows Terminal is
    started by the system anyway; this matters for the cmd.exe fallback)."""
    cmd = resume_command(session_id, cwd)
    env = child_env()  # the resumed claude is not a child of the session that started AirVibe
    if sys.platform != "win32":
        subprocess.Popen(cmd, cwd=cwd or None, env=env)
        return
    new_console, breakaway = 0x00000010, 0x01000000
    try:
        subprocess.Popen(cmd, cwd=cwd or None, creationflags=new_console | breakaway, env=env)
    except OSError:  # the job does not allow breaking away
        subprocess.Popen(cmd, cwd=cwd or None, creationflags=new_console, env=env)
