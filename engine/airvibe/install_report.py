"""What the installers (install.ps1, install.sh) print last: one line ``AIRVIBE_INSTALL_RESULT {json}`` for the AI
agent or script that ran them.

    python -m airvibe.install_report --dry-run [--engine auto] [--languages mixed] [--backend auto]
        the machine, what would be installed and wired, nothing changed. Imports only the standard library, so
        it runs with any Python 3.11+ before the engine's packages are there (PYTHONPATH=engine).
    python -m airvibe.install_report --code 0 --stage done --backend codex --backend-status ready ...
        after an install: the machine, what is configured, ``airvibe doctor``'s problems and ``airvibe selftest``.

Exit code: ``--code`` when it is not 0; else 5 when the self-test failed; else 0.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import agent_setup, memguard, models

MARK = "AIRVIBE_INSTALL_RESULT"
LOW_DISK_GB = 15  # less than this free on the system drive: put everything on another drive (--data-dir)
# the engine's packages and Python on disk, without and with a CUDA PyTorch (bench/RESULTS.md, "Download size of each
# speech runtime": 250 MB + Python 70 MB; torch cu128 alone 4.2 GB)
VENV_GB = {"cpu": 0.4, "gpu": 5.0}
APP_GB = 0.4  # Electron and the app's packages
MAC_LIMITS = ("macOS: allow AirVibe (or Electron) under System Settings > Privacy & Security > Accessibility "
              "for the keys and typing; screen context and rewriting a selection are not on macOS; the keys, the "
              "paste and the microphone were never tried on a real Mac (docs/en/macos.md)")


def _run(argv: list[str], timeout: float = 10) -> str:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False,
                           encoding="utf-8", errors="replace")
        return (r.stdout or "").strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def ram_gb() -> float:
    try:
        if sys.platform == "win32":
            import ctypes

            class Mem(ctypes.Structure):
                _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]

            m = Mem()
            m.len = ctypes.sizeof(Mem)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return round(m.total / 2**30, 1)
        if sys.platform == "darwin":
            return round(int(_run(["sysctl", "-n", "hw.memsize"]) or 0) / 2**30, 1)
        m = re.search(r"MemTotal:\s+(\d+)", Path("/proc/meminfo").read_text())
        return round(int(m.group(1)) / 2**20, 1) if m else 0.0
    except (OSError, ValueError, AttributeError):
        return 0.0


def cpu_name() -> str:
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
        except OSError:
            return platform.processor()
    if sys.platform == "darwin":
        return _run(["sysctl", "-n", "machdep.cpu.brand_string"]) or platform.machine()
    with contextlib.suppress(OSError):
        m = re.search(r"model name\s*:\s*(.+)", Path("/proc/cpuinfo").read_text())
        if m:
            return m.group(1).strip()
    return platform.machine()


def arch() -> str:
    m = platform.machine().lower()
    if sys.platform == "darwin" and _run(["sysctl", "-n", "hw.optional.arm64"]) == "1":
        return "arm64"  # also under Rosetta, where this Python reports x86_64
    if sys.platform == "win32" and os.environ.get("PROCESSOR_ARCHITEW6432", os.environ.get("PROCESSOR_ARCHITECTURE",
                                                                                          "")).upper() == "ARM64":
        return "arm64"
    return {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(m, m)


def system_language() -> str:
    """The user's display language as ll-CC ("zh-CN", "ja-JP", "en-US"); "" when it cannot be told."""
    if sys.platform == "win32":
        try:
            import ctypes
            import locale

            name = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "")
            return name.replace("_", "-")
        except (OSError, AttributeError):
            return ""
    if sys.platform == "darwin":
        m = re.search(r'"?([a-z]{2}(?:-[A-Za-z]+)*(?:-[A-Z]{2})?)"?', _run(["defaults", "read", "-g", "AppleLanguages"]))
        if m:
            return m.group(1)
    lang = os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    return lang.split(".")[0].replace("_", "-") if lang not in ("", "C", "POSIX") else ""


def suggested_languages(lang: str) -> str:
    """What to pass as --languages when the user has not said: the display language and English, as language codes
    ("zh,en"); the user is asked (INSTALL_FOR_AI.md step 4)."""
    from .languages import _code

    code = _code(lang)
    return ",".join(dict.fromkeys(c for c in (code, "en") if c))


def _free_gb(path: Path) -> float | None:
    p = path
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        return round(shutil.disk_usage(p).free / 1e9, 1)
    except OSError:
        return None


def drives() -> list[dict]:
    """Fixed drives with their free space (Windows); the home volume elsewhere."""
    if sys.platform != "win32":
        free = _free_gb(Path.home())
        return [{"drive": str(Path.home().anchor or "/"), "free_gb": free}]
    import ctypes
    import string

    out = []
    for letter in string.ascii_uppercase:
        root = f"{letter}:\\"
        if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:  # DRIVE_FIXED
            out.append({"drive": f"{letter}:", "free_gb": _free_gb(Path(root))})
    return out


def tools() -> dict:
    found = {}
    for name in ("git", "uv", "node", "npm", "winget", "brew", "python3", "py"):
        exe = shutil.which(name)
        if exe:
            found[name] = exe
    if "node" in found:
        found["node_version"] = _run([found["node"], "--version"])
    return found


def machine() -> dict:
    gpu = models.detect_gpu()
    ram_total, ram_free = memguard.ram()
    sys_drive = (os.environ.get("SystemDrive", "C:") if sys.platform == "win32" else "/")
    free = _free_gb(Path(sys_drive + ("\\" if sys.platform == "win32" else "")))
    lang = system_language()
    return {
        "os": {"win32": "windows", "darwin": "macos"}.get(sys.platform, sys.platform),
        "os_version": platform.mac_ver()[0] if sys.platform == "darwin" else platform.version(),
        "arch": arch(), "cpu": cpu_name(), "cpu_threads": os.cpu_count() or 0, "ram_gb": round(ram_total, 1) or ram_gb(),
        "ram_free_gb": round(ram_free, 1),
        "gpu": {"name": gpu.name, "vram_gb": gpu.vram_gb, "vram_free_gb": gpu.free_gb, "cuda": gpu.cuda} if gpu else None,
        "apple_silicon": sys.platform == "darwin" and arch() == "arm64",
        "system_language": lang, "suggested_languages": suggested_languages(lang),
        "system_drive": sys_drive, "system_drive_free_gb": free,
        "low_disk": free is not None and free < LOW_DISK_GB, "drives": drives(), "tools": tools(),
        "python": sys.version.split()[0],
    }


def plan(engine: str, languages: str, backend: str, gpu_info: dict | None, ram: float | None = None) -> dict:
    gpu = models.Gpu(gpu_info["name"], gpu_info["vram_gb"], "", gpu_info.get("cuda", "")) if gpu_info else None
    choice = models.choose(engine, gpu, languages or None, ram_gb=ram or None)
    agents = agent_setup.detect_agents()
    pick = agent_setup.recommend_agent(agents) if backend == "auto" else backend
    venv = VENV_GB["gpu" if choice.gpu else "cpu"]
    spare = models.fallback_for(choice, languages or None)
    need = memguard.need(choice.engine, choice.model)
    return {"engine": choice.engine, "model": choice.model, "engine_why": choice.why,
            # the tier and the sentence for the user (INSTALL_FOR_AI.md: relay it in their language)
            "tier": choice.tier, "supported": choice.supported, "reason": choice.why,
            "languages": models.language_list(languages or None), "engine_ram_gb": need.ram_gb,
            "engine_vram_gb": need.vram_gb, "min_ram_gb": models.min_ram_gb(), "spare_engine": spare.engine if spare else "",
            "needs_cuda_torch": choice.gpu,
            "model_gb": choice.size_gb, "needs_gb": round(venv + choice.size_gb + (APP_GB if sys.platform == "win32"
                                                                                  else 0), 1),
            "backend": pick, "agents": agents}


AGENT_CHECKS = {i.title for i in agent_setup.INFO.values()} | {f"{i.title} sign-in" for i in agent_setup.INFO.values()} | {
    "Agent", "Command bot", "T3 Code project"}


def doctor_problems(agent_wired: bool = True) -> dict:
    """doctor's fails and warnings; with no agent wired (``--backend none``) the agent's checks are listed apart
    (they describe the default agent nobody chose)."""
    from . import doctor
    from .config import load_config

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        checks = doctor.run(load_config())
    row = lambda c: {"name": c.name, "detail": c.detail, "fix": c.fix}
    apart = [c for c in checks if not agent_wired and c.name in AGENT_CHECKS and c.status != doctor.OK]
    out = {"fail": [row(c) for c in checks if c.status == doctor.FAIL and c not in apart],
           "warn": [row(c) for c in checks if c.status == doctor.WARN and c not in apart]}
    if apart:
        out["agent_not_wired"] = [row(c) for c in apart]
    # the model that rewrites dictation before it is typed, when one is on: said to the user (what leaves the PC)
    cleanup = next((c for c in checks if c.name == "Clean-up model" and c.status == doctor.OK), None)
    if cleanup and not cleanup.detail.startswith("off"):
        out["dictation_cleanup"] = cleanup.detail
    return out


def configured(agent_wired: bool = True) -> dict:
    """what the install set up; with no agent chosen (``--backend none``) the agent is "none", not the default that
    nobody picked"""
    from .config import default_data_dir, load_config

    cfg = load_config()
    vibe = cfg.vibe or {}
    return {"data_dir": str(default_data_dir()), "config": str(cfg.data_dir / "config.toml"),
            "engine": cfg.stt.engine, "model": cfg.stt.model, "port": int(os.environ.get("AIRVIBE_PORT") or cfg.api_port),
            "driver": vibe.get("driver", "airvibe"), "agent": (vibe.get("agent") or "claude") if agent_wired else "none",
            "workdir": vibe.get("workdir", ""), "keys": {"talk": vibe.get("ptt_key", ""),
                                                         "dictate": vibe.get("dictate_key", "")}}


def run_selftest() -> dict:
    from . import selftest
    from .config import load_config

    result = selftest.run(load_config(), say=lambda line: print(line, flush=True))  # progress, not minutes of silence
    for line in selftest.lines(result):  # for the person watching; the JSON line comes last
        print(line)
    return result


def next_steps(res: dict) -> list[str]:
    from .keyadvice import name

    out = []
    no_agent = (res.get("configured") or {}).get("agent") == "none" or res.get("backend_status") == "none"
    keys = {k: name(v) for k, v in ((res.get("configured") or {}).get("keys") or {}).items() if v}
    if res["machine"]["os"] == "windows":
        if str(res.get("app", "")).startswith("installed"):
            out.append(f'Start it: double-click "{res.get("launcher") or "AirVibe.cmd"}".')
        else:
            out.append("The overlay app is not installed (" + str(res.get("app")) + "); the engine works without it.")
        if keys.get("talk") and not no_agent:
            out.append(f"Hold {keys['talk']} and speak a command for your agent"
                       + (f"; hold {keys['dictate']} to dictate into any window." if keys.get("dictate") else
                          "; start with 'type:' / '输入：' to dictate."))
        elif keys.get("talk"):
            out.append(f"Hold {keys['dictate']} and talk to dictate into any window." if keys.get("dictate") else
                       f"Hold {keys['talk']}, say 'type:' / '输入：' and then the text to dictate into any window.")
    else:
        if res.get("launcher"):
            out.append(f'Start it: double-click "{res["launcher"]}" (or open the AirVibe app).')
        out.append(MAC_LIMITS + ".")
    if no_agent:
        out.append("No coding agent is chosen yet, so spoken commands have nowhere to go. To pick one later: the "
                   "settings window's Vibe > \"Agent for new sessions\", or run the install again and choose one.")
    cleanup = (res.get("doctor") or {}).get("dictation_cleanup")
    if cleanup:
        out.append(f"Dictation is cleaned up by {cleanup} before it is typed: the words heard and the text around the "
                   "cursor go to that model's provider. To type exactly what was heard: the settings window's \"Clean "
                   "up with AI before typing\", or airvibe config set vibe.dictate_polish false.")
    for p in (res.get("doctor") or {}).get("fail", []):
        if p.get("fix"):
            out.append(f"{p['name']}: {p['fix']}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m airvibe.install_report")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--code", type=int, default=0, help="the installer's own exit code so far")
    ap.add_argument("--stage", default="done", help="where the installer stopped")
    ap.add_argument("--engine", default="auto")
    ap.add_argument("--languages", default="", help="comma-separated codes (zh,ja,en), or mixed; default: the system's "
                    "language and English")
    ap.add_argument("--backend", default="auto")
    ap.add_argument("--backend-status", default="", help="ready | needs_user | none")
    ap.add_argument("--backend-note", default="")
    ap.add_argument("--app", default="")
    ap.add_argument("--launcher", default="")
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parents[2]))
    ap.add_argument("--no-selftest", action="store_true")
    ap.add_argument("--need", action="append", default=[], help="something the user must do (repeatable)")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    res: dict = {"ok": False, "code": args.code, "stage": args.stage, "dry_run": args.dry_run, "repo": args.repo,
                 "machine": machine()}
    res["plan"] = plan(args.engine, args.languages, args.backend, res["machine"]["gpu"], res["machine"]["ram_gb"])
    if not res["plan"]["supported"] and args.code == 0:  # below the minimum: say so and why (exit 6)
        args.code, res["stage"] = 6, "machine"
        res["error"] = res["plan"]["reason"]
        res["code"] = 6
    if args.dry_run:
        res["ok"] = args.code == 0
        print(f"{MARK} {json.dumps(res)}")  # ASCII: readable whatever the console code page
        return args.code
    res.update({"backend": args.backend, "backend_status": args.backend_status, "backend_note": args.backend_note,
                "app": args.app, "launcher": args.launcher, "needs_user": list(args.need)})
    try:
        res["configured"] = configured(agent_wired=args.backend_status != "none")
        res["doctor"] = doctor_problems(agent_wired=args.backend_status != "none")
    except Exception as e:  # noqa: BLE001 - a broken install still gets its summary
        res["doctor_error"] = f"{type(e).__name__}: {e}"[:300]
    code = args.code
    if code == 0 and not args.no_selftest:
        res["selftest"] = run_selftest()
        if not res["selftest"]["ok"]:
            code, res["stage"] = 5, "selftest"
    res["code"], res["ok"] = code, code == 0
    res["next"] = next_steps(res)
    print(f"{MARK} {json.dumps(res)}")  # ASCII: readable whatever the console code page
    return code


if __name__ == "__main__":
    sys.exit(main())
