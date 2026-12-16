"""The Windows launcher ``AirVibe.cmd`` hands the data folder to the app exactly as it is, also when the folder
has spaces or Chinese / Japanese letters: UTF-8 without a BOM, ``chcp 65001`` before the first value, and
cmd.exe really reads the value back.

    python tools/check_launcher.py "AirVibe.cmd" EXPECTED_DATA_DIR    # exit code 1 and the reason

Only the Python standard library is used. The launcher is not started: a copy whose last line prints the value
instead of starting the app is run through cmd.exe.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path


def problems(launcher: Path, expected: str) -> list[str]:
    raw = launcher.read_bytes()
    out = []
    if raw.startswith(b"\xef\xbb\xbf"):
        out.append("starts with a BOM (cmd.exe reads it as a command)")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return out + ["not UTF-8"]
    lines = text.splitlines()
    data_line = next((i for i, ln in enumerate(lines) if "AIRVIBE_DATA=" in ln), None)
    chcp = next((i for i, ln in enumerate(lines) if ln.strip().lower().startswith("chcp 65001")), None)
    if data_line is None:
        return out + ["no AIRVIBE_DATA line"]
    if chcp is None or chcp > data_line:
        out.append("no `chcp 65001` before the AIRVIBE_DATA line")
    if "?" in lines[data_line] and "?" not in expected:
        out.append(f"the data folder lost letters: {lines[data_line]!r}")
    if any("electron.cmd" in ln.lower() for ln in lines):
        out.append("starts electron.cmd: it runs electron through node.exe, whose console window stays open")
    if not any("electron.exe" in ln.lower() and ln.lower().startswith("start ") for ln in lines):
        out.append("does not start electron.exe with `start`")
    if expected not in lines[data_line].replace("%%", "%"):
        out.append(f"the AIRVIBE_DATA line does not hold {expected!r}: {lines[data_line]!r}")
    if os.name == "nt" and not out:
        with tempfile.TemporaryDirectory() as d:
            probe, result = Path(d) / "probe.cmd", Path(d) / "value.txt"
            body = [ln for ln in lines if not ln.lower().startswith(("start ", "cd /d"))]
            body.append(f'>"{result}" set AIRVIBE_DATA')  # `set` prints the value as it is (echo would run a & in it)
            probe.write_bytes(("\r\n".join(body) + "\r\n").encode("utf-8"))
            subprocess.run(["cmd", "/d", "/c", str(probe)], capture_output=True, timeout=30, check=False)
            text = result.read_bytes().decode("utf-8", "replace") if result.exists() else ""
            got = next((ln.split("=", 1)[1] for ln in text.splitlines() if ln.startswith("AIRVIBE_DATA=")), "(nothing)")
            if got != expected:
                out.append(f"cmd.exe read AIRVIBE_DATA as {got!r}, not {expected!r}")
    return out


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 2:
        print(__doc__.split("\n\n")[1])
        return 2
    found = problems(Path(args[0]), args[1])
    for p in found:
        print(p)
    print(f"launcher: {'ok' if not found else f'{len(found)} problem(s)'}")
    return 1 if found else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
