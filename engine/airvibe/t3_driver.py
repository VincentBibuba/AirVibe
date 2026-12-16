"""AirVibe as the voice for T3 Code: each numbered vibe session is a T3 Code thread.

T3 Code (https://github.com/pingdotgg/t3code) runs the coding agents the user signed in to (Codex, Claude Code
and others) behind a local server. Since 0.1.14 its ``t3`` CLI can start and message threads on the running
server (the desktop app, or ``t3 serve``):

    t3 thread start <project folder> - --wait --json      a new thread; the message comes on stdin
    t3 thread send <thread id> - --wait --json            the next turn of a thread

Both print ``{"threadId", "status", "reply", "error"}`` when the turn ends. ``[vibe] agent = "t3code"`` runs
every session this way: "new session, …" starts a thread, "2号，…" talks to thread 2, the reply comes back to the
overlay and conversation mode reads it; the thread shows in T3 Code's own window like any other. The project is
the one that holds ``[vibe] workdir`` (``t3 project add <folder>`` once); the agent and model are the project's
default, or ``[vibe] t3_model = "codex/<model>"``. AirVibe only calls the CLI: it never types into T3 Code's window.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from .childenv import child_env

log = logging.getLogger(__name__)
NAME = "t3code"  # the agent's name in [vibe] agent and in the hub's list of agents
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TURN_TIMEOUT_S = 3600
# what the CLI says -> what the user has to do (the CLI's own sentence is shown too)
HINTS = (
    ("No running T3 Code server", "start T3 Code (the app, or `t3 serve`)"),
    ("No T3 Code project matches", "add the folder once: t3 project add \"{workdir}\""),
    ("has no default model", ("set t3_model = \"codex/<model>\" (or \"claudeAgent/<model>\") in [vibe], or pick a "
                             "default model for the project in T3 Code")),
)


class T3Error(RuntimeError):
    pass


def home() -> Path:
    """T3 Code's data folder (``T3CODE_HOME``, else ``~/.t3``)."""
    return Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3")


def ready_model(base: Path | None = None) -> str:
    """``provider/model`` of the first agent T3 Code found installed and signed in (from its own status cache;
    "" when there is none or the files are not what this expects)."""
    for provider in ("codex", "claudeAgent"):
        try:
            data = json.loads(((base or home()) / "caches" / f"{provider}.json").read_text(encoding="utf-8"))
            models = [str(m.get("slug") or m.get("id") or m.get("name") or "") if isinstance(m, dict) else str(m)
                      for m in data.get("models") or []]
            models = [m for m in models if m]
            if data.get("status") == "ready" and (data.get("auth") or {}).get("status") == "authenticated" and models:
                return f"{provider}/{next((m for m in models if 'sonnet' in m), models[0])}"
        except (OSError, ValueError, AttributeError):
            continue
    return ""


class T3Cli:
    """Thin, blocking wrapper over the ``t3`` CLI (call it from a thread)."""

    def __init__(self, argv: list[str], runner: Callable[..., subprocess.CompletedProcess] | None = None) -> None:
        self.argv = argv  # the program and the arguments that always go first (airvibe.acp_agent.resolve)
        self._run = runner or subprocess.run

    def call(self, *args: str, message: str | None = None, timeout: float = 60, workdir: str = "") -> tuple[int, dict | str]:
        """(exit code, the JSON it printed or its text). A message goes in on stdin, as UTF-8."""
        try:
            p = self._run([*self.argv, *args], input=None if message is None else message.encode("utf-8"),
                          capture_output=True, timeout=timeout, creationflags=NO_WINDOW, env=child_env())
        except FileNotFoundError as exc:
            raise T3Error("the t3 command was not found: install it (npm i -g t3) or set [vibe.acp_agents] t3code") from exc
        except subprocess.TimeoutExpired as exc:
            raise T3Error(f"t3 {' '.join(args[:2])} timed out") from exc
        out = (p.stdout or b"").decode("utf-8", "replace").strip()
        try:
            data = json.loads(out)
        except ValueError:
            data = None
        if isinstance(data, (dict, list)):
            return p.returncode, data if isinstance(data, dict) else {"items": data}
        text = out or (p.stderr or b"").decode("utf-8", "replace").strip() or f"t3 exited with {p.returncode}"
        for needle, hint in HINTS:
            if needle in text:
                raise T3Error(f"{text[:300]} ({hint.format(workdir=workdir)})")
        return p.returncode, text

    def turn(self, thread: str, message: str, workdir: str, model: str = "") -> dict:
        """One message to ``thread`` (a new thread in ``workdir``'s project when empty), waiting for the reply."""
        if thread:
            args = ["thread", "send", thread, "-"]
        else:
            args = ["thread", "start", workdir, "-"]
            provider, _, slug = model.partition("/")
            if provider and slug:
                args += ["--provider", provider, "--model", slug]
        code, out = self.call(*args, "--wait", "--json", message=message, timeout=TURN_TIMEOUT_S, workdir=workdir)
        if not isinstance(out, dict):
            raise T3Error(str(out)[:300])
        return {**out, "exit": code}

    def has_project(self, workdir: str) -> bool:
        """Whether T3 Code knows ``workdir`` as a project. Anything but a list or "no project matches" (the CLI
        failing to start, for one) raises: it says nothing about the folder."""
        try:
            code, out = self.call("thread", "list", "--project", workdir, "--json", workdir=workdir)
        except T3Error as e:
            if "No T3 Code project matches" in str(e):
                return False
            raise
        if isinstance(out, str) or code != 0:
            raise T3Error(f"t3 thread list: {str(out)[:300]}")
        return True

    def add_project(self, workdir: str) -> str:
        """Add ``workdir`` as a project; what the CLI said. A failure (non-zero exit) raises with its words."""
        code, out = self.call("project", "add", workdir, workdir=workdir)
        text = out if isinstance(out, str) else json.dumps(out)
        if code != 0:
            raise T3Error(f"t3 project add: {text[:300]}")
        return text


def cli_from(acp_agents: dict | None = None) -> T3Cli:
    """The CLI as configured: ``[vibe.acp_agents] t3code = "<path or command>"``, else ``t3`` on PATH."""
    from .acp_agent import agent_commands, resolve

    return T3Cli(resolve(agent_commands(acp_agents)[NAME]) or ["t3"])


class T3Agent:
    """One numbered vibe session backed by a T3 Code thread; quacks like :class:`airvibe.vibe.VibeAgent`."""

    def __init__(self, settings, emit: Callable[[dict], None], cli: T3Cli, shot_dir: Path | None = None) -> None:
        self.settings = settings
        self.emit = emit
        self.cli = cli
        self.shot_dir = shot_dir
        self.name = NAME
        self.worktree = ""  # T3 Code manages worktrees itself
        self.wrap: Callable[[str], str] | None = None
        self.note = ""
        self.resume_id = ""  # the thread to keep using after an AirVibe restart
        self.session_id = ""
        self.last_result = ""
        self.turn_text = ""
        self.turn_started_at = 0.0
        self.busy = False
        self._proc = None  # no process of AirVibe's own
        self._waiting: list[tuple[str, list[bytes] | None]] = []  # commands that came while a turn ran
        self._turn: asyncio.Task | None = None

    async def send(self, text: str, images: list[bytes] | None = None) -> None:
        text = text.strip()
        if not text:
            return
        if self.busy:  # one turn at a time per thread: this one runs after the current turn
            self._waiting.append((text, images))
            return
        self.busy = True
        self.turn_text = ""
        self.turn_started_at = time.time()
        self.emit({"type": "vibe_user", "text": text, **({"images": len(images)} if images else {})})
        self.emit({"type": "vibe_state", "state": "working"})
        content = self.wrap(text) if self.wrap else text
        if self.note:
            content, self.note = f"{self.note}\n\n{content}", ""
        content += self._attach(images or [])
        self._turn = asyncio.ensure_future(self._run(content, time.monotonic()))

    def _attach(self, images: list[bytes]) -> str:
        """The CLI takes no pictures: screenshots are saved and the message names the files."""
        if not images or not self.shot_dir:
            return ""
        self.shot_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        paths = []
        for i, jpeg in enumerate(images, 1):
            p = self.shot_dir / f"{stamp}-{i}.jpg"
            p.write_bytes(jpeg)
            paths.append(f"[screenshot] {p}")
        return "\n\n" + "\n".join(paths)

    async def _run(self, content: str, started: float) -> None:
        thread = self.session_id or self.resume_id
        try:
            out = await asyncio.to_thread(self.cli.turn, thread, content, self.settings.cwd,
                                          getattr(self.settings, "t3_model", ""))
        except T3Error as exc:
            self.busy = False
            self.emit({"type": "vibe_error", "error": f"T3 Code: {exc}"})
            self.emit({"type": "vibe_state", "state": "idle"})
            return
        if out.get("threadId") and out["threadId"] != self.session_id:
            self.session_id, self.resume_id = out["threadId"], ""
            self.emit({"type": "vibe_session", "id": self.session_id, "cwd": self.settings.cwd, "billing": "t3code",
                       "backend": NAME})
        self.busy = False
        reply = str(out.get("reply") or "")
        needs_you = out.get("exit") == 2  # the thread waits for an answer (a question or an approval)
        error = out.get("error")
        if error and not reply:
            reply = error if isinstance(error, str) else json.dumps(error, ensure_ascii=False)
        self.last_result = self.turn_text = reply
        if reply:
            self.emit({"type": "vibe_text", "text": reply})
        self.emit({"type": "vibe_done", "result": reply[:4000], "ok": out.get("status") == "completed" or needs_you,
                   "ms": int((time.monotonic() - started) * 1000), "cost_usd": None,
                   **({"needs_you": True} if needs_you else {})})
        self.emit({"type": "vibe_state", "state": "idle"})
        if self._waiting:
            text, images = self._waiting.pop(0)
            await self.send(text, images)

    async def close(self) -> None:
        """AirVibe lets go of the thread; it stays in T3 Code."""
        if self._turn and not self._turn.done():
            self._turn.cancel()
        self._waiting = []
        self.busy = False
