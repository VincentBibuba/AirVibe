"""Every relative link in the Markdown files (and in llms.txt, links into this repository on GitHub) points to a
file that exists, and a link to a heading (``file.md#heading``) to a heading that exists.

    python tools/check_links.py [ROOT]      # exit code 1 and one line per broken link

Web links to other sites are not fetched. Only the Python standard library is used.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", "dist", "out"}
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
REPO_URL = re.compile(r"^https://github\.com/[^/]+/[^/]+/blob/[^/]+/(.+)$")


def slug(heading: str) -> str:
    """GitHub's anchor for a heading: lower case, punctuation dropped, spaces to hyphens (CJK kept)."""
    text = re.sub(r"`|\*\*|\*|_(?=\w)|\[([^\]]*)\]\([^)]*\)", r"\1", heading.strip()).lower()
    text = re.sub(r"[^\w\- ]", "", text, flags=re.UNICODE)
    return text.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    out, seen, inside = set(), {}, False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            inside = not inside
            continue
        m = None if inside else re.match(r"^#{1,6}\s+(.*?)\s*#*\s*$", line)
        if m:
            s = slug(m.group(1))
            n = seen.get(s, 0)
            seen[s] = n + 1
            out.add(s if n == 0 else f"{s}-{n}")
    return out


def files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and p.suffix in (".md", ".txt")
                  and not SKIP_DIRS & set(p.relative_to(root).parts))


def links(text: str) -> list[str]:
    out, inside = [], False
    for line in text.splitlines():
        if line.startswith("```"):
            inside = not inside
            continue
        if not inside:
            out += LINK.findall(re.sub(r"`[^`]*`", "", line))
    return out


def check(root: Path) -> list[str]:
    problems = []
    for f in files(root):
        rel = f.relative_to(root).as_posix()
        text = f.read_text(encoding="utf-8")
        for target in links(text):
            m = REPO_URL.match(target)
            if m:
                dest_rel, base = m.group(1), root
            elif re.match(r"^[a-z][a-z0-9+.-]*:", target, re.IGNORECASE) or "{{" in target:
                continue  # another site, mailto:, or a placeholder the export fills
            else:
                dest_rel, base = target, f.parent
            path_part, _, frag = dest_rel.partition("#")
            dest = (base / path_part).resolve() if path_part else f
            if not dest.exists():
                problems.append(f"{rel}: {target} -> no such file")
                continue
            if frag and dest.suffix == ".md" and frag not in anchors(dest):
                problems.append(f"{rel}: {target} -> no heading #{frag} in {dest.name}")
    return problems


def main(argv: list[str] | None = None) -> int:
    root = Path((argv or sys.argv[1:] or [Path(__file__).resolve().parent.parent])[0]).resolve()
    problems = check(root)
    for p in problems:
        print(p)
    print(f"links: {'ok' if not problems else f'{len(problems)} broken'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
