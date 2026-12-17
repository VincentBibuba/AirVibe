"""Review and merge what a parallel vibe session changed in its own git worktree.

Sessions 2+ work in a worktree of their own (``claude --worktree vibe-N``; for an ACP agent ``ensure`` makes
the same one), so their edits never collide with session 1's. This finds that worktree, shows its changes
against the branch the main checkout is on (committed and not yet committed, plus new files), and merges them
on request: uncommitted work in the worktree is committed first, then ``git merge --no-ff`` runs in the main
checkout. It refuses when the main checkout has uncommitted changes of its own, and a conflicting merge is
aborted, leaving everything as it was, with the conflicting files listed.
"""

from __future__ import annotations

import logging
import subprocess
import threading
from pathlib import Path

log = logging.getLogger(__name__)
MAX_PATCH = 200_000
ADD_TIMEOUT_S = 600  # checking out a large repository
HOME = ".claude/worktrees"  # where Claude Code keeps them, below the repository's root
_adding = threading.Lock()  # two sessions starting together


def _git(cwd: str | Path, *args: str, check: bool = False, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, check=check)


def find(repo: str | Path, name: str) -> tuple[Path, str] | None:
    """(worktree path, branch) of the worktree called ``name``; None when there is none."""
    r = _git(repo, "worktree", "list", "--porcelain")
    if r.returncode:
        return None
    path, branch = None, ""
    for line in r.stdout.splitlines() + [""]:
        if line.startswith("worktree "):
            path, branch = Path(line[9:]), ""
        elif line.startswith("branch "):
            branch = line[7:].removeprefix("refs/heads/")
        elif not line and path is not None:
            if path.name == name or branch == name or branch.endswith(("/" + name, "-" + name)):
                return path, branch
            path = None
    return None


def ensure(project: str | Path, name: str) -> Path | None:
    """The folder to work in for the session called ``name``: ``project`` as seen in that session's worktree, which is
    made on first use where Claude Code makes it, from the commit the main checkout is on. None when git cannot make
    one (no commit yet, no git): the session then works in the project folder."""
    try:
        with _adding:
            top = Path(_git(project, "rev-parse", "--show-toplevel", check=True).stdout.strip())
            found = find(top, name)
            if found and found[0].is_dir():
                path = found[0]
            else:
                path, branch = top / HOME / name, f"worktree-{name}"
                _git(top, "rev-parse", "--verify", "HEAD", check=True)  # without a commit git makes an empty folder
                _ignore(top)
                known = not _git(top, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").returncode
                again = ["-f", "-f"] if found else []  # git knows it, but its folder was deleted by hand
                _git(top, "worktree", "add", *again, *([str(path), branch] if known else ["-b", branch, str(path)]),
                     check=True, timeout=ADD_TIMEOUT_S)
        sub = path / Path(project).resolve().relative_to(top.resolve())
        return sub if sub.is_dir() else path
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        log.warning("no worktree %s for %s: %s", name, project, (getattr(exc, "stderr", "") or str(exc)).strip()[:300])
        return None


def _ignore(top: Path) -> None:
    """Keep the worktrees out of the main checkout's ``git add -A`` (.git/info/exclude, never a tracked file)."""
    if _git(top, "check-ignore", "-q", f"{HOME}/x").returncode == 1:
        exclude = top / _git(top, "rev-parse", "--git-path", "info/exclude").stdout.strip()
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with exclude.open("a", encoding="utf-8", newline="\n") as f:
            f.write(f"\n/{HOME}/\n")


def base_branch(repo: str | Path) -> str:
    return _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() or "HEAD"


def diff(repo: str | Path, name: str) -> dict:
    """What the worktree changed: files with +/- counts and the patch (committed since it branched off,
    uncommitted, and new files)."""
    found = find(repo, name)
    if not found:
        return {"found": False}
    wt, branch = found
    base = base_branch(repo)
    fork = _git(repo, "merge-base", base, branch).stdout.strip() or base
    # everything the worktree holds now against where it branched off: commits and uncommitted edits
    _git(wt, "add", "-A", "--intent-to-add")  # new files show up in the diff (nothing is staged for real)
    stat = _git(wt, "diff", "--numstat", fork).stdout
    patch = _git(wt, "diff", fork).stdout
    files = []
    for line in stat.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            files.append({"path": parts[2], "added": None if parts[0] == "-" else int(parts[0]),
                          "removed": None if parts[1] == "-" else int(parts[1])})
    dirty = bool(_git(wt, "status", "--porcelain").stdout.strip())
    return {"found": True, "path": str(wt), "branch": branch, "base": base, "files": files, "uncommitted": dirty,
            "patch": patch[:MAX_PATCH], "truncated": len(patch) > MAX_PATCH}


def merge(repo: str | Path, name: str, message: str = "") -> dict:
    found = find(repo, name)
    if not found:
        return {"ok": False, "error": "no such worktree"}
    wt, branch = found
    if _git(repo, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        return {"ok": False, "error": "the main checkout has uncommitted changes: commit or stash them first"}
    if _git(wt, "status", "--porcelain").stdout.strip():
        _git(wt, "add", "-A")
        c = _git(wt, "commit", "-m", message or f"{name}: work from the vibe session")
        if c.returncode:
            return {"ok": False, "error": "could not commit the worktree: " + (c.stderr or c.stdout).strip()[:300]}
    base = base_branch(repo)
    m = _git(repo, "merge", "--no-ff", "-m", f"Merge {branch}" + (f": {message}" if message else ""), branch)
    if m.returncode:
        conflicts = _git(repo, "diff", "--name-only", "--diff-filter=U").stdout.split()
        _git(repo, "merge", "--abort")
        return {"ok": False, "error": "merge conflict, nothing changed", "conflicts": conflicts}
    return {"ok": True, "branch": branch, "into": base, "commit": _git(repo, "rev-parse", "--short", "HEAD").stdout.strip()}
