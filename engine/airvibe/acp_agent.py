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
from .childenv import child_env

log = logging.getLogger(__name__)
PROTOCOL_VERSION = 1
INIT_TIMEOUT_S = 90.0  # a cold Node start of an agent CLI can take a while
AUTH_REQUIRED = -32000  # ACP error code: the agent needs a login first
CLIENT_VERSION = "0.0.1"  # clientInfo.version (agents validate that it is there)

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
    "gemini": "set GEMINI_API_KEY for your user (a free key from https://aistudio.google.com/apikey: `setx "
              "GEMINI_API_KEY <key>`), then restart AirVibe; a paid Google plan signs in with `gemini` in a terminal",
    "antigravity": "run `agy` in a terminal once and sign in with Google",
    "codex": "run `codex login` in a terminal once and sign in with ChatGPT",
    "t3code": "sign in to Codex or Claude Code once (T3 Code runs the agent you signed in to)",
    "dsh": "run `dsh web` once and save your DeepSeek API key in Settings > Models (or set DEEPSEEK_API_KEY)",
}
# "允许" / "可以。" / "yes" / "go ahead" / "許可します": the user lets the refused step happen (whole start only)
_YES = re.compile(r"^\s*(?:允许|可以|同意|批准|准了|没问题|继续|好的?|行|許可(?:します)?|いいよ|いいです|はい|どうぞ"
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


class AcpError(RuntimeError):
    """``kind`` names an error the overlay words in the UI language (overlay.err.<kind> in app/src/i18n):
    "agent_missing" (``params``: command) or "agent_login"; the message is the English fallback."""

    def __init__(self, message: str, code: int | None = None, kind: str = "", params: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.kind = kind
        self.params = params or {}

    def event(self, name: str) -> dict:
        """The vibe_error the overlay shows."""
        ev = {"type": "vibe_error", "error": f"{name}: {self}"}
        return {**ev, "code": self.kind, "agent_name": name, **self.params} if self.kind else ev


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
        self._loading = False  # session/load replays the old conversation: not shown
        self._reply = ""
        self._last_text = ""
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
            raise AcpError(f"{self.name} exited") from exc
        finally:
            self._pending.pop(rid, None)

    async def _read(self, proc) -> None:
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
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
                        fut.set_exception(AcpError(str(err.get("message") or err), err.get("code")))
                    else:
                        fut.set_result(msg.get("result") or {})
            elif "id" in msg:  # the agent asks AirVibe something
                self._answer(msg)
            elif msg["method"] == "session/update":
                self._update((msg.get("params") or {}).get("update") or {})
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(AcpError(f"{self.name} exited"))

    def _answer(self, msg: dict) -> None:
        method, params = msg.get("method"), msg.get("params") or {}
        if method == "session/request_permission":
            tool = params.get("toolCall") or {}
            what = " ".join((describe(tool) or str(tool.get("kind") or "") or "a tool call").split())[:120]
            options = [o for o in params.get("options") or [] if isinstance(o, dict)]
            choice = next((o for k in ("allow_once", "allow_always") for o in options if o.get("kind") == k), None)
            if not self._allow:
                # refused: the turn ends here and the user is asked. Gemini CLI does not stop on a rejection (it
                # tried other ways until a 300 s check gave up, 2026-12-11), so the turn is cancelled (ACP
                # session/cancel) and the request, like any after a cancel, gets the "cancelled" outcome
                self.denied.append(what)
                choice = None
                sid = params.get("sessionId") or self.session_id
                if sid and not self._cancelled:
                    self._cancelled = True
                    with contextlib.suppress(AcpError, OSError):
                        self._write({"method": "session/cancel", "params": {"sessionId": sid}})
            outcome = {"outcome": "selected", "optionId": choice["optionId"]} if choice else {"outcome": "cancelled"}
            reply = {"id": msg["id"], "result": {"outcome": outcome}}
        else:  # AirVibe offers no file system or terminal to the agent (it uses its own)
            reply = {"id": msg["id"], "error": {"code": -32601, "message": f"{method} is not supported"}}
        with contextlib.suppress(AcpError, OSError):
            self._write(reply)

    def _update(self, up: dict) -> None:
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
        elif kind == "tool_call":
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
            env=child_env(NO_BROWSER="true", **command_env(self.command)))  # never a browser login from here
        self._reader = asyncio.ensure_future(self._read(self._proc))
        init = await self._rpc("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
            "clientInfo": {"name": "airvibe", "title": "AirVibe", "version": CLIENT_VERSION}}, timeout=INIT_TIMEOUT_S)
        self._caps = init.get("agentCapabilities") or {}
        sid = ""
        if self.resume_id and self._caps.get("loadSession"):
            self._loading = True
            try:
                await self._rpc("session/load", {"sessionId": self.resume_id, "cwd": cwd, "mcpServers": []},
                                timeout=INIT_TIMEOUT_S)
                sid, self._primed = self.resume_id, True
            except AcpError:
                log.info("%s could not continue session %s; starting a new one", self.name, self.resume_id)
            finally:
                self._loading = False
        self.resume_id = ""
        if not sid:
            try:
                sid = str((await self._rpc("session/new", {"cwd": cwd, "mcpServers": []},
                                           timeout=INIT_TIMEOUT_S)).get("sessionId") or "")
            except AcpError as exc:
                if exc.code == AUTH_REQUIRED or "auth" in str(exc).lower():
                    hint = LOGIN_HINT.get(self.name, "sign in once in a terminal")
                    raise AcpError(f"not signed in: {hint} (AirVibe does not sign in for you)",
                                   AUTH_REQUIRED, kind="agent_login") from exc
                raise
            if not sid:
                raise AcpError(f"{self.name} opened no session")
            self._primed = False
        self.session_id = sid
        self.emit({"type": "vibe_session", "id": sid, "cwd": cwd, "billing": "acp", "backend": self.name,
                   "worktree": self.worktree})
        return sid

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
        allowed_now = self.permissions == "allow" or bool(self.denied and is_yes(text))
        if self.denied and allowed_now and self.permissions != "allow":
            content = ("[note] The user allowed what was refused in your last turn: " + "; ".join(self.denied)
                       + ". Do it now.\n\n" + content)
        self.denied = []
        if self.note:
            content, self.note = f"{self.note}\n\n{content}", ""
        try:
            sid = await self._ensure()
        except (AcpError, OSError) as exc:
            log.warning("%s could not start: %s", self.name, exc)
            await self.close()
            self.emit(exc.event(self.name) if isinstance(exc, AcpError)
                      else {"type": "vibe_error", "error": f"{self.name}: {exc}"})
            self.emit({"type": "vibe_state", "state": "idle"})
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

    async def _prompt(self, sid: str, blocks: list[dict], started: float) -> None:
        try:
            res = await self._rpc("session/prompt", {"sessionId": sid, "prompt": blocks})
        except AcpError as exc:
            self.busy = False
            self.emit({"type": "vibe_error", "error": f"{self.name}: {exc}"})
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
        """This turn's tokens: how much the agent's context grew during it (ACP ``usage_update`` ``used``; the
        prompt response carries no usage). None when the agent sent no usage_update this turn."""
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
        if self.busy or not alive or not self.session_id or not self._caps.get("loadSession"):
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
