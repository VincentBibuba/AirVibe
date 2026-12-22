"""``airvibe doctor``: everything AirVibe needs, checked in order, with one fix per problem.

Each check returns a :class:`Check`: ``ok`` (fine), ``warn`` (works, but worth knowing) or ``fail`` (this part
will not work) and, unless it is fine, the one thing to do about it. Nothing is installed or changed here; the
microphone is opened only with ``--mic``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from . import agent_setup
from .childenv import how_to_set
from .config import Config, open_local

OK, WARN, FAIL = "ok", "warn", "fail"
ICON = {OK: "✓", WARN: "!", FAIL: "✗"}


@dataclass
class Check:
    name: str
    status: str
    detail: str = ""
    fix: str = ""


def _has(package: str) -> bool:
    try:
        return importlib.util.find_spec(package) is not None
    except (ImportError, ValueError):
        return False


def check_python() -> Check:
    v = sys.version_info
    if (3, 11) <= v[:2] <= (3, 13):
        return Check("Python", OK, f"{v.major}.{v.minor}.{v.micro}")
    return Check("Python", FAIL, f"{v.major}.{v.minor} (AirVibe needs 3.11 to 3.13)",
                 "Re-run the installer; it makes its own Python 3.12 with uv.")


def check_platform() -> Check:
    if sys.platform == "win32":
        return Check("Platform", OK, "Windows")
    if sys.platform == "darwin":
        return Check("Platform", WARN, "macOS: the keys, dictation (pasted into the app in front) and the overlay work "
                     "through the app with the Accessibility permission; screen context and rewriting a selection "
                     "do not; the microphone, real keys and the paste were never tried on a real Mac yet",
                     "See docs/en/macos.md (what works, what to allow, what is untested).")
    return Check("Platform", WARN, f"{sys.platform}: the engine, the microphone (with libportaudio2) and speech "
                 "recognition work; hotkeys, typing into windows and screen context are Windows-only for now",
                 "Use AirVibe on Windows 10/11 for the voice keys.")


def check_config(cfg: Config) -> Check:
    path = cfg.data_dir / "config.toml"
    if not path.exists():
        return Check("Config", FAIL, f"{path} is missing", "Run: airvibe setup")
    try:
        import tomllib

        tomllib.loads(path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return Check("Config", FAIL, f"{path}: {e}", "Fix the line it names, or delete the file and run airvibe setup.")
    return Check("Config", OK, str(path))


def check_data_dir(cfg: Config) -> Check:
    try:
        cfg.data_dir.mkdir(parents=True, exist_ok=True)
        probe = cfg.data_dir / ".write-test"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
    except OSError as e:
        return Check("Data folder", FAIL, f"{cfg.data_dir}: {e}", "Set AIRVIBE_DATA to a folder you can write to.")
    import shutil

    free = shutil.disk_usage(cfg.data_dir).free / 1e9
    if free < 2:
        return Check("Data folder", WARN, f"{cfg.data_dir}: only {free:.1f} GB free", "Free some space on that drive.")
    return Check("Data folder", OK, f"{cfg.data_dir} ({free:.0f} GB free)")


def check_port(cfg: Config, port: int | None = None) -> Check:
    port = port or int(os.environ.get("AIRVIBE_PORT") or cfg.api_port)
    try:
        with open_local(f"http://127.0.0.1:{port}/health", timeout=1.5) as r:
            if json.loads(r.read().decode()).get("ok"):
                return Check("Port", OK, f"{port}: an AirVibe engine is already running there")
    except Exception:  # noqa: BLE001, S110 - nothing there, or not AirVibe
        pass
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
    except OSError:
        return Check("Port", FAIL, f"{port} is taken by another program",
                     f"Pick another port: api_port = {port + 7} in config.toml and AIRVIBE_PORT={port + 7} for the app.")
    finally:
        s.close()
    return Check("Port", OK, f"{port} is free")


def check_packages(cfg: Config) -> list[Check]:
    out = []
    need = ["numpy", "soundfile", "fastapi", "uvicorn", "onnxruntime"]
    if sys.platform == "win32":
        need += ["pyaudiowpatch", "pynput", "comtypes"]
    else:
        need += ["sounddevice"]  # the microphone and the voice (airvibe.audio.mic)
    missing = [p for p in need if not _has(p)]
    out.append(Check("Packages", FAIL if missing else OK, ("missing: " + ", ".join(missing)) if missing else "core",
                     f"Run {'install.ps1' if sys.platform == 'win32' else 'install.sh'} again." if missing else ""))
    providers = {t.provider for ts in cfg.roles.values() for t in ts}
    sdk = [p for p, mod in (("anthropic", "anthropic"), ("openai", "openai")) if
           any(pr == p or (p == "openai" and pr not in ("anthropic", "claude_code")) for pr in providers) and not _has(mod)]
    if sdk:
        out.append(Check("Model SDK", FAIL, f"missing: {', '.join(sdk)}", 'Run: uv pip install -e "engine[llm]"'))
    return out


def check_speech(cfg: Config, gpu_probe: Callable | None = None) -> list[Check]:
    from . import models

    engine = cfg.stt.engine
    out: list[Check] = []
    gpu = (gpu_probe or models.detect_gpu)()
    if gpu:
        out.append(Check("GPU", OK, f"{gpu.name}, {gpu.vram_gb:g} GB, driver {gpu.driver}, CUDA {gpu.cuda or '?'}"))
    else:
        out.append(Check("GPU", WARN if engine in ("qwen3_asr_gpu", "funasr_nano_gpu") else OK,
                         "no NVIDIA GPU found (nvidia-smi)",
                         "airvibe setup --stt auto picks a CPU model" if engine.endswith("_gpu") else ""))
    if engine in ("qwen3_asr_gpu", "funasr_nano_gpu"):
        pkg = "qwen_asr" if engine == "qwen3_asr_gpu" else "funasr"
        if not _has(pkg) or not _has("torch"):
            out.append(Check("Speech engine", FAIL, f"{engine} needs PyTorch and {pkg}; AirVibe falls back to Whisper",
                             "Re-run setup.ps1 (it installs the CUDA PyTorch that fits your driver)."))
            return out
        try:
            import torch

            cuda_ok = torch.cuda.is_available()
            arch = torch.cuda.get_device_capability(0) if cuda_ok else None
            archs = torch.cuda.get_arch_list() if cuda_ok else []
        except Exception as e:  # noqa: BLE001 - a broken install
            return [*out, Check("PyTorch", FAIL, str(e)[:160], "Re-run setup.ps1 -Reinstall.")]
        if not cuda_ok:
            out.append(Check("PyTorch", FAIL, f"torch {torch.__version__} sees no CUDA GPU (a CPU-only wheel?)",
                             "Re-run setup.ps1 -Reinstall; it installs torch from the CUDA index."))
        elif arch and archs and f"sm_{arch[0]}{arch[1]}" not in archs:
            out.append(Check("PyTorch", FAIL, f"torch {torch.__version__} was not built for this GPU "
                             f"(sm_{arch[0]}{arch[1]}; it has {', '.join(archs[-3:])})",
                             "RTX 50xx needs the cu128 wheels: setup.ps1 -Reinstall."))
        else:
            out.append(Check("PyTorch", OK, f"torch {torch.__version__}, CUDA {torch.version.cuda}"))
    elif engine in models.LOCAL and not _has("sherpa_onnx"):
        out.append(Check("Speech engine", FAIL, f"{engine} needs sherpa-onnx", 'Run: uv pip install -e "engine[cpu]"'))
    choice = models.Choice(engine, cfg.stt.model if engine != "whisper" or cfg.stt.model else "large-v3-turbo",
                           "", False)
    if engine in ("qwen3_asr_gpu", "funasr_nano_gpu") and ("whisper" in cfg.stt.model or "/" not in cfg.stt.model):
        from .stt import qwen3

        choice.model = qwen3.DEFAULT_MODEL if engine == "qwen3_asr_gpu" else choice.model
    if engine != "funasr_nano_gpu":
        if models.is_downloaded(choice, cfg.data_dir):
            out.append(Check("Speech model", OK, f"{engine} {choice.model or ''} is downloaded".replace("  ", " ")))
        else:
            mirror = " (from mainland China: set HF_ENDPOINT=https://hf-mirror.com first)"
            out.append(Check("Speech model", WARN, f"{choice.model or engine} is not downloaded yet: the first start "
                             f"downloads about {choice.size_gb:g} GB", "Run: airvibe setup --download" + mirror))
    return out


def check_memory(cfg: Config, gpu_probe: Callable | None = None, ram_gb: float | None = None) -> Check:
    """The configured speech engine against what this computer has (airvibe.models.advise: the same decision as the
    installers): too heavy is a warning (AirVibe switches to a smaller engine when memory is short), below the
    minimum a fail."""
    from . import models
    from .languages import chosen

    gpu = (gpu_probe or models.detect_gpu)()
    a = models.advise(chosen(cfg), "en", gpu, ram_gb=ram_gb)
    ram = a["reason"]["params"].get("ram", 0)
    if not a["supported"]:
        return Check("Memory", FAIL, a["reason"]["text"], "AirVibe needs a computer with more RAM")
    mine = next((e for e in a["engines"] if e["engine"] == cfg.stt.engine), None)
    head = f"{ram:g} GB RAM, tier {a['tier']}; recommended: {a['name']}"
    if mine and mine["status"] == "too_heavy":
        return Check("Memory", WARN, f"{mine['name']}: {mine['warn']['text']} ({head})",
                     "airvibe setup --stt auto --download  (AirVibe switches to a smaller engine when memory is short)")
    return Check("Memory", OK, head if not mine or mine["status"] == "recommended" else
                 f"{head}; {mine['name']} is configured and fits")


MIC_FIX = {
    "win32": ("Windows Settings > System > Sound > Input: choose a microphone; Privacy > Microphone: allow desktop apps.",
              "Privacy & security > Microphone: turn on 'Let desktop apps access your microphone'."),
    "darwin": ("System Settings > Sound > Input: choose a microphone.",
               "System Settings > Privacy & Security > Microphone: allow the terminal or app that runs AirVibe."),
}


def check_microphone(open_it: bool = False) -> Check:
    no_mic, no_access = MIC_FIX.get(sys.platform, ("Connect a microphone (Linux also needs libportaudio2).",
                                                    "Check that this user may record (pactl list sources)."))
    try:
        from .audio.mic import default_mic

        mic = default_mic()
    except Exception as e:  # noqa: BLE001 - no device, or no audio layer (sounddevice / PortAudio missing)
        return Check("Microphone", FAIL, f"no default microphone ({str(e)[:80]})", no_mic)
    if not open_it:
        return Check("Microphone", OK, mic.name)
    try:
        import numpy as np

        from .vibe import PushToTalk, VibeSettings

        ptt = PushToTalk(VibeSettings(max_listen_s=1.5, silence_stop_s=10))
        audio = ptt.record()
        level = float(np.sqrt(np.mean(audio ** 2))) if audio.size else 0.0
    except Exception as e:  # noqa: BLE001
        return Check("Microphone", FAIL, f"{mic.name}: cannot record ({str(e)[:100]})", no_access)
    if level < 1e-4:
        return Check("Microphone", WARN, f"{mic.name}: silence (muted, or the wrong device?)",
                     "Unmute it, or pick the right input in the system's sound settings.")
    return Check("Microphone", OK, f"{mic.name}, level {level:.3f}")


def check_hotkeys(cfg: Config, env=None, engine_running: bool = False) -> list[Check]:
    """The keys that are held (talk, dictation, screenshot) against what this PC does with them
    (airvibe.keyadvice): the input method, Windows' own shortcuts, other dictation tools, shortcuts another
    program registered first. ``env`` is what was found (looked up when None)."""
    from . import keyadvice, settings
    from .vibe import VibeStt

    stt = VibeStt.from_config(cfg.vibe)
    out = []
    from .keys import app_driven

    if app_driven():  # macOS: the app holds the keys (Accessibility), the engine has no hook of its own
        out.append(Check("Key hook", OK, "through the app: it asks for the Accessibility permission on first use "
                         "(System Settings > Privacy & Security > Accessibility)"))
    elif not _has("pynput"):
        return [Check("Hotkeys", FAIL, "pynput is missing: no hold-to-talk or dictation key", "Re-run setup.ps1.")]
    own = [a for a in settings.hotkeys(cfg).values() if a]
    if env is None:  # a running AirVibe holds its own shortcuts: asking then would name them
        env = keyadvice.detect((*keyadvice.APP_SHORTCUTS, *own), probe_shortcuts=not engine_running)
    held = [(k, v, role) for k, v, role in (("ptt_key", stt.ptt_key, "talk"), ("dictate_key", stt.dictate_key, "dictation"),
                                            ("dictate_raw_key", stt.dictate_raw_key, "dictation"),
                                            ("shot_key", stt.shot_key, "screenshot")) if v]
    talk = [h for h in held if h[2] != "screenshot"]
    if not talk:
        out.append(Check("Hotkeys", WARN, "no talk key and no dictation key",
                         "Run: airvibe setup --keys auto  (or set them in the settings window: the gear on the overlay)"))
    else:
        notes = [what for _, v, role in held for what, fix in keyadvice.clashes(v, env, role) if not fix]
        out.append(Check("Hotkeys", OK, ", ".join(f"{k} = {v}" for k, v, _ in held) + "".join(f"; {n}" for n in notes)))
    same = {v for _, v, _ in held if sum(v == w for _, w, _ in held) > 1}
    if same:
        out.append(Check("Hotkeys", FAIL, f"{', '.join(keyadvice.name(v) for v in same)} is set for two things",
                         "Give each its own key: airvibe setup --keys auto"))
    for _, v, role in held:
        for what, fix in keyadvice.clashes(v, env, role):
            if fix:
                out.append(Check(f"Key {keyadvice.name(v)}", WARN, what, fix))
    if env.tools:
        out.append(Check("Other key tools", WARN, "running: " + "; ".join(env.tools),
                         "Make sure none of them listens to the same key as AirVibe (or quit it while you use AirVibe)."))
    if env.taken:
        out.append(Check("Shortcuts", WARN, f"another program holds {', '.join(env.taken)}: AirVibe cannot use "
                         + ("it" if len(env.taken) == 1 else "them"),
                         "Quit the other program, or change the key in the settings window (another AirVibe that "
                         "is running holds the same ones)."))
    return out


def cjk_ime() -> bool:
    """A Chinese or Japanese keyboard layout is installed (Windows registry)."""
    from . import keyadvice

    env = keyadvice.KeyEnv(keyadvice.layouts())
    return env.chinese or env.japanese


def check_t3(workdir: str, cli=None, acp_agents: dict | None = None) -> Check:
    """T3 Code is running and the project folder is one of its projects (its CLI answers both)."""
    from . import t3_driver

    cli = cli or t3_driver.cli_from(acp_agents)
    try:
        if not workdir:
            return Check("T3 Code project", WARN, "no workdir in [vibe]: threads need a project folder",
                         "Run: airvibe setup --agent t3code --workdir <folder>")
        if cli.has_project(workdir):
            return Check("T3 Code project", OK, workdir)
        return Check("T3 Code project", FAIL, f"{workdir} is not a T3 Code project",
                     f'Run: t3 project add "{workdir}"  (or: airvibe setup --agent t3code)')
    except t3_driver.T3Error as e:
        if "No running T3 Code server" in str(e):
            # normal while T3 Code is closed: it only has to run when you talk; the project is checked once it does
            return Check("T3 Code project", WARN, f"not checked: T3 Code is not running ({workdir})",
                         "Start T3 Code (the app, or `t3 serve`) before you talk; run airvibe doctor again to check the project.")
        return Check("T3 Code", FAIL, str(e)[:200], "Start T3 Code (the app, or `t3 serve`), then run this again.")


def check_agent(cfg: Config, t3=None) -> list[Check]:
    vibe = cfg.vibe or {}
    driver = vibe.get("driver", "airvibe")
    out = []
    if driver == "orca":
        from .orca_driver import OrcaCli

        own = str(vibe.get("orca_cli") or "")  # the CLI the engine will use: the configured one first
        exe = own if own and Path(own).exists() else agent_setup.which("orca")
        if not exe:
            return [Check("Orca", FAIL, "the orca CLI was not found", "Install Orca, start it once, or set "
                          "orca_cli in [vibe] to its resources\\bin\\orca.exe.")]
        try:
            bots = agent_setup.orca_bots(OrcaCli(own))
        except Exception as e:  # noqa: BLE001
            return [Check("Orca", FAIL, f"{exe}: {str(e)[:120]}", "Start Orca (the CLI talks to the running app).")]
        hub = vibe.get("orca_hub", "")
        names = [b["name"] for b in bots]
        out.append(Check("Orca", OK, f"{len(bots)} bot(s): {', '.join(names[:6])}"))
        if not hub:
            out.append(Check("Command bot", WARN, "no orca_hub: speech that names no bot opens nothing",
                             "Run: airvibe setup --agent orca"))
        elif hub not in names:
            out.append(Check("Command bot", FAIL, f"orca_hub = {hub!r} is not one of your bots",
                             "Run: airvibe setup --agent orca  (or fix the name in [vibe])"))
        else:
            out.append(Check("Command bot", OK, hub))
        return out
    agent = (vibe.get("agent") or "claude").lower()
    if agent in ("", "claude_code"):
        agent = "claude"
    info = agent_setup.INFO.get(agent)
    if not info:
        return [Check("Agent", WARN, f"agent = {agent!r} (your own ACP agent; not checked)")]
    missing = [e for e in info.exe if not agent_setup.which(e)]
    if agent == "t3code" and missing:  # [vibe.acp_agents] t3code = "<path to t3>" counts as installed
        from . import t3_driver

        if Path(t3_driver.cli_from(vibe.get("acp_agents")).argv[0]).is_file():
            missing = []
    if missing:
        out.append(Check(info.title, FAIL, f"{', '.join(missing)} not found on PATH",
                         f"Install: {info.install}  (then open a new terminal so PATH is fresh)"))
    else:
        out.append(Check(info.title, OK, agent_setup.which(info.exe[0]) or "configured in [vibe.acp_agents]"))
        if agent == "dsh" and (ver := agent_setup.version(info.exe[0])):
            out[-1].detail += f" (version {ver})"
    if agent == "t3code" and not missing:
        app = agent_setup.t3_app()  # the desktop app is one way to have the server running; `t3 serve` is the other
        out[-1].detail += f"; desktop app in {app}" if app else "; no desktop app found (`t3 serve` runs the server)"
        out.append(check_t3(vibe.get("workdir") or "", t3, vibe.get("acp_agents")))
    login = agent_setup.signed_in(agent)
    if login is False and info.login:
        # no agent chosen (setup with -Agent none writes no [vibe] agent key; "claude" is only the default): a sign-in
        # nobody asked for is a warning, not a problem (the speech engine works without an agent)
        if "agent" in vibe:
            out.append(Check(f"{info.title} sign-in", FAIL, "not signed in", f"Run once in a terminal: {info.login}"))
        else:
            out.append(Check(f"{info.title} sign-in", WARN, "not signed in (no agent chosen)",
                             f"Only if you want {info.title} as the agent: {info.login}"))
    elif login is None and info.login:
        out.append(Check(f"{info.title} sign-in", WARN, "cannot tell from here", f"If it fails: {info.login}"))
    return out


def check_fast_model(cfg: Config) -> Check:
    targets = cfg.roles.get("fast") or []
    if not (cfg.vibe or {}).get("dictate_polish", True):
        if targets:  # set up with an API key: the user switches it on (it is billed per use)
            return Check("Clean-up model", OK, f"off; {targets[0].provider} {targets[0].model} is ready",
                         "To use it: the settings window's \"Clean up with AI before typing\", or dictate_polish = true")
        return Check("Clean-up model", OK, "off (dictation types what was heard)")
    if not targets:
        return Check("Clean-up model", WARN, "none: dictation types what was heard",
                     "airvibe setup --agent <yours> picks one (Claude Code sign-in, or GEMINI_API_KEY etc.)")
    t = targets[0]
    if t.provider == "claude_code":
        ok = bool(agent_setup.which("claude"))
        return Check("Clean-up model", OK if ok else FAIL, f"claude_code {t.model}",
                     "" if ok else "Install and sign in to Claude Code, or choose another provider.")
    from .llm.router import PRESETS

    env = t.api_key_env or (PRESETS.get(t.provider) or (None, None, None))[2]
    if env and not os.environ.get(env):
        return Check("Clean-up model", FAIL, f"{t.provider} {t.model}: {env} is not set",
                     f"Set {env} ({how_to_set(env)}, then open a new terminal).")
    return Check("Clean-up model", OK, f"{t.provider} {t.model}")


def check_app(root: Path | None = None) -> Check:
    root = root or Path(__file__).resolve().parents[2]
    app = root / "app"
    if not app.is_dir():
        return Check("Overlay app", OK, "not part of this install")
    if not (app / "node_modules" / "electron").is_dir():
        if sys.platform == "darwin":  # from the clone (needs Node.js) or the .dmg
            return Check("Overlay app", WARN, "not installed in this folder (the engine works without it)",
                         "Install Node.js 18+ and run install.sh again, or use the AirVibe .dmg (docs/en/macos.md).")
        return Check("Overlay app", FAIL, "Electron is not installed", "cd app && npm install  (China: set "
                     "ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/ first)")
    return Check("Overlay app", OK, "Electron installed")


def check_skill(home: Path | None = None, src: Path | None = None, which=None) -> Check:
    """The AirVibe skill for the coding agents that read skills (airvibe.skill)."""
    from . import skill

    src = src or skill.source()
    if src is None:
        return Check("Agent skill", OK, "not part of this build")
    rows = skill.status(home, src, **({"which": which} if which else {}))
    found = [r for r in rows if r["agent_found"]]
    if not found:
        return Check("Agent skill", OK, "no agent that reads skills found (AGENTS.md points others to AGENT_GUIDE.md)")
    bad = [r for r in found if r["state"] in ("missing", "outdated")]
    if bad:
        return Check("Agent skill", WARN, "; ".join(f"{r['agent']}: {r['state']}" for r in bad),
                     "Run: airvibe skill install")
    return Check("Agent skill", OK, "; ".join(f"{r['agent']}: {r['state']}" for r in found))


def run(cfg: Config, port: int | None = None, mic: bool = False) -> list[Check]:
    port_check = check_port(cfg, port)
    checks = [check_python(), check_platform(), check_data_dir(cfg), check_config(cfg), port_check]
    checks += check_packages(cfg)
    checks += check_speech(cfg)
    checks.append(check_memory(cfg))
    checks.append(check_microphone(open_it=mic))
    checks += check_hotkeys(cfg, engine_running="already running" in port_check.detail)
    if sys.platform == "darwin":
        checks.append(Check("Screen context", WARN, "not on macOS: it needs the Screen Recording permission, so "
                            "commands go without the text and picture of the screen", ""))
    checks += check_agent(cfg)
    checks.append(check_fast_model(cfg))
    checks.append(check_skill())
    checks.append(check_app())
    return checks


def report(checks: list[Check], as_json: bool = False) -> int:
    if as_json:
        print(json.dumps([asdict(c) for c in checks], ensure_ascii=False, indent=1))
    else:
        for c in checks:
            print(f"{ICON[c.status]} {c.name}: {c.detail}")
            if c.fix and c.status != OK:
                print(f"    fix: {c.fix}")
        fails = sum(c.status == FAIL for c in checks)
        warns = sum(c.status == WARN for c in checks)
        print(f"\n{fails} problem(s), {warns} warning(s)" if fails or warns else "\nAll good.")
    return 1 if any(c.status == FAIL for c in checks) else 0
