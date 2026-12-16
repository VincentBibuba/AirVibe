"""Undo a vibe session's last step by voice ("撤销上一步", "1号，撤销", "undo").

Claude Code keeps no file history for ``claude -p`` sessions, and the work folder may not be a git
repository (or may be a cloud-synced folder where snapshotting everything would download it all). So
AirVibe starts its sessions with a PreToolUse hook: before Edit / Write / MultiEdit / NotebookEdit touches
a file, the file is copied aside (or noted as new). Undo puts back exactly the files the last turn
changed and deletes the ones it created; nothing else is read or written. Changes made through shell
commands are not covered, and the user is told so.

The hook runs as ``python -m airvibe.undo <undo dir>`` with Claude Code's hook JSON on stdin.
"""

from __future__ import annotations

import json
import shutil
import sys
import time
import uuid
from pathlib import Path

EDIT_TOOLS = "Edit|Write|MultiEdit|NotebookEdit"


def hook_settings(undo_dir: Path, python: str | None = None) -> str:
    """The --settings JSON that adds the backup hook to a Claude Code session."""
    exe = (python or sys.executable).replace("\\", "/")
    cmd = f'"{exe}" -m airvibe.undo "{str(undo_dir).replace(chr(92), "/")}"'
    return json.dumps({"hooks": {"PreToolUse": [{"matcher": EDIT_TOOLS, "hooks": [{"type": "command", "command": cmd}]}]}})


def _target(tool_input: dict, cwd: str) -> Path | None:
    raw = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not raw:
        return None
    p = Path(raw)
    return p if p.is_absolute() else Path(cwd or ".") / p


def record(undo_dir: Path, event: dict, now: float | None = None) -> None:
    """Called by the hook before an edit: keep the file's current content (or note that it is new)."""
    sid = str(event.get("session_id") or "")
    target = _target(event.get("tool_input") or {}, event.get("cwd", ""))
    if not sid or not target or any(c in sid for c in "/\\."):
        return
    folder = undo_dir / sid
    folder.mkdir(parents=True, exist_ok=True)
    ts = now if now is not None else time.time()
    backup = None
    if target.is_file():
        # unique even for edits in the same clock tick (Windows' clock is coarse): a shared name would let the
        # second backup overwrite the first, and undo would bring back the wrong version
        backup = f"{time.time_ns()}_{uuid.uuid4().hex[:8]}_{target.name}"
        shutil.copy2(target, folder / backup)
    with (folder / "manifest.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": ts, "path": str(target), "backup": backup}, ensure_ascii=False) + "\n")


def _entries(undo_dir: Path, sid: str) -> list[dict]:
    path = undo_dir / sid / "manifest.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def last_change(undo_dir: Path, sid: str, since: float) -> float:
    """Time of the session's latest recorded edit at or after ``since`` (0 if none)."""
    return max((e["ts"] for e in _entries(undo_dir, sid) if e["ts"] >= since), default=0.0)


def restore(undo_dir: Path, sid: str, since: float) -> list[tuple[str, str]]:
    """Put back every file the session changed since ``since``: [(path, "restored" | "removed")]. The
    earliest copy of each file wins (its state before the turn). Undone entries leave the manifest."""
    entries = _entries(undo_dir, sid)
    turn = [e for e in entries if e["ts"] >= since]
    first: dict[str, dict] = {}
    for e in turn:
        first.setdefault(e["path"], e)
    done = []
    for path, e in first.items():
        target = Path(path)
        if e["backup"]:
            src = undo_dir / sid / e["backup"]
            if src.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, target)
                done.append((path, "restored"))
        elif target.exists():
            target.unlink()
            done.append((path, "removed"))
    keep = [e for e in entries if e["ts"] < since]
    manifest = undo_dir / sid / "manifest.jsonl"
    if manifest.exists():
        manifest.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in keep), encoding="utf-8")
    return done


def main() -> int:
    if len(sys.argv) < 2:
        return 0
    try:
        record(Path(sys.argv[1]), json.loads(sys.stdin.read() or "{}"))
    except (OSError, ValueError) as e:  # never block the edit because the backup failed (exit 0 either way)
        print(f"airvibe undo: backup failed: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
