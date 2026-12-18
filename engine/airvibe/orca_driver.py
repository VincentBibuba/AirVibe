"""AirVibe as the voice layer for Orca: vibe sessions and bots run as Orca chats.

With ``driver = "orca"`` in ``[vibe]``, a session number no longer starts a ``claude -p`` process of
AirVibe's own. Its commands go to an Orca chat through the ``orca`` CLI: ``agent launch`` opens the chat the
first time, ``agent send`` / ``agent wait`` / ``agent read`` carry each command and bring the reply back.
The work shows in Orca's window (worktrees, review, history, phone), and AirVibe keeps what it is good at:
the voice, the overlay, reading the reply back and the phone notice.

A command can also name its target instead of a number: an Orca bot ("文档，看看今天有没有新着" reaches
the bot 「文档 Docs」; each word of a bot's name is a spoken name) or any open Orca chat whose title
contains an alias from ``[vibe.orca_aliases]`` (``"论文" = "paper review"``). A named target gets a session
number the first time, so "2号" works for it afterwards too.

Screenshots go along as files (``[截图] <path>``): the chat's agent reads them from disk.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .childenv import child_env

log = logging.getLogger(__name__)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
POLL_S = 2.0  # how often a running turn's latest text is fetched for the overlay
WAIT_S = 20  # one ``agent wait`` call; repeated until the turn ends
NEEDS_YOU = ("blocked", "waiting")  # Orca: the agent stopped for a person (a question or a permission)
LATER_POLL_S = 10.0  # how often a chat that waits for its workers is read (Orca wakes it, not AirVibe)
LATER_MAX_S = 4 * 3600.0  # without a new reply for this long AirVibe stops looking
# the command bot ends a reply with this line while its workers run (agent_setup.HUB_CARD): more is coming
_WORKERS = re.compile(r"^[ \t>*`]*\[waiting for workers\][ \t*`.。]*$", re.IGNORECASE | re.MULTILINE)


def split_waiting(text: str) -> tuple[str, bool]:
    """(the reply without its "[waiting for workers]" line, whether it had one)."""
    out = _WORKERS.sub("", text or "")
    return (out.strip(), True) if out != (text or "") else (text or "", False)


class OrcaError(RuntimeError):
    pass


def find_orca_exe(configured: str = "") -> str:
    """The Orca CLI: configured path, the one Orca puts in its own terminals, PATH, or the default install."""
    for cand in (configured, os.environ.get("ORCA_CLI_COMMAND", "")):
        if cand and Path(cand).exists():
            return cand
    found = shutil.which("orca.exe") or shutil.which("orca")
    if found:
        return found
    default = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Orca" / "resources" / "bin" / "orca.exe"
    return str(default) if default.exists() else "orca"


@dataclass
class OrcaTarget:
    """Something a command can be sent to: an Orca chat (``session``) or a bot (its Home Chat)."""

    kind: str  # "chat" | "terminal" | "bot"
    name: str  # chat title or bot name
    session: str = ""  # orca session id; empty for a bot until its Home Chat is looked up


class OrcaCli:
    """Thin, blocking wrapper over the ``orca`` CLI's JSON output (call it from a thread)."""

    def __init__(self, exe: str = "", runner: Callable[..., subprocess.CompletedProcess] | None = None) -> None:
        self.exe = find_orca_exe(exe)
        self._run = runner or subprocess.run

    def call(self, *args: str, timeout: float = 60) -> dict:
        try:
            # never as the agent whose shell started AirVibe (airvibe.childenv)
            p = self._run([self.exe, *args, "--json"], capture_output=True, timeout=timeout, creationflags=NO_WINDOW,
                          env=child_env())
        except FileNotFoundError as exc:
            raise OrcaError(f"Orca CLI not found ({self.exe}); is Orca installed?") from exc
        except subprocess.TimeoutExpired as exc:
            raise OrcaError(f"orca {' '.join(args[:2])} timed out") from exc
        out = p.stdout.decode("utf-8", "replace") if isinstance(p.stdout, bytes) else (p.stdout or "")
        try:
            data = json.loads(out)
        except ValueError as exc:
            err = p.stderr.decode("utf-8", "replace") if isinstance(p.stderr, bytes) else (p.stderr or "")
            raise OrcaError((err or out).strip()[:300] or f"orca exited with {p.returncode}") from exc
        if not data.get("ok"):
            raise OrcaError(str((data.get("error") or {}).get("message") or "orca command failed"))
        return data.get("result") or {}

    # ---- chats ----
    def launch(self, workspace: str, agent: str = "claude") -> str:
        """Open a new chat in ``workspace`` (a folder or repo Orca knows) and return its session id."""
        args = ["agent", "launch", "--agent", agent, "--surface", "chat"]
        if workspace:
            args += ["--worktree", f"path:{workspace}"]
        out = self.call(*args).get("outcome") or {}
        sid = out.get("sessionId") or ""
        if not sid:
            raise OrcaError(f"Orca opened no chat ({out.get('kind', 'unknown')})")
        return sid

    def send(self, session: str, text: str, now: bool = False) -> str:
        """Send one message; returns the request id that ``wait`` takes. ``now`` steers the running turn instead
        of queueing behind it: an answer to a chat that stopped for the user (its turn is still open)."""
        args = ["agent", "send", f"orca_session_id:{session}", text] + (["--now"] if now else [])
        receipt = self.call(*args).get("receipt") or {}
        return receipt.get("requestId") or ""

    def send_terminal(self, session: str, text: str) -> None:
        """A terminal agent (Claude Code in an Orca terminal) takes the text as typed input."""
        panes = {str(p.get("paneKey") or "") for p in self.call("agent", "show", f"orca_session_id:{session}").get("places") or []}
        handle = next((t.get("handle") for t in self.call("terminal", "list").get("terminals") or []
                       if f"{t.get('tabId')}:{t.get('leafId')}" in panes and t.get("writable", True)), "")
        if not handle:
            raise OrcaError("that terminal agent is not open in Orca")
        self.call("terminal", "send", "--terminal", handle, "--text", text, "--enter")

    def wait(self, request: str, timeout: int = WAIT_S) -> dict:
        """``{"status": done|timed_out|..., "outcome": success|...}``; timed_out is not an error."""
        try:
            return self.call("agent", "wait", request, "--timeout", str(timeout), timeout=timeout + 30)
        except OrcaError as exc:
            if "timed" in str(exc).lower():
                return {"status": "timed_out"}
            raise

    def reply(self, session: str) -> tuple[str, str]:
        """(state, text of the newest assistant message) of a chat."""
        out = self.call("agent", "read", f"orca_session_id:{session}", "--limit", "6")
        text = next((e.get("text") or "" for e in reversed(out.get("entries") or [])
                     if e.get("role") == "assistant" and e.get("text")), "")
        return str(out.get("state") or ""), text

    def question(self, session: str, pending_only: bool = False) -> str:
        """What a chat that stopped for the user asks: the entry Orca marks as waiting for an answer (a question
        or a permission request), else the newest assistant text (an agent that asked in plain words)."""
        entries = self.call("agent", "read", f"orca_session_id:{session}", "--limit", "8").get("entries") or []
        pending = next((e for e in reversed(entries) if e.get("pending") and e.get("text")), None)
        if pending or pending_only:
            return str(pending["text"]) if pending else ""
        return next((str(e["text"]) for e in reversed(entries) if e.get("role") == "assistant" and e.get("text")), "")

    def agents(self) -> list[dict]:
        return list(self.call("agent", "list").get("agents") or [])

    def items(self, bot: str, status: str = "needs-you") -> list[dict]:
        """A bot's open items in one status (Orca 1.4 ``bot item list``); ``question`` holds a Needs-you ask."""
        return [i for i in self.call("bot", "item", "list", "--bot", bot, "--status", status).get("items") or []
                if isinstance(i, dict)]

    # ---- bots ----
    def bots(self) -> list[str]:
        return [b.get("name", "") for b in self.call("bot", "list").get("bots") or [] if b.get("name")]

    def bot_chat(self, bot: str) -> str:
        """The bot's Home Chat (the one mail without ``--chat`` lands in), else its newest chat."""
        chats = [c for c in self.call("bot", "chats", "--bot", bot).get("chats") or [] if isinstance(c, dict)]
        home = next((c for c in chats if c.get("home") or c.get("isHome")), chats[0] if chats else None)
        sid = (home or {}).get("orcaSessionId") or (home or {}).get("id") or ""
        if not sid:
            raise OrcaError(f"bot {bot} has no chat yet; open it once in Orca")
        return sid


def spoken_names(name: str) -> list[str]:
    """What a person may call a bot: its whole name and each word of it ("文档 Docs" -> 文档, Docs)."""
    parts = [p for p in re.split(r"[\s·・/|_-]+", name) if len(p) >= 2]
    return list(dict.fromkeys([name, *parts]))


_SAY = r"(?:给|让|叫|跟|对|问|@|hey\s+|ask\s+|tell\s+)?"
_AFTER = r"\s*(?:bot|ボット|机器人)?\s*(?:说|讲|帮我|看看|看一下|你|さん|、|，|,|:|：|\s)\s*"


def match_target(text: str, names: dict[str, OrcaTarget]) -> tuple[OrcaTarget, str] | None:
    """A command that starts with a target's name -> (target, the rest). Longest name wins."""
    for spoken in sorted(names, key=len, reverse=True):
        m = re.match(r"^\s*" + _SAY + re.escape(spoken) + _AFTER, text, re.IGNORECASE)
        if m and text[m.end():].strip():
            rest = text[m.end():].strip()
            # "跟文档说，…" leaves the comma; "文档，帮我看看…" keeps "帮我看看" out of the command text
            return names[spoken], rest.lstrip("，,、:： ")
    return None


class OrcaAgent:
    """One numbered vibe session backed by an Orca chat; quacks like :class:`airvibe.vibe.VibeAgent`."""

    def __init__(self, cli: OrcaCli, emit: Callable[[dict], None], workspace: str = "",
                 target: OrcaTarget | None = None, shot_dir: Path | None = None, agent: str = "claude") -> None:
        self.cli = cli
        self.emit = emit
        self.workspace = workspace  # where a new chat opens
        self.agent = agent  # and on which coding agent
        self.target = target or OrcaTarget("chat", "")
        self.shot_dir = shot_dir
        self.worktree = ""  # Orca manages worktrees itself
        self.wrap = None
        self.note = ""
        self.resume_id = ""  # the chat to keep using after an AirVibe restart
        self.session_id = self.target.session
        self.last_result = ""
        self.turn_text = ""
        self.turn_started_at = 0.0
        self.busy = False
        self._proc = None  # no process of AirVibe's own (the console's history asks VibeAgent-style)
        self._follow: asyncio.Task | None = None

    async def send(self, text: str, images: list[bytes] | None = None, now: bool = False) -> None:
        if self.wrap:
            text = self.wrap(text)
        self.busy = True
        self.turn_text = ""
        self.turn_started_at = time.time()
        self.emit({"type": "vibe_user", "text": text, **({"images": len(images)} if images else {})})
        self.emit({"type": "vibe_state", "state": "working"})
        content = f"{self.note}\n\n{text}".strip() if self.note else text
        self.note = ""
        content += self._attach(images or [])
        self._stop_following()  # this turn's reply says whether workers still run
        started = time.monotonic()
        # the orca CLI blocks, so it runs in a thread; events are emitted here on the event loop, never from
        # that thread (the server broadcasts them to the overlay with asyncio, which needs the loop)
        try:
            sid = await asyncio.to_thread(self._session)
            if sid != self.session_id:
                self.session_id, self.resume_id = sid, ""
                self.emit({"type": "vibe_session", "id": sid, "cwd": self.workspace, "billing": "orca",
                           "target": self.target.name})
            request = await asyncio.to_thread(self._deliver, sid, content, now)
        except OrcaError as exc:
            self.busy = False
            self.emit({"type": "vibe_error", "error": f"Orca: {exc}"})
            self.emit({"type": "vibe_state", "state": "idle"})
            return
        self._follow = asyncio.ensure_future(self._until_done(request, started, answering=now))

    def _session(self) -> str:
        """The chat to send to: this session's, the bot's Home Chat, else a new chat (blocking)."""
        sid = self.session_id or self.resume_id
        if not sid and self.target.kind == "bot":
            sid = self.cli.bot_chat(self.target.name)
        return sid or self.cli.launch(self.workspace, self.agent)

    def _deliver(self, sid: str, content: str, now: bool = False) -> str:
        if self.target.kind == "terminal":
            self.cli.send_terminal(sid, content)
            return ""
        return self.cli.send(sid, content, now=now)

    def _attach(self, images: list[bytes]) -> str:
        if not images or not self.shot_dir:
            return ""
        self.shot_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        paths = []
        for i, jpeg in enumerate(images, 1):
            p = self.shot_dir / f"{stamp}-{i}.jpg"
            p.write_bytes(jpeg)
            paths.append(f"[截图] {p}")
        return "\n\n" + "\n".join(paths)

    async def _until_done(self, request: str, started: float, answering: bool = False) -> None:
        """Wait for the turn to end, showing its latest text meanwhile; then a vibe_done like Claude Code's.
        ``answering``: this message answers the question the chat stopped on. Orca's agent list can say "waiting"
        for a while after that, so only a stop seen after it moved on counts as a new question."""
        shown, outcome, needs_you, moved_on = "", "success", False, not answering
        try:
            while True:
                if request:
                    w = await asyncio.to_thread(self.cli.wait, request)
                    if w.get("status") not in ("timed_out", None):
                        outcome = "success" if w.get("status") in ("done", "shared") and w.get("outcome", "success") == "success" \
                            else str(w.get("outcome") or w.get("status"))
                        break
                else:  # a terminal agent: no receipt, watch its state instead
                    await asyncio.sleep(POLL_S)
                _, text = await asyncio.to_thread(self.cli.reply, self.session_id)
                if text and text != shown:
                    shown = text
                    self.turn_text = split_waiting(text)[0]
                    self.emit({"type": "vibe_text", "text": self.turn_text})
                row = next((a for a in await asyncio.to_thread(self.cli.agents)
                            if a.get("orcaSessionId") == self.session_id), {})
                if row.get("state") in NEEDS_YOU and moved_on:
                    needs_you = True
                    break
                moved_on = moved_on or row.get("state") not in NEEDS_YOU
                if not request and row.get("state") == "done" and time.monotonic() - started > POLL_S * 2:
                    break
            _, text = await asyncio.to_thread(self.cli.reply, self.session_id)
        except OrcaError as exc:
            self.busy = False
            self.emit({"type": "vibe_error", "error": f"Orca: {exc}"})
            self.emit({"type": "vibe_state", "state": "idle"})
            return
        self.busy = False
        last = text or shown
        self.last_result, waiting = split_waiting(last)
        self._finish(outcome == "success", started, needs_you)
        if waiting and not needs_you and outcome == "success":
            self._follow = asyncio.ensure_future(self._until_summed_up(last, started))

    async def _until_summed_up(self, last: str, started: float) -> None:
        """The chat started Orca workers and ended its turn: Orca wakes it when they report, without a message of
        AirVibe's. Its later replies are shown like the first one, up to the one that waits for no worker."""
        news, failures, stopped = time.monotonic(), 0, False
        while time.monotonic() - news < LATER_MAX_S:
            await asyncio.sleep(LATER_POLL_S)
            try:
                state, text = await asyncio.to_thread(self.cli.reply, self.session_id)
            except OrcaError as exc:
                failures += 1
                if failures >= 5:  # Orca closed, or the chat is gone
                    self.emit({"type": "vibe_error", "error": f"Orca: {exc}"})
                    return
                continue
            failures = 0
            if state in NEEDS_YOU:
                if not stopped:  # said once per stop; the user may answer in Orca, so AirVibe keeps looking
                    stopped, last = True, text
                    self.last_result = split_waiting(text)[0]
                    self._finish(True, started, needs_you=True)
                continue
            stopped = False
            if state == "working" or not text or text == last:
                continue
            last, news = text, time.monotonic()
            self.last_result, waiting = split_waiting(text)
            self.turn_text = self.last_result
            self.emit({"type": "vibe_text", "text": self.last_result})
            self._finish(True, started)
            if not waiting:
                return

    def _finish(self, ok: bool, started: float, needs_you: bool = False) -> None:
        if needs_you:  # the user answers in Orca (or by voice: the next command goes to this chat)
            self.last_result = (self.last_result + "\n\n" if self.last_result else "") + "（在 Orca 里等你回答）"
        self.emit({"type": "vibe_done", "result": self.last_result[:4000], "ok": ok,
                   "ms": int((time.monotonic() - started) * 1000), "cost_usd": None, "orca": True,
                   **({"needs_you": True} if needs_you else {})})
        self.emit({"type": "vibe_state", "state": "idle"})

    async def close(self) -> None:
        """AirVibe lets go of the chat; it stays open in Orca with its history."""
        self._stop_following()
        self.busy = False

    def _stop_following(self) -> None:
        if self._follow and not self._follow.done():
            self._follow.cancel()
        self._follow = None


class OrcaTargets:
    """Bots and aliased chats a command can name, refreshed from Orca at most every ``ttl`` seconds."""

    def __init__(self, cli: OrcaCli, aliases: dict[str, str] | None = None, ttl: float = 30.0) -> None:
        self.cli = cli
        self.aliases = dict(aliases or {})  # spoken name -> bot name or a part of a chat title
        self.ttl = ttl
        self._names: dict[str, OrcaTarget] = {}
        self._at = 0.0

    def names(self) -> dict[str, OrcaTarget]:
        if time.monotonic() - self._at < self.ttl:
            return self._names
        names: dict[str, OrcaTarget] = {}
        try:
            bots = self.cli.bots()
            chats = self.cli.agents()
        except OrcaError as exc:  # Orca not running: keep what was known, ask again after ttl, not every command
            log.warning("orca targets: %s", exc)
            self._at = time.monotonic()
            return self._names
        for bot in bots:
            for spoken in spoken_names(bot):
                names.setdefault(spoken, OrcaTarget("bot", bot))
        for spoken, want in self.aliases.items():
            bot = next((b for b in bots if b.lower() == want.lower()), "")
            if bot:
                names[spoken] = OrcaTarget("bot", bot)
                continue
            row = next((a for a in chats if want.lower() in str(a.get("title") or "").lower()), None)
            if row:
                kind = "terminal" if row.get("kind") == "terminal" else "chat"
                names[spoken] = OrcaTarget(kind, str(row.get("title") or want), str(row.get("orcaSessionId") or ""))
        self._names, self._at = names, time.monotonic()
        return names
