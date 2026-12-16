"""CI: read the last ``AIRVIBE_INSTALL_RESULT {json}`` line of an install log and fail unless the install worked: exit
code 0, the engine answered /health, the speech model transcribed the bundled clip.

    python tools/check_install_result.py install.log --os macos
    python tools/check_install_result.py install.log --os linux --max-ram-gb 8 --rss-budget

``--max-ram-gb``: the machine (a container's memory limit counts) must report at most this much, and the plan must be
a tier for it (an 8 GB tier, not a GPU one); ``--rss-budget``: the self-test's peak RAM (the engine with its speech
model) must stay within what the plan says the engine needs.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

MARK = "AIRVIBE_INSTALL_RESULT "


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("log", type=Path)
    ap.add_argument("--os", choices=["windows", "macos", "linux"])
    ap.add_argument("--max-ram-gb", type=float)
    ap.add_argument("--rss-budget", action="store_true")
    args = ap.parse_args(argv)
    lines = [ln[ln.index(MARK) + len(MARK):] for ln in args.log.read_text(encoding="utf-8", errors="replace").splitlines()
             if MARK in ln]
    if not lines:
        print("no AIRVIBE_INSTALL_RESULT line in the log")
        return 1
    res = json.loads(lines[-1])
    st = res.get("selftest") or {}
    serve, stt = st.get("serve") or {}, st.get("stt") or {}
    m = res.get("machine") or {}
    print(f"os {m.get('os')} {m.get('arch')}, {m.get('cpu_threads')} threads, {m.get('ram_gb')} GB, gpu {m.get('gpu')}")
    print(f"code {res.get('code')} stage {res.get('stage')}; engine {stt.get('engine')}; app {res.get('app')}")
    print(f"serve: {serve}")
    print(f"stt: heard {stt.get('heard')} in {stt.get('transcribe_s')} s: {stt.get('text')!r} {stt.get('error', '')}")
    plan = res.get("plan") or {}
    print(f"tier {plan.get('tier')}: {plan.get('reason')}")
    print(f"peak RAM of the self-test {stt.get('peak_rss_gb')} GB; the engine's budget {plan.get('engine_ram_gb')} GB")
    print(f"doctor fails: {[p['name'] + ': ' + p['detail'] for p in (res.get('doctor') or {}).get('fail', [])]}")
    problems = []
    if res.get("code") != 0 or not res.get("ok"):
        problems.append(f"install code {res.get('code')} at {res.get('stage')}: {res.get('error', '')}")
    if not serve.get("ok") or not (serve.get("health") or {}).get("ok"):
        problems.append("the engine did not answer /health")
    if not stt.get("ok"):
        problems.append("the bundled clip was not transcribed")
    if args.max_ram_gb:
        if not m.get("ram_gb") or m["ram_gb"] > args.max_ram_gb:
            problems.append(f"the machine reports {m.get('ram_gb')} GB of RAM, the cap is {args.max_ram_gb} GB")
        if plan.get("tier") not in ("cpu-8gb", "cpu"):
            problems.append(f"tier {plan.get('tier')} on a machine capped at {args.max_ram_gb} GB without a GPU")
    if args.rss_budget:
        peak, budget = stt.get("peak_rss_gb") or 0, plan.get("engine_ram_gb") or 0
        if not peak or not budget or peak > budget:
            problems.append(f"the engine's peak RAM {peak} GB is over its tier's budget {budget} GB")
    if args.os and m.get("os") != args.os:
        problems.append(f"ran on {m.get('os')}, expected {args.os}")
    for p in problems:
        print(f"FAIL: {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
