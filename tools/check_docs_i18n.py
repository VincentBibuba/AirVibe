"""The README, PRIVACY and the docs in English, Simplified Chinese and Japanese say the same things: the
same files in docs/en, docs/zh-CN and docs/ja, and in each pair of translations the same headings (levels and order), the same
number of table rows and of code blocks, and a language switcher line at the top.

    python tools/check_docs_i18n.py [ROOT]      # exit code 1 and one line per problem

Only the Python standard library is used.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

LANGS = ("en", "zh-CN", "ja")
# the top-level documents a user reads, each in three files
TOP = {stem: {"en": f"{stem}.md", "zh-CN": f"{stem}.zh-CN.md", "ja": f"{stem}.ja.md"} for stem in ("README", "PRIVACY")}


def shape(text: str) -> dict:
    """Headings (levels in order), table rows and code blocks, outside the code blocks."""
    heads, rows, blocks, inside = [], 0, 0, False
    for line in text.splitlines():
        if line.startswith("```"):
            inside = not inside
            blocks += not inside
            continue
        if inside:
            continue
        m = re.match(r"^(#{1,6}) ", line)
        if m:
            heads.append(len(m.group(1)))
        elif re.match(r"^\s*\|", line):
            rows += 1
    return {"headings": heads, "table rows": rows, "code blocks": blocks}


def switcher(text: str, others: list[str]) -> bool:
    top = "\n".join(text.splitlines()[:4])
    return all(o in top for o in others)


def check(root: Path) -> list[str]:
    problems = []
    docs = root / "docs"
    files = {lang: sorted(p.name for p in (docs / lang).glob("*.md")) for lang in LANGS}
    if not files["en"]:
        return [f"{docs / 'en'}: no docs"]
    for lang in LANGS[1:]:
        if files[lang] != files["en"]:
            problems.append(f"docs/{lang}: files {files[lang]} differ from docs/en {files['en']}")
    pairs = [(f"docs/{lang}/{name}", lambda lang=lang, name=name: docs / lang / name, lang)
             for name in files["en"] for lang in LANGS]
    for names in TOP.values():
        pairs += [(names[lang], lambda f=names[lang]: root / f, lang) for lang in LANGS]
    shapes: dict[str, dict] = {}
    for rel, path_of, lang in pairs:
        path = path_of()
        if not path.exists():
            problems.append(f"{rel}: missing")
            continue
        text = path.read_text(encoding="utf-8")
        top = next((n for n in TOP.values() if n[lang] == rel), None)
        base = rel.replace(f"/{lang}/", "/en/") if top is None else top["en"]
        others = ([f"../{o}/{path.name}" for o in LANGS if o != lang] if top is None
                  else [top[o] for o in LANGS if o != lang])
        if not switcher(text, others):
            problems.append(f"{rel}: no language switcher at the top linking {', '.join(others)}")
        s = shape(text)
        if lang == "en":
            shapes[base] = s
            continue
        ref = shapes.get(base)
        if ref is None:
            continue
        for what in ("headings", "table rows", "code blocks"):
            if s[what] != ref[what]:
                problems.append(f"{rel}: {what} {s[what]} differ from {base} {ref[what]}")
    return problems


def main(argv: list[str] | None = None) -> int:
    root = Path((argv or sys.argv[1:] or [Path(__file__).resolve().parent.parent])[0])
    problems = check(root)
    for p in problems:
        print(p)
    print(f"docs in {len(LANGS)} languages: {'ok' if not problems else f'{len(problems)} problem(s)'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
