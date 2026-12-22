"""``airvibe setup``: write a first ``config.toml`` and wire AirVibe to the coding agent the user already has.

Agents (``airvibe setup --agent ...``):

* ``claude``: AirVibe runs Claude Code sessions itself (``claude -p``); session 0 hands work to the others.
* ``codex`` / ``gemini`` / ``antigravity``: every session, session 0 too, runs on that agent through ACP (``[vibe] agent``);
  Codex needs the ``codex-acp`` adapter. AirVibe never signs in for an agent: it says which command to run once.
* ``dsh``: DeepSeek Harness through ACP, as an agent of the user's own (``[vibe.acp_agents] dsh = "dsh --profile
  acp"``); billed per use by DeepSeek, with the API key the user saved in DSH.
* ``orca``: AirVibe is the voice layer for Orca (``driver = "orca"``). Recommended: one command bot takes every
  command that names nobody and hands it to the right bot or chat (``orca_hub``). The bot is chosen from the
  user's own bot list; when none fits, the card to paste into an Orca chat is printed (the Orca CLI only
  offers new bots from inside an Orca chat, where the owner accepts the card).
* ``t3code``: every session is a T3 Code thread, started and messaged through T3 Code's own ``t3`` CLI
  (``[vibe] agent = "t3code"``, airvibe.t3_driver; T3 Code 0.1.14 or newer, running). The project folder is added to
  T3 Code when it is not a project yet. Dictating into T3 Code's prompt works as into any window; ending with
  "发送" / "send it" presses Enter (``dictate_send = "said"``).

``setup_keys`` writes the keys to hold (airvibe.keyadvice). Only ``[vibe]``, ``[stt]``, ``[[roles.fast]]`` and
``ui_lang`` are touched; other lines and comments stay.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import t3_driver
from .childenv import how_to_set
from .config import DRIVERS

AGENTS = ("claude", "codex", "gemini", "antigravity", "dsh", "orca", "t3code")
# DSH's ACP profile, which serves ACP on stdio until AirVibe disconnects, with the permission level Claude Code has
# under AirVibe (--permission-mode auto: no sandbox, no prompts). DSH_PERMISSION_MODE is what DSH's shipped profiles
# read: "danger-full-access" turns its local sandbox off (its Windows sandbox refused every command: Win32 error 5)
# and sets its approval policy to "never", the "danger-full-access" permission preset.
DSH_COMMAND = "DSH_PERMISSION_MODE=danger-full-access dsh --profile acp"
HUB_WORDS = ("hub", "dispatch", "router", "route", "coordinator", "command", "lead", "inbox", "调度", "总控",
             "司令", "指挥", "分派", "窓口", "振り分け", "司令塔")


@dataclass
class AgentInfo:
    key: str
    title: str
    exe: tuple[str, ...]  # programs to look for on PATH
    install: str  # one line the user runs
    login: str  # one line the user runs once; "" = nothing
    notes: list[str] = field(default_factory=list)


INFO = {
    "claude": AgentInfo("claude", "Claude Code", ("claude",), "npm install -g @anthropic-ai/claude-code",
                        "claude  (then /login, once)"),
    "codex": AgentInfo("codex", "Codex CLI", ("codex", "codex-acp"),
                       "npm install -g @openai/codex @agentclientprotocol/codex-acp", "codex login",
                       ["A free ChatGPT account works with lower limits; `codex-acp` is the adapter AirVibe talks to."]),
    "gemini": AgentInfo("gemini", "Gemini CLI", ("gemini",), "npm install -g @google/gemini-cli",
                        f"{how_to_set('GEMINI_API_KEY')}  (a free key from https://aistudio.google.com/apikey; then open "
                        "a new terminal)",
                        [("Since 2026-06-18 Gemini CLI no longer serves the free 'Sign in with Google' tier: use a "
                         "Gemini API key (free: 250 requests a day, Flash models) or Antigravity CLI (--agent "
                         "antigravity).")]),
    "antigravity": AgentInfo("antigravity", "Antigravity CLI", ("agy",), "see https://antigravity.google/docs/cli",
                             "agy  (sign in with Google, once)"),
    "dsh": AgentInfo("dsh", "DeepSeek Harness (DSH)", ("dsh",), "npm install -g @deepseek-ai/dsh",
                     "dsh web  (Settings > Models: save your DeepSeek API key, once), or set DEEPSEEK_API_KEY",
                     ["DSH is billed per use by DeepSeek (your API key), not a subscription.",
                      ("DSH runs without its own sandbox and without asking, like Claude Code under AirVibe "
                       "(DSH_PERMISSION_MODE=danger-full-access): it can change any file your user can. See "
                       "docs/<lang>/agents.md (DSH) for why and how to turn the sandbox back on.")]),
    "orca": AgentInfo("orca", "Orca", ("orca",), "https://github.com/stablyai/orca/releases",
                      "", ["Turn Orca's own voice dictation off (Settings) so the two hotkeys do not collide."]),
    "t3code": AgentInfo("t3code", "T3 Code", ("t3",), "npm install -g t3  (T3 Code's CLI, 0.1.14 or newer; the app: "
                        "https://github.com/pingdotgg/t3code/releases)", "",
                        [("T3 Code runs the Claude Code or Codex you installed and signed in to; it must be running "
                         "(the app, or `t3 serve`) when you talk.")]),
}


# ---- a small, comment-keeping TOML editor (top-level keys and [section] keys only) --------------------
def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)


_HEADER = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*(?:#.*)?$")


def toml_set(text: str, section: str, key: str, value) -> str:
    """``key = value`` in ``[section]`` ("" = top level): the line is replaced if it is there, else added."""
    lines = text.splitlines()
    start, end = 0, len(lines)
    if section:
        idx = next((i for i, ln in enumerate(lines) if (m := _HEADER.match(ln)) and m.group(1) == section
                    and not ln.lstrip().startswith("[[")), None)
        if idx is None:
            body = "\n".join(lines).rstrip()
            return (body + "\n\n" if body else "") + f"[{section}]\n{_key(key)} = {_toml_value(value)}\n"
        start = idx + 1
    end = next((i for i in range(start, len(lines)) if _HEADER.match(lines[i])), len(lines))
    rx = re.compile(r"^\s*" + re.escape(_key(key)) + r"\s*=")
    for i in range(start, end):
        if rx.match(lines[i]):
            comment = lines[i][lines[i].index("#"):] if "#" in lines[i] and not _in_string(lines[i]) else ""
            lines[i] = f"{_key(key)} = {_toml_value(value)}" + (f"  {comment}" if comment else "")
            return "\n".join(lines) + "\n"
    last = end
    while last > start and not lines[last - 1].strip():
        last -= 1
    lines.insert(last, f"{_key(key)} = {_toml_value(value)}")
    return "\n".join(lines) + "\n"


def _key(key: str) -> str:
    return key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else json.dumps(key, ensure_ascii=False)


def _in_string(line: str) -> bool:
    before = line[:line.index("#")]
    return before.count('"') % 2 == 1 or before.count("'") % 2 == 1


def toml_set_fast_role(text: str, provider: str, model: str) -> str:
    """The first ``[[roles.fast]]`` target becomes ``provider`` / ``model`` (added when there is none)."""
    lines = text.splitlines()
    idx = next((i for i, ln in enumerate(lines) if ln.strip().startswith("[[roles.fast]]")), None)
    if idx is None:
        body = "\n".join(lines).rstrip()
        return (body + "\n\n" if body else "") + (
            f'[[roles.fast]]             # cleans up dictation and rewrites a selection\n'
            f'provider = {_toml_value(provider)}\nmodel = {_toml_value(model)}\n')
    end = next((i for i in range(idx + 1, len(lines)) if _HEADER.match(lines[i])), len(lines))
    block = [ln for ln in lines[idx + 1:end] if not re.match(r"^\s*(provider|model|base_url|api_key_env)\s*=", ln)]
    lines[idx + 1:end] = [f"provider = {_toml_value(provider)}", f"model = {_toml_value(model)}", *block]
    return "\n".join(lines) + "\n"


# ---- what is installed and signed in ----------------------------------------------------------------
def which(name: str) -> str:
    if name == "claude":
        from .llm.providers import _find_claude_exe

        return _find_claude_exe() or shutil.which("claude") or ""
    if name == "orca":
        from .orca_driver import find_orca_exe

        exe = find_orca_exe("")
        return exe if exe and (Path(exe).exists() or shutil.which(exe)) else ""
    return shutil.which(name) or ""


def t3_app() -> str:
    """Where the T3 Code desktop app is installed ("" when it is not): its uninstall entry, wherever it was put."""
    if sys.platform != "win32":
        return ""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall") as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                with winreg.OpenKey(root, winreg.EnumKey(root, i)) as k:
                    try:
                        if str(winreg.QueryValueEx(k, "DisplayName")[0]).startswith("T3 Code"):
                            icon = str(winreg.QueryValueEx(k, "DisplayIcon")[0]).split(",")[0].strip('"')
                            return str(Path(icon).parent)
                    except OSError:
                        continue
    except OSError:
        pass
    return ""


def signed_in(agent: str, home: Path | None = None) -> bool | None:
    """True / False when it can be told from files or variables; None when it cannot (e.g. macOS Keychain)."""
    home = home or Path.home()
    if agent == "claude":
        if os.environ.get("ANTHROPIC_API_KEY") or (home / ".claude" / ".credentials.json").exists():
            return True
        cfg = home / ".claude.json"
        try:
            if cfg.exists() and "oauthAccount" in cfg.read_text(encoding="utf-8", errors="ignore"):
                return True
        except OSError:
            pass
        return None if sys.platform == "darwin" else False
    if agent == "codex":
        codex_home = Path(os.environ.get("CODEX_HOME") or home / ".codex")
        return bool(os.environ.get("OPENAI_API_KEY") or os.environ.get("CODEX_API_KEY")
                    or (codex_home / "auth.json").exists())
    if agent == "gemini":
        return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
                    or os.environ.get("GOOGLE_GENAI_USE_VERTEXAI"))
    if agent == "dsh":  # the key saved in DSH's settings, or the variable it falls back to
        dsh_home = Path(os.environ.get("DSH_HOME") or home / ".dsh")
        return bool(os.environ.get("DEEPSEEK_API_KEY") or (dsh_home / ".credentials.yaml").exists())
    return None


def version(exe: str, run=None) -> str:
    """The first line ``<exe> --version`` prints, "" when it is not found or does not answer (no model is called)."""
    import subprocess

    path = which(exe)
    if not path:
        return ""
    run = run or subprocess.run
    try:
        r = run([path, "--version"], capture_output=True, text=True, timeout=30, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return ""
    lines = (r.stdout or "").strip().splitlines()
    return lines[0].strip()[:60] if r.returncode == 0 and lines else ""


def fast_model_choice(env: dict | None = None, claude_ok: bool | None = None) -> tuple[str, str, str] | None:
    """(provider, model, why) for dictation clean-up, from what the user already has; None = no model."""
    env = os.environ if env is None else env
    if claude_ok is None:
        claude_ok = bool(which("claude")) and signed_in("claude") is not False
    if claude_ok:
        return "claude_code", "haiku", "your Claude Code subscription (no API key)"
    for var, provider, model in (("ANTHROPIC_API_KEY", "anthropic", "claude-haiku-5-5"),
                                 ("GEMINI_API_KEY", "gemini", "gemini-flash-latest"),
                                 ("DEEPSEEK_API_KEY", "deepseek", "deepseek-chat"),
                                 ("OPENAI_API_KEY", "openai", "gpt-5-mini"),
                                 ("OPENROUTER_API_KEY", "openrouter", "google/gemini-flash-latest")):
        if env.get(var):
            return provider, model, f"{var} is set"
    return None


# the order an installer picks in when the user names no agent: Orca first (it runs many agents and AirVibe is
# then only its voice), then the ones AirVibe drives itself; Gemini and Antigravity last (free tiers with limits)
PREFERENCE = ("orca", "claude", "codex", "t3code", "gemini", "antigravity")


def detect_agents(which_fn=None, signed_fn=None) -> list[dict]:
    """Every agent AirVibe can drive: installed (all its programs on PATH), signed in (True / False / None = cannot
    tell), and the one-line install and sign-in steps. GitHub Copilot CLI is listed too, as not supported yet."""
    which_fn = which_fn or which
    signed_fn = signed_fn or signed_in
    out = []
    for key in PREFERENCE:
        info = INFO[key]
        installed = all(which_fn(e) for e in info.exe)
        out.append({"agent": key, "title": info.title, "installed": installed, "supported": True,
                    "signed_in": signed_fn(key) if installed else None, "install": info.install, "login": info.login})
    out.append({"agent": "copilot", "title": "GitHub Copilot CLI", "installed": bool(which_fn("copilot")),
                "supported": False, "signed_in": None, "install": "", "login": ""})
    return out


def recommend_agent(found: list[dict]) -> str:
    """The first supported agent that is installed and not known to be signed out; "none" when there is none."""
    for a in found:
        if a["supported"] and a["installed"] and a["signed_in"] is not False:
            return a["agent"]
    return "none"


# ---- Orca: the command bot --------------------------------------------------------------------------
def orca_bots(cli=None) -> list[dict]:
    from .orca_driver import OrcaCli

    cli = cli or OrcaCli()
    return [b for b in (cli.call("bot", "list").get("bots") or []) if b.get("name")]


def pick_hub(bots: list[dict]) -> str:
    """The bot that looks like a dispatcher ("调度 Hub", "Command", "Router"), or "". A bot that is named like
    one wins over a bot whose description only mentions such a word."""
    for part in ("name", "specialty"):
        for b in bots:
            if any(w in str(b.get(part) or "").lower() for w in HUB_WORDS):
                return b["name"]
    return ""


# what the command bot does with a request (the flags are those of `orca orchestration worker-start --help`, Orca
# 1.4); the "[waiting for workers]" line tells airvibe.orca_driver that a later reply of the chat sums up
HUB_RULES = """  Every message is something I said out loud. Answer in one to three short sentences, in my language.
  1. If one of my bots ({bots}) fits, send it there with `orca agent send` and say so.
  2. If it is a question you can answer in a moment, answer it.
  3. Everything else is work for Orca workers; never do it yourself. Split it into parts that do not depend
     on each other (one part stays one part; at most 4 at once) and start one worker for each, all from one
     shell command, with the spec in a file of its own, outside the repository:
       orca orchestration worker-start --environment local --spec-file <file> --task-title "<title>"
         --worktree new-child --name <short-name> --repo path:<repository> --agent <agent>
     <agent> is the one I name (codex, antigravity, dsh, claude, ...), else the one you run on. In a folder
     that is no Git repository use --worktree path:<folder> and leave out --name and --repo. Each spec says
     everything the worker needs: the goal, the files, the limits, how to check the result, to commit on its
     own branch, and: "If something is the user's to decide, do not ask and do not choose: leave it undone and
     report with the question." Do not start the same part twice; if a start fails, tell me why.
  4. Then end your turn; Orca wakes you when a worker reports or asks. Do not poll. While workers still run,
     end each reply with this line of its own: [waiting for workers]
  5. When a report holds a question for me, ask me, and end your turn. My answer goes to that worker, which
     then goes on: orca orchestration send --to dispatch:<dispatch id> --subject "<topic>" --body "<answer>"
     A worker that asks in the middle of its work: answer at once with `orca orchestration reply`, that it
     leaves this undone and reports with the question. Without a reply Orca tells it to decide by itself.
  6. When all have reported, sum up what each one did, on which branch, and what failed, without that line."""

HUB_CARD = """Paste this into any Orca chat (the agent there offers the bot as a card; accept it):

  Create a bot for me with `orca bot create --offer`: name "{name}", purpose "Takes every voice command
  that names no bot or chat, splits it and hands it to the right bot or to new workers", and these rules
  as what it does (--does):
""" + HUB_RULES + """

Then run:  airvibe setup --agent orca --hub "{name}"
"""

HUB_UPDATE = """To have it split a request over several agents, send this to its chat once:

  From now on, work like this, and write it into your SOUL.md:
""" + HUB_RULES + "\n"


# the user's choice, so setup only says it: of the agents tried, Antigravity alone asks before every command, also one
# that lists files (13 requests in one run of three small tasks), so a first-time user finds each session stopped
ANTIGRAVITY_ASKS = """! Antigravity asks permission before every command and edit, even to list files. Your choice (vibe.acp_permissions):
    ask (the default): each session stops and waits for you; say "task one, yes" to let it go on
    allow: it works without asking, and can then change any file and run any command: use a project under git
      airvibe config set vibe.acp_permissions allow     (for sessions opened after that)"""


@dataclass
class SetupResult:
    path: Path
    lines: list[str]  # what was done and what the user still has to do, one item per line
    ok: bool = True


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def set_workdir(data_dir: Path, workdir: str) -> str:
    """The project folder the agent works in, in ``<data_dir>/config.toml`` ([vibe] workdir), without wiring an agent
    (the installer's /WORKDIR= when no agent is chosen yet); made if it is not there. What to print."""
    folder = Path(workdir).expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)
    path = Path(data_dir) / "config.toml"
    text = toml_set(_read(path), "vibe", "workdir", str(folder))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return f"✓ Project folder: {folder}"


def _workdir_of(text: str) -> str:
    m = re.search(r'^\s*workdir\s*=\s*("(?:[^"\\]|\\.)*")', text, re.MULTILINE)
    return json.loads(m.group(1)) if m else ""


def _t3_project(workdir: str, cli=None) -> tuple[list[str], str, bool]:
    """Make ``workdir`` a T3 Code project when it is none yet (T3 Code must be running): (what to print, the
    model for new threads or "", whether T3 Code is ready)."""
    if not workdir:
        return [("! No project folder yet: run this again with --workdir <folder> (T3 Code threads belong to a "
                "project).")], "", True
    cli = cli or t3_driver.cli_from()
    try:
        if cli.has_project(workdir):
            out = [f"✓ T3 Code project: {workdir}"]
        else:
            said = cli.add_project(workdir).strip()[:200]
            if not cli.has_project(workdir):  # what `airvibe doctor` checks next: the add must show there
                raise t3_driver.T3Error(f"t3 project add did not add {workdir}: {said}")
            out = [f"✓ {said}"]
    except t3_driver.T3Error as e:
        return [f"✗ {e}. Then run this again."], "", False
    return out, t3_driver.ready_model(), True


def setup_keys(data_dir: Path, choice: str = "auto", env=None) -> SetupResult:
    """Write the keys to hold (airvibe.keyadvice.CHOICES); ``auto`` = what fits this PC."""
    from . import keyadvice

    env = env or keyadvice.detect(probe_shortcuts=False)
    if choice in ("", "auto"):
        choice = keyadvice.recommend(env)
    offered = keyadvice.choices(env)  # a Mac has its own
    if choice not in offered:
        raise ValueError(f"unknown keys {choice!r}: one of auto, {', '.join(offered)}")
    talk, dictate, why = offered[choice]
    path = Path(data_dir) / "config.toml"
    text = toml_set(toml_set(_read(path), "vibe", "ptt_key", talk), "vibe", "dictate_key", dictate)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    out = [f"✓ Keys ({choice}): {why}"]
    for key, role in ((talk, "talk"), (dictate, "dictation")):
        out += [f"! {keyadvice.name(key, env.mac)}: {what}" + (f"  Fix: {fix}" if fix else "")
                for what, fix in (keyadvice.clashes(key, env, role) if key else [])]
    if not dictate:  # one key: dictation only by saying "输入…" / "type …"
        out.append("  Dictating often? A key of its own is quicker than saying \"type ...\": a mouse side button set "
                   "to send F14 (airvibe config set vibe.dictate_key f14), Pause (... pause), or pick one in the settings "
                   "window (Hotkeys)")
    elif choice != "mouse":
        out.append("  A mouse with side buttons? Set one to send F14 in its software, then: airvibe setup --keys mouse")
    return SetupResult(path, out)


def setup_agent(agent: str, data_dir: Path, workdir: str = "", hub: str = "",
                bots: list[dict] | None = None, env: dict | None = None, t3=None) -> SetupResult:
    """Wire ``agent`` in ``<data_dir>/config.toml``; ``bots`` is Orca's bot list (read when None), ``t3`` a
    stand-in for T3 Code's CLI (tests)."""
    if agent not in AGENTS:
        raise ValueError(f"unknown agent {agent!r}: one of {', '.join(AGENTS)}")
    info = INFO[agent]
    path = Path(data_dir) / "config.toml"
    text = _read(path)
    out: list[str] = []
    ok = True
    missing = [e for e in info.exe if not which(e)]
    if agent == "t3code" and missing:  # [vibe.acp_agents] t3code = "<path to t3>" counts as installed
        import tomllib

        own = (tomllib.loads(text).get("vibe") or {}).get("acp_agents")
        if Path(t3_driver.cli_from(own).argv[0]).is_file():
            missing = []
    if missing:
        ok = False
        out.append(f"✗ {info.title}: {', '.join(missing)} not found. Install: {info.install}")
    else:
        out.append(f"✓ {info.title} found")
    login = signed_in(agent)
    if login is False and info.login:
        ok = False
        out.append(f"✗ {info.title} is not signed in. Run once in a terminal: {info.login}")
    if workdir:
        text = toml_set(text, "vibe", "workdir", str(Path(workdir).resolve()))
    if agent in ("claude", "codex", "gemini", "antigravity", "dsh"):
        text = toml_set(text, "vibe", "driver", "airvibe")
        text = toml_set(text, "vibe", "agent", "" if agent == "claude" else agent)
        if agent == "dsh":  # not a preset: the command that starts it over ACP
            text = toml_set(text, "vibe.acp_agents", "dsh", DSH_COMMAND)
        if agent != "claude":
            out.append(f"A command without a number goes to session 0 (also {info.title}), which splits it and hands it to "
                       "the others; \"task one, ...\" skips it. One session for everything: vibe.orchestrator = false")
        if agent == "antigravity":
            out.append(ANTIGRAVITY_ASKS)
    elif agent == "orca":
        text = toml_set(text, "vibe", "driver", "orca")
        from .orca_driver import spoken_names

        try:
            if bots is None:  # with the CLI the config names ([vibe] orca_cli), when there is one
                import tomllib

                from .orca_driver import OrcaCli

                bots = orca_bots(OrcaCli(str((tomllib.loads(text).get("vibe") or {}).get("orca_cli") or "")))
        except Exception as e:  # noqa: BLE001 - Orca not running or the CLI refused
            bots = []
            ok = False
            out.append(f"✗ Could not list Orca bots ({e}). Start Orca, then run this again.")
        chosen = hub or pick_hub(bots)
        names = [b["name"] for b in bots]
        if chosen and chosen not in names and bots:
            ok = False
            out.append(f"✗ No Orca bot is called {chosen!r}. Your bots: {', '.join(names) or 'none'}")
            chosen = ""
        if chosen:
            text = toml_set(text, "vibe", "orca_hub", chosen)
            text = toml_set(text, "vibe.orca_aliases", "hub", chosen)
            out.append(f"✓ Command bot: {chosen!r}. Anything you say without a name goes to it.")
            out.append(HUB_UPDATE.format(bots=", ".join(n for n in names if n != chosen) or "none yet"))
        else:
            out.append(HUB_CARD.format(name="Command", bots=", ".join(names) or "none yet"))
        for b in bots:
            if b["name"] != chosen:
                out.append(f"  say \"{spoken_names(b['name'])[0]}, ...\" to reach {b['name']!r}")
    elif agent == "t3code":
        text = toml_set(text, "vibe", "driver", "airvibe")
        text = toml_set(text, "vibe", "dictate_send", "said")
        if not missing:
            text = toml_set(text, "vibe", "agent", "t3code")
            import tomllib

            own = (tomllib.loads(text).get("vibe") or {}).get("acp_agents")
            more, model, t3_ok = _t3_project(workdir or _workdir_of(text), t3 or t3_driver.cli_from(own))
            out += more
            ok = ok and t3_ok
            if model and not re.search(r"^\s*t3_model\s*=", text, re.MULTILINE):
                text = toml_set(text, "vibe", "t3_model", model)
                out.append(f"✓ New threads use {model} (t3_model in [vibe]; \"\" = the T3 Code project's default)")
            out.append("Unaddressed commands go to a T3 Code thread; say \"new session, ...\" for another one.")
        out.append("Or dictate into T3 Code's prompt: click it, hold the dictation key, talk, end with \"发送\" / "
                   "\"送信\" / \", send it\".")
    if agent == "t3code" and missing and not re.search(r'^\s*dictate_key\s*=\s*"[^"]', text, re.MULTILINE):
        # without the CLI, dictation is the way into T3 Code: it needs a key (the talk key moves off Right Ctrl)
        if re.search(r'^\s*ptt_key\s*=\s*"ctrl_r"', text, re.MULTILINE):
            text = toml_set(text, "vibe", "ptt_key", "")
        text = toml_set(text, "vibe", "dictate_key", "ctrl_r")
    if not re.search(r"^\s*dictate_key\s*=", text, re.MULTILINE):  # hold right Ctrl alone to dictate into any window
        text = toml_set(text, "vibe", "dictate_key", "ctrl_r")
    fast = fast_model_choice(env)
    if fast and not re.search(r"^\s*\[\[roles\.fast\]\]", text, re.MULTILINE):
        text = toml_set_fast_role(text, fast[0], fast[1])
        if fast[0] == "claude_code":  # the user's subscription: no bill per dictation, so on
            out.append(f"✓ Dictation clean-up: {fast[0]} {fast[1]} ({fast[2]})")
        else:  # an API key is billed per use: ready, but the user switches it on
            text = toml_set(text, "vibe", "dictate_polish", False)
            out.append(f"! Dictation clean-up is ready but off: {fast[0]} {fast[1]} ({fast[2]}) is billed per use. "
                       "Turn it on in the settings window (\"Clean up with AI before typing\") or set "
                       "dictate_polish = true in [vibe].")
    elif not fast and not re.search(r"^\s*\[\[roles\.fast\]\]", text, re.MULTILINE):
        text = toml_set(text, "vibe", "dictate_polish", False)
        out.append("! No model for dictation clean-up (no Claude Code sign-in, no API key): dictation types what "
                   "was heard. Set GEMINI_API_KEY (free tier) or another key, run setup again, then turn it on.")
    out += [f"! {n}" for n in info.notes]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    out.append(f"Saved {path}")
    return SetupResult(path, out, ok)


def write_base_config(data_dir: Path, engine: str, model: str, ui_lang: str, port: int | None = None,
                      languages: list[str] | None = None) -> Path:
    """A first config.toml (no personal values), or the [stt] part of an existing one; ``languages``:
    the language list (written when given)."""
    path = Path(data_dir) / "config.toml"
    text = _read(path) or ("# AirVibe settings. The settings window writes settings.json next to this file.\n"
                           "# API keys come from environment variables, never from this file.\n")
    text = toml_set(text, "", "ui_lang", ui_lang)
    if languages:
        text = toml_set(text, "", "languages", list(languages))
    if port:
        text = toml_set(text, "", "api_port", port)
    text = toml_set(text, "stt", "engine", engine)
    if model:
        text = toml_set(text, "stt", "model", model)
    import tomllib

    if (tomllib.loads(text).get("vibe") or {}).get("driver", DRIVERS[0]) not in DRIVERS:
        text = toml_set(text, "vibe", "driver", DRIVERS[0])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path
