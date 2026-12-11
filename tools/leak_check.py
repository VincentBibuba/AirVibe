"""Leak check: nothing personal or secret goes into this repository.

Two kinds of checks run over every tracked file (or every file under a folder):

* Patterns (``tools/leak_patterns.txt``): personal paths, Tailscale addresses, e-mail addresses, API keys
  and tokens, private keys, phone numbers, and files that never belong in the repo (recordings, API tokens,
  transcripts, logs). Each line is ``name<TAB>regex``; ``file:`` names match paths instead of contents.
* Private terms (``tools/leak_terms.sha256``): words that must never appear, stored as salted hashes so the
  list itself reveals nothing. The salt comes from the ``LEAK_SALT`` environment variable (a CI secret);
  without it this part is skipped and says so.

Usage::

    python tools/leak_check.py [ROOT]          # exit code 1 and one line per hit when something leaks
    python tools/leak_check.py --hash WORD     # the line to add to leak_terms.sha256 (needs LEAK_SALT)

Only the Python standard library is used, so the check runs before anything is installed.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".ruff_cache", ".pytest_cache", "dist", "out"}
SKIP_FILES = {"tools/leak_patterns.txt", "tools/leak_terms.sha256"}
CJK = re.compile(r"[぀-ヿ㐀-鿿豈-﫿]+")
WORD = re.compile(r"[a-z0-9_]+")
MAX_BYTES = 2_000_000


def _hash(salt: str, term: str) -> str:
    return hashlib.sha256(f"{salt}\0{term}".encode()).hexdigest()[:20]


CANARY = "__kanpe_leak_canary__"


def canary_line(salt: str) -> str:
    """First line of leak_terms.sha256: proves the salt in use is the one the list was made with."""
    return f"canary {_hash(salt, CANARY)}"


def salt_matches(salt: str, lines: list[str]) -> bool:
    stored = next((ln.split()[1] for ln in lines if ln.startswith("canary ")), None)
    return stored is None or stored == _hash(salt, CANARY)


def term_line(salt: str, term: str) -> str:
    """The line for leak_terms.sha256: ``cjk <length> <hash>`` or ``word <hash>``."""
    t = term.strip().lower()
    if CJK.fullmatch(t):
        return f"cjk {len(t)} {_hash(salt, t)}"
    if WORD.fullmatch(t):
        return f"word {_hash(salt, t)}"
    raise ValueError(f"a term is one word (a-z, 0-9, _) or one run of CJK characters: {term!r}")


class Terms:
    """Private words, matched as whole words (ASCII) or anywhere inside a CJK run."""

    def __init__(self, salt: str, lines: list[str] = (), plain: list[str] = ()) -> None:
        self.salt = salt
        self.words: set[str] = set()
        self.cjk: dict[int, set[str]] = {}
        for line in list(lines) + [term_line(salt, p) for p in plain if p.strip()]:
            parts = line.split()
            if len(parts) == 2 and parts[0] == "word":
                self.words.add(parts[1])
            elif len(parts) == 3 and parts[0] == "cjk":
                self.cjk.setdefault(int(parts[1]), set()).add(parts[2])

    def __bool__(self) -> bool:
        return bool(self.words or self.cjk)

    def hits(self, text: str) -> int:
        low = text.lower()
        n = 0
        for w in set(WORD.findall(low)):
            if _hash(self.salt, w) in self.words:
                n += 1
        for run in set(CJK.findall(low)):
            for length, hashes in self.cjk.items():
                for i in range(len(run) - length + 1):
                    if _hash(self.salt, run[i:i + length]) in hashes:
                        n += 1
        return n


def load_patterns(path: Path) -> list[tuple[str, re.Pattern, bool]]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name, _, rx = line.partition("\t")
        if not rx:
            raise ValueError(f"{path.name}: expected name<TAB>regex: {line!r}")
        on_path = name.startswith("file:")
        out.append((name, re.compile(rx), on_path))
    return out


def files(root: Path, tracked_only: bool = True) -> list[str]:
    """Tracked files (git), or every file on disk with ``tracked_only=False`` (a tree about to be committed)."""
    try:
        if not tracked_only:
            raise OSError
        r = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True)
        listed = [p for p in r.stdout.decode("utf-8").split("\0") if p]
        if listed:
            return listed
    except (OSError, subprocess.CalledProcessError):
        pass
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for f in filenames:
            out.append(Path(dirpath, f).relative_to(root).as_posix())
    return out


def scan(root: Path, patterns, terms: Terms | None, exempt: dict[str, set[str]] | None = None,
         tracked_only: bool = True) -> list[str]:
    """One line per hit: ``path: name``. ``exempt`` maps a pattern name to paths it does not apply to."""
    exempt = exempt or {}
    hits = []
    for rel in sorted(files(root, tracked_only)):
        if rel in SKIP_FILES:
            continue
        for name, rx, on_path in patterns:
            if on_path and rx.search(rel) and rel not in exempt.get(name, ()):
                hits.append(f"{rel}: {name}")
        p = root / rel
        try:
            data = p.read_bytes()
        except OSError:
            continue
        if len(data) > MAX_BYTES or b"\0" in data[:4096]:
            continue  # binary (icons) or huge
        text = data.decode("utf-8", errors="replace")
        for name, rx, on_path in patterns:
            if on_path or rel in exempt.get(name, ()):
                continue
            m = rx.search(text)
            if m:
                line = text.count("\n", 0, m.start()) + 1
                hits.append(f"{rel}:{line}: {name}")
        n = terms.hits(text) if terms else 0
        if n:
            hits.append(f"{rel}: private term ({n}x)")
    return hits


def exemptions(path: Path) -> dict[str, set[str]]:
    """``tools/leak_exempt.txt``: ``pattern-name<TAB>path`` per line (a file that may name the feature)."""
    out: dict[str, set[str]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                name, _, rel = line.partition("\t")
                out.setdefault(name.strip(), set()).add(rel.strip())
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("root", nargs="?", default=str(HERE.parent))
    ap.add_argument("--hash", metavar="TERM", help="print the leak_terms.sha256 line for TERM (needs LEAK_SALT)")
    ap.add_argument("--require-salt", action="store_true", help="fail when LEAK_SALT is not set")
    args = ap.parse_args(argv)
    salt = os.environ.get("LEAK_SALT", "").strip()
    if args.hash:
        if not salt:
            print("LEAK_SALT is not set", file=sys.stderr)
            return 2
        print(term_line(salt, args.hash))
        return 0
    root = Path(args.root).resolve()
    patterns = load_patterns(HERE / "leak_patterns.txt")
    terms = None
    if salt and (HERE / "leak_terms.sha256").exists():
        lines = (HERE / "leak_terms.sha256").read_text(encoding="utf-8").splitlines()
        if not salt_matches(salt, lines):
            print("LEAK_SALT is not the salt leak_terms.sha256 was made with: the private-term check cannot run",
                  file=sys.stderr)
            return 2
        terms = Terms(salt, lines)
    elif args.require_salt:
        print("LEAK_SALT is not set: the private-term check cannot run", file=sys.stderr)
        return 2
    else:
        print("leak check: LEAK_SALT not set, private-term check skipped (patterns still checked)")
    hits = scan(root, patterns, terms, exemptions(HERE / "leak_exempt.txt"))
    for h in hits:
        print(h)
    print(f"leak check: {len(hits)} problem(s) in {root.name}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
