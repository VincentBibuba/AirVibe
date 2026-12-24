"""Other coding agents (Gemini CLI, Antigravity CLI, Codex) as vibe sessions, through ACP.

The Agent Client Protocol is JSON-RPC 2.0 over the agent's stdin / stdout, one message per line. AirVibe is
the client: it starts the agent (``gemini --acp``, ``agy acp``, ``codex-acp``), sends ``initialize``, opens
a session with ``session/new`` (or ``session/load`` to continue one after a restart) and sends each command
with ``session/prompt``. While a prompt runs, the agent streams ``session/update`` notifications (its text,
tool calls) and may ask ``session/request_permission`` before it edits or runs something.

Permissions: with ``acp_permissions = "ask"`` (the default) every request is refused, the turn is cancelled
(``session/cancel``: an agent may otherwise keep trying other ways) and what was refused is listed in the
turn's ``vibe_done`` ``denied``, which the hub brings to the user as a permission ask (overlay, voice,
phone), the same way as a Claude Code permission stop. Saying yes to that session ("1号，允许" / "yes")
runs the next turn with permission. ``"allow"`` allows each request once without asking.

Session 0 (``plans``) hands work out and must not change the project: each turn but a "do it yourself" one runs
in the agent's read-only session mode when it has one (Codex "read-only", Gemini CLI "plan"; DSH is started with
``DSH_PERMISSION_MODE=read-only`` for it), and what it asks permission for is refused without ending the turn or asking the user.

AirVibe never signs in for the agent (that could pop a browser): when the agent says it needs a login, the
session reports how to sign in once in a terminal. Everything here runs on the event loop (asyncio
subprocess), so events are never emitted from another thread.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from . import worktrees
from .childenv import child_env, how_to_set

log = logging.getLogger(__name__)
PROTOCOL_VERSION = 1
INIT_TIMEOUT_S = 90.0  # a cold Node start of an agent CLI can take a while
AUTH_REQUIRED = -32000  # ACP error code: the agent needs a login first
CLIENT_VERSION = "0.1.2"  # clientInfo.version (agents validate that it is there)

# Agents that are free to use with a personal account. The command is what an ACP client starts.
ACP_PRESETS = {
    "gemini": "gemini --acp",
    "antigravity": "agy acp",
    "codex": "codex-acp",
    # not ACP: T3 Code's threads are driven through its own CLI (airvibe.t3_driver); listed here so that it is
    # named, found on PATH and kept across restarts like the others
    "t3code": "t3",
}
# What a person may say for each preset (the name itself always counts, case-insensitively)
ACP_SPOKEN = {
    "gemini": ("Gemini", "杰米尼", "ジェミニ"),
    "antigravity": ("Antigravity", "agy", "反重力", "アンチグラビティ"),
    "codex": ("Codex", "コーデックス"),
    "t3code": ("T3 Code", "T3"),
    "dsh": ("DSH", "DeepSeek"),  # not a preset: `airvibe setup --agent dsh` adds it to [vibe.acp_agents]
}
# The one-time sign-in the user does in a terminal (AirVibe never starts it)
LOGIN_HINT = {
    # the free "Login with Google" tier ended on 2026-06-18: a key from AI Studio is the free way now
    "gemini": "set GEMINI_API_KEY for your user (a free key from https://aistudio.google.com/apikey: "
              f"`{how_to_set('GEMINI_API_KEY')}`), then restart AirVibe; a paid Google plan signs in with `gemini` in a terminal",
    "antigravity": "run `agy` in a terminal once and sign in with Google",
    "codex": "run `codex login` in a terminal once and sign in with ChatGPT",
    "t3code": "sign in to Codex or Claude Code once (T3 Code runs the agent you signed in to)",
    "dsh": "run `dsh web` once and save your DeepSeek API key in Settings > Models (or set DEEPSEEK_API_KEY)",
}
# "允许" / "可以。" / "yes" / "go ahead" / "許可します": the user lets the refused step happen (whole start only)
_YES = re.compile(r"^\s*(?:0号，)?(?:允许|可以|同意|批准|准了|没问题|继续|好的?|行|許可(?:します)?|いいよ|いいです|はい|どうぞ"
                  r"|yes|ok(?:ay)?|allow(?:\s+it)?|approved?|go\s+ahead)(?=[\s,，、。.!！]|$)", re.IGNORECASE)


def describe(tool: dict) -> str:
    """What a tool call does, for the board and a permission ask: its title plus the command (or the description,
    or the file) the agent gave in ``rawInput`` when the title does not already say it. DSH titles a shell call
    "pwsh" (kind "other") and puts "git status" only in ``rawInput.command``; its read / edit / write calls are
    titled "read" / "edit" / "write" with the file in ``rawInput.file_path``."""
    title = str(tool.get("title") or "").strip()
    raw = tool.get("rawInput") if isinstance(tool.get("rawInput"), dict) else {}
    cmd = raw.get("command")
    cmd = " ".join(str(c) for c in cmd) if isinstance(cmd, list) else str(cmd or "")
    extra = (cmd or str(raw.get("description") or raw.get("file_path") or raw.get("path") or "")).strip()
    if extra and extra not in title:
        return f"{title}: {extra}" if title else extra
    return title


_READ_ONLY = re.compile(r"read[-_ ]?only", re.IGNORECASE)
_LOOKS = ("read", "search", "think")  # ACP tool kinds that change nothing
MAX_REFUSED = 5  # a planning turn that keeps asking for what it may not do is ended
# Antigravity ends its turn at a refusal without a word (2026-12-17): told once, in the same turn, what it can do
REFUSED_NOTE = """[note] That was refused: while you plan you change nothing and run no commands. Answer the message \
above now: hand the work out in <dispatch to="N"> blocks, or say in a sentence what you need from the user."""


def read_only_mode(modes: list[dict]) -> str:
    """The id of the session mode that only reads: called so ("read-only"), or described so (Gemini CLI's "plan")."""
    for key in ("id", "name", "description"):
        for m in modes:
            if _READ_ONLY.search(str(m.get(key) or "")) and m.get("id"):
                return str(m["id"])
    return ""


class AcpError(RuntimeError):
    """``kind`` names an error the overlay words in the UI language (overlay.err.<kind> in app/src/i18n):
    "agent_missing" (``params``: command), "agent_login", "agent_quota" (``params``: detail, the agent's own words),
    "agent_gone" (its process ended) or "agent_silent"; the message is the English fallback."""

    def __init__(self, message: str, code: int | None = None, kind: str = "", params: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.kind = kind
        self.params = params or {}

    def event(self, name: str) -> dict:
        """The vibe_error the overlay shows."""
        ev = {"type": "vibe_error", "error": f"{name}: {self}"}
        return {**ev, "code": self.kind, "agent_name": name, **self.params} if self.kind else ev


_QUOTA = re.compile(r"quota|usage limit|rate.?limit|too many requests|resource.?exhausted|insufficient.?(?:balance|funds|credit)"
                    r"|out of credits|\b(?:429|402)\b", re.IGNORECASE)
_LOGIN = re.compile(r"authentication (?:is )?required|not (?:logged|signed) in|unauthori[sz]ed|(?:log|sign) ?in again|\b401\b"
                    r"|(?:invalid|incorrect|expired|missing) (?:api.?key|token|credentials)|api key not (?:valid|found)", re.IGNORECASE)
_RETRY = re.compile(r"(?:please )?(?:re)?try (?:again )?(?:in|at|after|on) [^\n]{1,60}", re.IGNORECASE)


def explain(name: str, exc: AcpError) -> AcpError:
    """A failed turn in plain words: out of quota, signed out, or the agent's own message as it is."""
    text = " ".join(str(exc).split())
    if exc.kind:
        return exc
    if _QUOTA.search(text):
        first = re.split(r"(?<=[.!])\s", text, maxsplit=1)[0][:160]
        retry = _RETRY.search(str(exc))
        detail = first + (" " + retry.group(0).strip(" .") if retry and retry.group(0) not in first else "")
        return AcpError(f"its quota is used up for now ({detail})", exc.code, kind="agent_quota", params={"detail": detail})
    if exc.code == AUTH_REQUIRED or _LOGIN.search(text):
        return AcpError(f"not signed in: {LOGIN_HINT.get(name, 'sign in once in a terminal')} (AirVibe does not sign in for you)",
                        AUTH_REQUIRED, kind="agent_login")
    return exc


def agent_commands(configured: dict | None = None) -> dict[str, str | list[str]]:
    """Preset agents plus ``[vibe.acp_agents]`` (name -> command line); a configured name replaces a preset."""
    return {**ACP_PRESETS, **{str(k).lower(): v for k, v in (configured or {}).items() if v}}


def with_model(name: str, command: str | list[str], model: str) -> str | list[str]:
    """The Gemini preset with ``-m <model>`` ([vibe] gemini_model). Left alone: other agents, a command line of the
    user's own ([vibe.acp_agents]), one that names a model, an empty model, and GEMINI_MODEL set for the user."""
    if name != "gemini" or not model or os.environ.get("GEMINI_MODEL") or _words(command) != _words(ACP_PRESETS["gemini"]):
        return command
    return [*_words(command), "-m", model]


_ENV_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*")


def _words(command: str | list[str]) -> list[str]:
    if isinstance(command, str):
        return [a.strip('"') for a in shlex.split(command, posix=False)]
    return [str(a) for a in command]


def command_env(command: str | list[str]) -> dict[str, str]:
    """``NAME=value`` words before the program, as a shell takes them ("DSH_PERMISSION_MODE=danger-full-access dsh
    --profile acp"): set for the agent's process only."""
    env = {}
    for word in _words(command):
        if not _ENV_WORD.fullmatch(word):
            break
        name, _, value = word.partition("=")
        env[name] = value
    return env


def resolve(command: str | list[str]) -> list[str] | None:
    """The argv to start (after any ``NAME=value`` words), with the program found on PATH (a .cmd shim on Windows);
    None if it is not installed."""
    argv = _words(command)
    argv = argv[len(command_env(argv)):]
    if not argv:
        return None
    exe = argv[0] if Path(argv[0]).is_file() else shutil.which(argv[0])
    return [exe, *argv[1:]] if exe else None


def spoken_names(commands: dict[str, str | list[str]]) -> dict[str, str]:
    """Spoken name -> agent name, for the agents that are installed."""
    names: dict[str, str] = {}
    for name, cmd in commands.items():
        if resolve(cmd) is None:
            continue
        for spoken in (name, *ACP_SPOKEN.get(name, ())):
            names.setdefault(spoken, name)
    return names


_SAY = r"(?:让|叫|用|给|跟|请|对|ask\s+|tell\s+|hey\s+|use\s+)?\s*"
_AFTER = r"\s*(?:来|你)?\s*(?:[，,、:：]|说|帮我|帮忙)\s*"  # a separator is required: "Codex 的配置在哪" stays a command


def match_agent(text: str, names: dict[str, str]) -> tuple[str, str] | None:
    """A command that starts with an agent's name ("Gemini，跑一下测试") -> (agent name, the rest)."""
    for spoken in sorted(names, key=len, reverse=True):
        m = re.match(r"^\s*" + _SAY + re.escape(spoken) + _AFTER, text or "", re.IGNORECASE)
        if m and text[m.end():].strip():
            return names[spoken], text[m.end():].strip()
    return None


def is_yes(text: str) -> bool:
    return bool(_YES.match(text or ""))


def _kill_tree(pid: int) -> None:
    """An npm shim starts node under cmd.exe: on Windows kill the whole tree, not only the shim."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], check=False, capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class AcpAgent:
    """One numbered vibe session backed by an ACP agent; quacks like :class:`airvibe.vibe.VibeAgent`."""

    def __init__(self, settings, emit: Callable[[dict], None], name: str, command: str | list[str],
                 system_prompt: str = "", permissions: str = "ask", worktree: str = "") -> None:
        self.settings = settings
        self.emit = emit
        self.name = name  # "gemini", "codex", ...
        self.command = command
        self.system_prompt = system_prompt  # no system prompt option in ACP: it goes before the first command
        self.permissions = permissions  # "ask" | "allow"
        self.worktree = worktree  # non-empty: work in the git worktree of this name (airvibe.worktrees.ensure)
        self.wrap: Callable[[str], str] | None = None
        # session 0: whether it only plans for this command, without changing anything; None: a worker
        self.plans: Callable[[str], bool] | None = None
        self.note = ""
        self.resume_id = ""  # an ACP session to continue (session/load) after an AirVibe restart
        self.session_id = ""
        self.last_result = ""
        self.turn_text = ""
        self.turn_started_at = 0.0
        self.busy = False
        self.denied: list[str] = []  # what the last turn was refused (asked with "ask")
        self._waiting: list[tuple[str, list[bytes] | None]] = []  # commands that came while a turn ran
        self._proc = None
        self._reader: asyncio.Task | None = None
        self._turn: asyncio.Task | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._next_id = 0
        self._caps: dict = {}
        self._primed = False  # the system prompt went out with a first command
        self._allow = False  # this turn may do what it asks permission for
        self._cancelled = False  # this turn was cancelled after a refusal
        self._planning = False  # this turn only plans (``plans``)
        self._refused = 0  # what a planning turn was refused
        self._mode = ""  # the session mode now, the one that only reads, and the agent's own
        self._look_mode = ""
        self._work_mode = ""
        self._tools: dict[str, str] = {}  # this turn's tool calls by id: DSH asks permission with the id alone
        self._running: set[str] = set()  # this turn's tool calls that have not ended
        self._heard = 0.0  # when the agent last sent anything (monotonic)
        self._loading = False  # session/load replays the old conversation: not shown
        self._reply = ""
        self._last_text = ""
        self._counted: int | None = None  # tokens the agent reported for the running turn itself
        self._used = 0  # usage_update: tokens in the session's context now
        self._used_at_start = 0  # ... when this turn started
        self._cost_usd: float | None = None  # usage_update: the session's cost so far, when it is in USD

    # ---- JSON-RPC ----
    def _write(self, msg: dict) -> None:
        if not self._proc or self._proc.stdin is None or self._proc.stdin.is_closing():
            raise AcpError(f"{self.name} is not running")
        self._proc.stdin.write((json.dumps({"jsonrpc": "2.0", **msg}) + "\n").encode("utf-8"))

    async def _rpc(self, method: str, params: dict, timeout: float | None = None) -> dict:
        self._next_id += 1
        rid = self._next_id
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            self._write({"id": rid, "method": method, "params": params})
            await self._proc.stdin.drain()
            return await asyncio.wait_for(fut, timeout) if timeout else await fut
        except TimeoutError as exc:
            raise AcpError(f"{self.name}: no answer to {method}") from exc
        except (ConnectionError, OSError) as exc:
            raise AcpError("it stopped unexpectedly; the next command starts it again", kind="agent_gone") from exc
        finally:
            self._pending.pop(rid, None)

    async def _read(self, proc) -> None:
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            self._heard = time.monotonic()
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if "method" not in msg:  # an answer to one of AirVibe's requests
                fut = self._pending.get(msg.get("id"))
                if fut and not fut.done():
                    err = msg.get("error")
                    if err:
                        data = err.get("data") if isinstance(err.get("data"), dict) else {}
                        more = str(data.get("details") or data.get("message") or "")  # "Internal error" alone says nothing
                        said = str(err.get("message") or err)
                        fut.set_exception(AcpError(f"{said}: {more}" if more and more not in said else said, err.get("code")))
                    else:
                        fut.set_result(msg.get("result") or {})
            elif "id" in msg:  # the agent asks AirVibe something
                self._answer(msg)
            elif msg["method"] == "session/update":
                self._update((msg.get("params") or {}).get("update") or {})
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(AcpError("it stopped unexpectedly; the next command starts it again", kind="agent_gone"))

    def _answer(self, msg: dict) -> None:
        method, params = msg.get("method"), msg.get("params") or {}
        if method == "session/request_permission":
            tool = params.get("toolCall") or {}
            what = " ".join((describe(tool) or self._tools.get(str(tool.get("toolCallId"))) or str(tool.get("kind") or "")
                             or "a tool call").split())[:120]
            options = [o for o in params.get("options") or [] if isinstance(o, dict)]
            choice = next((o for k in ("allow_once", "allow_always") for o in options if o.get("kind") == k), None)
            if self._planning and tool.get("kind") not in _LOOKS:
                # session 0 hands this out instead of doing it: a plain no, and the turn goes on
                self._refused += 1
                log.info("%s may not do this while it plans: %s", self.name, what)
                choice = next((o for o in options if o.get("kind") == "reject_once"), None)
                if self._refused > MAX_REFUSED:
                    self._cancel(params.get("sessionId"))
                    choice = None
            elif not self._allow and not self._planning:
                # refused: the turn ends here and the user is asked. Gemini CLI does not stop on a rejection (it
                # tried other ways until a 300 s check gave up, 2026-12-11), so the turn is cancelled (ACP
                # session/cancel) and the request, like any after a cancel, gets the "cancelled" outcome
                self.denied.append(what)
                choice = None
                self._cancel(params.get("sessionId"))
            outcome = {"outcome": "selected", "optionId": choice["optionId"]} if choice else {"outcome": "cancelled"}
            reply = {"id": msg["id"], "result": {"outcome": outcome}}
        else:  # AirVibe offers no file system or terminal to the agent (it uses its own)
            reply = {"id": msg["id"], "error": {"code": -32601, "message": f"{method} is not supported"}}
        with contextlib.suppress(AcpError, OSError):
            self._write(reply)

    def _cancel(self, sid: str | None) -> None:
        sid = sid or self.session_id
        if sid and not self._cancelled:
            self._cancelled = True
            with contextlib.suppress(AcpError, OSError):
                self._write({"method": "session/cancel", "params": {"sessionId": sid}})

    def _update(self, up: dict) -> None:
        if up.get("sessionUpdate") == "current_mode_update":
            self._mode = str(up.get("currentModeId") or self._mode)
        if self._loading or not self.busy:
            return
        kind = up.get("sessionUpdate")
        content = up.get("content") or {}
        if kind == "usage_update":  # ACP: {used, size, cost?: {amount, currency}}
            with contextlib.suppress(TypeError, ValueError):
                self._used = int(up.get("used") or 0)
            cost = up.get("cost") if isinstance(up.get("cost"), dict) else {}
            if str(cost.get("currency") or "").upper() == "USD":
                with contextlib.suppress(TypeError, ValueError):
                    self._cost_usd = float(cost["amount"])
        elif kind == "agent_message_chunk" and content.get("type") == "text" and content.get("text"):
            self._reply += content["text"]
            self.emit({"type": "vibe_text", "text": self._reply})
        elif kind == "tool_call_update" and up.get("status") in ("completed", "failed"):
            self._running.discard(str(up.get("toolCallId")))
        elif kind == "tool_call":
            if up.get("status") not in ("completed", "failed"):
                self._running.add(str(up.get("toolCallId")))
            self._tools[str(up.get("toolCallId"))] = describe(up)
            if self._reply.strip():  # text before a tool call is narration; the next text replaces it
                self.turn_text += self._reply.strip() + "\n"
                self._last_text = self._reply.strip()
            self._reply = ""
            kind, title = str(up.get("kind") or ""), str(up.get("title") or "").strip()
            if kind in ("", "other") and title:  # "other: pwsh" says nothing: the tool's name, then its command
                kind, detail = title, describe({**up, "title": ""})
            else:
                detail = describe(up)
            if not detail:
                detail = next((str(loc.get("path")) for loc in up.get("locations") or [] if isinstance(loc, dict)), "")
            self.emit({"type": "vibe_tool", "name": kind or "tool", "detail": " ".join(detail.split())[:90]})

    # ---- the session ----
    def _process_env(self) -> dict[str, str]:
        """The variables of the agent's command. DSH has no session modes and keeps what a session was opened with, so
        session 0's only reads; what it asks for is allowed while it does something itself (``_full_access``)."""
        env = command_env(self.command)
        if self.plans is not None and (self.name == "dsh" or "DSH_PERMISSION_MODE" in env):
            env["DSH_PERMISSION_MODE"] = "read-only"
        return env

    def _full_access(self) -> bool:
        """The user's own command gives DSH full access (``airvibe setup --agent dsh`` writes it so)."""
        return command_env(self.command).get("DSH_PERMISSION_MODE") == "danger-full-access"

    def _take_modes(self, opened: dict) -> None:
        """The session modes in the answer to session/new, load or resume."""
        modes = opened.get("modes") if isinstance(opened.get("modes"), dict) else {}
        known = [m for m in modes.get("availableModes") or [] if isinstance(m, dict) and m.get("id")]
        self._mode = str(modes.get("currentModeId") or "")
        self._look_mode = read_only_mode(known)
        if self._mode != self._look_mode:
            self._work_mode = self._mode
        elif not self._work_mode:  # continued after a restart, still in the mode session 0 planned in
            ids = [str(m["id"]) for m in known if m["id"] != self._look_mode]
            self._work_mode = next((i for i in ("agent", "default") if i in ids), ids[0] if ids else "")

    async def _set_mode(self, sid: str) -> None:
        want = self._look_mode if self._planning else self._work_mode
        if self.plans is None or not want or want == self._mode:
            return
        await self._rpc("session/set_mode", {"sessionId": sid, "modeId": want}, timeout=INIT_TIMEOUT_S)
        self._mode = want

    async def _ensure(self) -> str:
        if self._proc and self._proc.returncode is None and self.session_id:
            return self.session_id
        # after a restart of AirVibe (resume_id) or of the agent (session_id): continue the same conversation
        self.resume_id = self.resume_id or self.session_id
        await self._stop()
        argv = resolve(self.command)
        if argv is None:
            raise AcpError(f"{self.name} is not installed ({self.command})", kind="agent_missing",
                           params={"command": self.command if isinstance(self.command, str) else " ".join(self.command)})
        cwd = self.settings.cwd
        if self.worktree:
            path = await asyncio.to_thread(worktrees.ensure, cwd, self.worktree)
            if path is None:
                self.worktree = ""
            else:
                cwd = str(path)
        self._proc = await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            cwd=cwd, limit=1 << 24,
            env=child_env(NO_BROWSER="true", **self._process_env()))  # never a browser login from here
        self._reader = asyncio.ensure_future(self._read(self._proc))
        init = await self._rpc("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
            "clientInfo": {"name": "airvibe", "title": "AirVibe", "version": CLIENT_VERSION}}, timeout=INIT_TIMEOUT_S)
        self._caps = init.get("agentCapabilities") or {}
        sid = ""
        if self.resume_id and self._continues():
            self._loading = True
            try:
                self._take_modes(await self._rpc(self._continues(), {"sessionId": self.resume_id, "cwd": cwd,
                                                                     "mcpServers": []}, timeout=INIT_TIMEOUT_S))
                sid, self._primed = self.resume_id, True
            except AcpError:
                log.info("%s could not continue session %s; starting a new one", self.name, self.resume_id)
            finally:
                self._loading = False
        self.resume_id = ""
        if not sid:
            try:
                opened = await self._rpc("session/new", {"cwd": cwd, "mcpServers": []}, timeout=INIT_TIMEOUT_S)
                sid = str(opened.get("sessionId") or "")
                self._take_modes(opened)
            except AcpError as exc:
                if "auth" in str(exc).lower() and not exc.kind:
                    exc.code = AUTH_REQUIRED
                raise explain(self.name, exc) from exc
            if not sid:
                raise AcpError(f"{self.name} opened no session")
            self._primed = False
        self.session_id = sid
        self.emit({"type": "vibe_session", "id": sid, "cwd": cwd, "billing": "acp", "backend": self.name,
                   "worktree": self.worktree})
        return sid

    def _continues(self) -> str:
        """The request that goes on with an earlier conversation, "" when the agent has none (DSH: session/resume)."""
        if self._caps.get("loadSession"):
            return "session/load"
        return "session/resume" if (self._caps.get("sessionCapabilities") or {}).get("resume") is not None else ""

    async def send(self, text: str, images: list[bytes] | None = None) -> None:
        """One command; ``images`` (JPEG screenshots) go along when the agent takes images."""
        text = text.strip()
        if not text:
            return
        if self.busy:  # one prompt at a time per ACP session: this one runs after the current turn
            self._waiting.append((text, images))
            return
        self.busy = True
        self._reply, self._last_text, self.turn_text = "", "", ""
        self._used_at_start = self._used
        self.turn_started_at = time.time()
        started = time.monotonic()
        self.emit({"type": "vibe_user", "text": text, **({"images": len(images)} if images else {})})
        self.emit({"type": "vibe_state", "state": "working"})
        content = self.wrap(text) if self.wrap else text
        allowed_now = self.permissions == "allow" or bool(self.denied and is_yes(text)) or self._full_access()
        if self.denied and is_yes(text) and self.permissions != "allow":
            content = ("[note] The user allowed what was refused in your last turn: " + "; ".join(self.denied)
                       + ". Do it now.\n\n" + content)
        self._planning = bool(self.plans and self.plans(text) and not (self.denied and is_yes(text)))
        self.denied, self._refused, self._tools, self._running = [], 0, {}, set()
        if self.note:
            content, self.note = f"{self.note}\n\n{content}", ""
        try:
            sid = await self._ensure()
            await self._set_mode(sid)
        except (AcpError, OSError) as exc:
            log.warning("%s could not start: %s", self.name, exc)
            await self.close()
            self.emit(exc.event(self.name) if isinstance(exc, AcpError)
                      else {"type": "vibe_error", "error": f"{self.name}: {exc}"})
            self.emit({"type": "vibe_state", "state": "idle"})
            await self._next()  # a command that came meanwhile is not left waiting
            return
        if self.system_prompt and not self._primed:
            content = f"{self.system_prompt}\n\n{content}"
        self._primed = True
        blocks: list[dict] = []
        if images and (self._caps.get("promptCapabilities") or {}).get("image"):
            blocks = [{"type": "image", "mimeType": "image/jpeg", "data": base64.b64encode(b).decode("ascii")}
                      for b in images]
        elif images:
            content += f"\n\n[{len(images)} screenshot(s) not sent: this agent takes no images]"
        blocks.append({"type": "text", "text": content})
        self._allow, self._cancelled = allowed_now, False
        self._turn = asyncio.ensure_future(self._prompt(sid, blocks, started))

    SILENT_S = 900.0  # an agent that sends nothing this long, with no tool call of its own running, is stuck

    async def _ask_agent(self, sid: str, blocks: list[dict]) -> dict:
        """session/prompt: as long as the agent works, however long its commands run."""
        self._heard = time.monotonic()
        turn = asyncio.ensure_future(self._rpc("session/prompt", {"sessionId": sid, "prompt": blocks}))
        try:
            while not (await asyncio.wait({turn}, timeout=min(self.SILENT_S / 4, 30)))[0]:
                if time.monotonic() - self._heard > self.SILENT_S and not self._running:
                    raise AcpError("no sign of life for a long time, so it was stopped; the next command starts it again",
                                   kind="agent_silent")
            res = turn.result()
            used = (res.get("usage") or {}).get("totalTokens") if isinstance(res.get("usage"), dict) else None
            if isinstance(used, int | float) and used > 0:
                self._counted = (self._counted or 0) + int(used)
            return res
        finally:
            turn.cancel()

    async def _prompt(self, sid: str, blocks: list[dict], started: float) -> None:
        self._counted = None
        try:
            res = await self._ask_agent(sid, blocks)
            if self._planning and self._refused and not self._reply.strip() and "<dispatch" not in self.turn_text:
                self._refused, self._cancelled = 0, False
                res = await self._ask_agent(sid, [{"type": "text", "text": REFUSED_NOTE}])
        except AcpError as exc:
            if exc.kind in ("agent_gone", "agent_silent"):
                await self._stop()
            self.busy = False
            self.emit(explain(self.name, exc).event(self.name))
            self.emit({"type": "vibe_state", "state": "idle"})
            await self._next()
            return
        stop = res.get("stopReason") or "end_turn"
        final = self._reply.strip() or self._last_text
        self.turn_text += self._reply.strip()
        self.busy = False
        # a turn that ends on a refused step has no text of its own (Antigravity with acp_permissions = "ask"): say
        # what was refused rather than "(end_turn)"
        refused = f"(refused: {'; '.join(self.denied[:5])})" if self.denied else ""
        self.last_result = final or refused or f"({stop})"
        # cancelled by AirVibe after a refusal: it stopped to ask, it did not fail
        ok = stop == "end_turn" or (stop == "cancelled" and self._cancelled)
        self.emit({"type": "vibe_done", "result": self.last_result[:4000], "ok": ok,
                   "ms": round((time.monotonic() - started) * 1000), "cost_usd": self._cost_usd,
                   "tokens": self._turn_tokens(),
                   "denied": self.denied[:5], "backend": self.name})
        self.emit({"type": "vibe_state", "state": "idle"})
        await self._next()

    def _turn_tokens(self) -> int | None:
        """This turn's tokens: the agent's own count in the prompt's answer (Codex, Antigravity, Gemini CLI: every
        request of the turn, cached input included, as Claude Code counts), else how much its context grew (DSH sends
        only ``usage_update`` ``used``, so this is less than what it read). None when it sent neither."""
        if self._counted:
            return self._counted
        grown = self._used - self._used_at_start
        return grown if grown > 0 else None

    async def _next(self) -> None:
        if self._waiting and not self.busy:
            await self.send(*self._waiting.pop(0))

    async def close(self) -> None:
        """Stop the agent process; ``session_id`` stays, so the next command continues that conversation."""
        if self._turn and not self._turn.done() and self._turn is not asyncio.current_task():
            self._turn.cancel()
        self._turn = None
        was_busy = self.busy
        await self._stop()
        if was_busy:  # an idle one (release) may have got a command meanwhile: that turn goes on
            self.busy = False

    async def release(self) -> bool:
        """End the process of an idle session; the next command continues its conversation. False: nothing to end, or
        the agent cannot load a conversation again (it keeps its process)."""
        alive = self._proc is not None and self._proc.returncode is None
        if self.busy or not alive or not self.session_id or not self._continues():
            return False
        await self.close()
        return True

    async def _stop(self) -> None:
        """End the agent process (a turn in progress gets an error from the reader)."""
        # taken first: a command that comes meanwhile starts a process, a reader and requests of its own
        proc, self._proc = self._proc, None
        reader, self._reader = self._reader, None
        pending, self._pending = self._pending, {}
        if reader:
            reader.cancel()
        if proc and proc.returncode is None:
            with contextlib.suppress(OSError, AttributeError):
                proc.stdin.close()
            await asyncio.to_thread(_kill_tree, proc.pid)
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.kill()
            with contextlib.suppress(TimeoutError, ProcessLookupError, OSError):
                await asyncio.wait_for(proc.wait(), timeout=5)  # let the transport close cleanly
        for fut in pending.values():
            if not fut.done():
                fut.set_exception(AcpError(f"{self.name} stopped"))
