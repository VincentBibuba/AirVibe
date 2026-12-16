# allow-real-input: this file names the APIs it looks for
"""No real key or mouse input in tests, bench scripts and tools.

A test or a bench script that presses real keys or moves the real mouse acts on whatever has the focus at that
moment: the editor someone is typing in, a call, another agent's prompt. So the code that runs unattended (tests,
bench scripts, tools, CI helpers) must fake the keyboard and the mouse instead; the product code that types for
the user (dictation) is not checked here.

    python tools/check_real_input.py [ROOT]     # exit code 1 and one line per hit
    python tools/check_real_input.py --rules    # what it looks for

Checked: every script (Python, PowerShell, shell, batch, JavaScript, AutoHotkey, VBScript, workflow YAML) in a
folder named tests, test, bench, tools, scripts or .github, at the top of the repository, or named like a test or
a test helper (test_*.py, conftest.py, fake_*.py, *.test.js). Files on disk are read, tracked or not.

A file that really has to do it says so itself, with a reason, in a comment anywhere in the file:

    # allow-real-input: types into the notepad window this script opened itself

The allowed files and their reasons are printed on every run. Only the Python standard library is used.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".ruff_cache", ".pytest_cache", "dist", "out"}
SCOPE_DIRS = {"tests", "test", "__tests__", "bench", "benchmarks", "tools", "scripts", ".github"}
SUFFIXES = {".py", ".pyw", ".ps1", ".psm1", ".cmd", ".bat", ".sh", ".js", ".cjs", ".mjs", ".ts", ".ahk", ".ah2",
            ".vbs", ".yml", ".yaml"}
TEST_NAME = re.compile(r"^(?:test_.*|.*_test|conftest|fake_.*)\.py$|\.(?:test|spec)\.[cm]?[jt]s$")
MARKER = re.compile(r"allow-real-input:[ \t]*(.*)")
MAX_BYTES = 2_000_000

# name, regex (searched in each line), what it is
RULES: list[tuple[str, re.Pattern, str]] = [(n, re.compile(rx), what) for n, rx, what in [
    ("keybd_event", r"\bkeybd_event\b", "user32 / win32api key events"),
    ("mouse_event", r"\bmouse_event\b", "user32 / win32api mouse events"),
    ("SendInput", r"\bSendInput\b", "user32 SendInput (ctypes, pywin32, P/Invoke)"),
    ("SetCursorPos", r"\bSetCursorPos\b|(?i:Windows\.Forms\.Cursor\]::Position\s*=)", "moves the real mouse pointer"),
    ("window-message-input", r"\b(?:Post|Send)Message[AW]?\b.*\bWM_(?:SYS)?(?:KEY|CHAR|[LRM]BUTTON|MOUSE)",
     "key or mouse messages posted to a window"),
    ("pyautogui", r"\b(?:pyautogui|pydirectinput)\b", "pyautogui / pydirectinput"),
    ("pywinauto", r"\bpywinauto\b", "pywinauto"),
    ("pynput-controller", r"\bpynput\b.*\bController\b|\b(?:keyboard|mouse)\.Controller\b",
     "pynput keyboard / mouse controller (listeners are fine)"),
    ("keyboard-module", r"(?<![\w.])keyboard\.(?:press|release|send|write|press_and_release|play)\s*\(",
     "the keyboard package (or nut.js): keyboard.press / send / write"),
    ("mouse-module", r"(?<![\w.])mouse\.(?:click|double_click|right_click|move|drag|press|release|wheel|play)\s*\(",
     "the mouse package (or nut.js): mouse.click / move"),
    ("SendKeys", r"(?i)\bSendKeys\b|\bSendWait\b", "[System.Windows.Forms.SendKeys], WScript.Shell SendKeys"),
    ("AutoHotkey", r"(?i)\bautohotkey|\bahk\b|\.ahk\b|\.ah2\b", "AutoHotkey scripts and calls"),
    ("input-tool", r"\b(?:xdotool|ydotool|cliclick)\b|(?i:\bnircmdc?(?:\.exe)?\b.*\b(?:sendkey\w*|sendmouse|setcursor|movecursor)\b)",
     "xdotool, ydotool, cliclick, nircmd sendkey"),
    ("osascript-keys", r"(?i)\b(?:osascript|System Events)\b.*\b(?:keystroke|key code)\b", "AppleScript key presses"),
    ("native-events", r"\bCGEventPost\b|\bXTestFake\w+Event\b", "Quartz / XTest synthetic events"),
    ("uiohook-input", r"\buIOhook\.key(?:Tap|Toggle)\b", "uiohook-napi key presses (the macOS app pastes with them)"),
    ("js-input-library", r"\brobotjs\b|@nut-tree|\bnut-js\b", "robotjs, nut.js"),
    # this project's own functions that type or press keys for real when they are called without a fake
    ("airvibe-typing", r"\b_send_input_unicode\s*\((?![^\n]*\bsend\s*=)|\b_chord\s*\(|\bgrab_focused_text\s*\(\s*\)|\btype_text\s*\(\s*[^,()]*\)",
     ("the engine's own typing (type_text without a fake controller, _send_input_unicode without a fake send=, "
      "_chord, grab_focused_text)")),
]]


def in_scope(rel: str) -> bool:
    """A script that runs unattended: by folder, at the top of the repository, or by its name."""
    path = Path(rel)
    if path.suffix.lower() not in SUFFIXES:
        return False
    parts = path.parts
    return len(parts) == 1 or bool(SCOPE_DIRS & set(parts[:-1])) or bool(TEST_NAME.search(path.name))


def files(root: Path) -> list[str]:
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for f in filenames:
            rel = Path(dirpath, f).relative_to(root).as_posix()
            if in_scope(rel):
                out.append(rel)
    return sorted(out)


def scan_text(text: str) -> tuple[list[tuple[int, str, str]], str | None]:
    """(hits as (line number, rule, line), the file's allow reason: None = no marker, "" = a marker without one)."""
    hits, reason = [], None
    for n, line in enumerate(text.splitlines(), 1):
        m = MARKER.search(line)
        if m:
            said = re.sub(r"\s*(?:-->|\*/|#>)\s*$", "", m.group(1)).strip()  # the end of a block comment
            if reason is None or (said and not reason):
                reason = said
            continue
        for name, rx, _ in RULES:
            if rx.search(line):
                hits.append((n, name, line.strip()[:160]))
    return hits, reason


def scan(root: Path) -> tuple[list[str], dict[str, str], int]:
    """(problems, allowed files with their reasons, number of files read)."""
    problems: list[str] = []
    allowed: dict[str, str] = {}
    rels = files(root)
    for rel in rels:
        p = root / rel
        try:
            if p.stat().st_size > MAX_BYTES:
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        hits, reason = scan_text(text)
        if p.suffix.lower() in (".ahk", ".ah2") and not hits:
            hits = [(1, "AutoHotkey", "an AutoHotkey script")]
        if reason == "":
            problems.append(f"{rel}: allow-real-input needs a reason after the colon")
        elif reason is not None and hits:
            allowed[rel] = reason
        elif hits:
            problems += [f"{rel}:{n}: {name}: {line}" for n, name, line in hits]
    return problems, allowed, len(rels)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("root", nargs="?", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--rules", action="store_true", help="print what the check looks for")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if args.rules:
        for name, rx, what in RULES:
            print(f"{name}: {what}\n    {rx.pattern}")
        return 0
    root = args.root.resolve()
    problems, allowed, count = scan(root)
    for rel, reason in allowed.items():
        print(f"allowed: {rel} ({reason})")
    if problems:
        print("\n".join(problems))
        print(f"\nreal-input check failed: {len(problems)} problem(s). Tests, bench scripts and tools must not press "
              "real keys or move the real mouse: fake the keyboard, or, when the file has to do it, add a comment "
              '"allow-real-input: <reason>" to it (python tools/check_real_input.py --rules lists the rules).',
              file=sys.stderr)
        return 1
    print(f"real-input check passed: {count} files, {len(allowed)} allowed by a marker")
    return 0


if __name__ == "__main__":
    sys.exit(main())
