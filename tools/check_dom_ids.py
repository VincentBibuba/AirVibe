"""Every element a window's script looks up with $('id') exists in that window's index.html.

The app has no build step, so a renamed or removed element only shows up as an error at run time; this
catches it in CI. Usage: python tools/check_dom_ids.py [app/src]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

LOOKUP = re.compile(r"""\$\(\s*['"]([A-Za-z][\w-]*)['"]\s*\)""")
ID = re.compile(r"""\bid\s*=\s*["']([^"']+)["']""")
# id="x" inside a tag the script writes itself (a template string), not any `id = "x"` assignment
TAG_ID = re.compile(r"""<[A-Za-z][^<>]*?\sid\s*=\s*["']([\w-]+)["']""")
CREATED = re.compile(r"""\.id\s*=\s*['"]([\w-]+)['"]|setAttribute\(\s*['"]id['"]\s*,\s*['"]([\w-]+)['"]""")


def check(src: Path) -> list[str]:
    problems = []
    for html in sorted(src.glob("*/index.html")):
        ids = set(ID.findall(html.read_text(encoding="utf-8")))
        for js in sorted(html.parent.glob("*.js")):
            text = js.read_text(encoding="utf-8")
            # made by the script: `el.id = 'x'`, `setAttribute('id', 'x')`, or `id="x"` in the HTML it writes itself
            made = {a or b for a, b in CREATED.findall(text)} | set(TAG_ID.findall(text))
            for name in sorted(set(LOOKUP.findall(text)) - ids - made):
                problems.append(f"{js.relative_to(src).as_posix()}: $('{name}') has no element in {html.name}")
    return problems


def main() -> int:
    src = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "app" / "src")
    problems = check(src)
    for p in problems:
        print(p)
    print(f"dom ids: {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
