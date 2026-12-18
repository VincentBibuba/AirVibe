"""Vibe coding mode: talk to a coding agent (Claude Code) while doing something else.

A persistent ``claude -p`` session in stream-json mode runs in the configured project directory with
the configured permission mode. Commands come from push-to-talk (local STT) or typed text; replies are
streamed as compact events for the overlay: what the agent is doing (tool chips), its text, and a
one-line result.

Events: ``vibe_state`` {listening|transcribing|working|idle}, ``vibe_user`` {text}, ``vibe_tool`` {name,
detail}, ``vibe_text`` {text} (whole reply so far), ``vibe_done`` {result, ms, cost_usd}, ``vibe_error``.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from .childenv import child_env
from .config import DRIVERS

log = logging.getLogger(__name__)
PERMISSION_MODES = ("auto", "acceptEdits", "manual", "plan", "dontAsk", "bypassPermissions")
DEFAULT_HOTWORDS = ("Claude Code", "vibe coding", "AirVibe")
DEFAULT_WAKE_WORDS = ("Claude", "Cloud", "克劳德", "克劳迪", "クロード")


OVERLAY_DONE_MAX = 3  # [vibe] overlay_done_max: finished rows the overlay's Vibe board lists


def overlay_done_max(section: dict | None) -> int:
    """How many finished chats, bots or sessions the overlay's Vibe board lists, newest first (0 = none);
    the rest are only counted. Working and waiting ones are always listed. Not a number (or below 0): 3."""
    value = (section or {}).get("overlay_done_max", OVERLAY_DONE_MAX)
    if isinstance(value, bool):
        return OVERLAY_DONE_MAX
    try:
        n = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return OVERLAY_DONE_MAX
    return n if n >= 0 else OVERLAY_DONE_MAX


def max_parallel(value: object) -> int:
    """``[vibe] max_parallel``: 1 to 100, or 0 for "auto" (also for anything that is no such number)."""
    try:
        n = int(str(value))
    except ValueError:
        return 0
    return min(n, 100) if n > 0 else 0


@dataclass
class VibeStt:
    """Speech settings for voice commands, from config.toml [vibe] (not saved at runtime).

    ``hotwords``: your project and tool names; ``prompts``: per-language style samples replacing the
    defaults in :mod:`airvibe.stt.utterance`; ``corrections``: what the model keeps mishearing -> what you
    said; ``keep_audio``: save each command's audio and text under ``<data_dir>/vibe_audio`` to check or
    benchmark recognition on your own voice later (local only).
    ``wake_words``: with the mic always on, speech counts as a command only when it starts with one of
    these anywhere in the sentence (or with a session address like "2号"); saying only the wake word
    wakes it for ``wake_window_s``, and follow-ups within that time after a command need none either.
    Empty list = every utterance is a command. Push-to-talk never needs one.
    """

    hotwords: list[str] = field(default_factory=list)
    wake_words: list[str] = field(default_factory=lambda: list(DEFAULT_WAKE_WORDS))
    ptt_key: str = "shift_r"  # hold to talk in vibe mode (pynput key name, e.g. "f14" for a mouse button); "" = off
    ptt_hold_s: float | None = None  # None: 0.25 s for a modifier key (typing), at once for any other key
    shot_key: str = ""  # press in vibe mode to screenshot the screen under the mouse; it goes with the next command
    dictate_key: str = ""  # hold to dictate: what you say is typed into the focused window ("" = off)
    dictate_polish: bool = True  # clean up dictation with the fast model and the text around the cursor (airvibe.polish)
    dictate_raw_key: str = ""  # hold this one instead to type exactly what was heard ("" = off)
    dictate_verbatim: bool = False  # "原样输入": every dictation types exactly what was heard (switched live: /vibe/verbatim)
    # press Enter after typing a dictation: "said" = only when it ends with "发送" / "送信" / ", send it" (the word
    # is not typed), "always" = after every dictation, "off" = never (for agents whose prompt sends on Enter)
    dictate_send: str = "off"
    dictate_context: bool = True  # read the app, window title and text around the cursor (airvibe.focus_context)
    dictate_rewrite: bool = True  # text selected when dictation starts: what you say is an instruction for it (airvibe.rewrite)
    dictate_stream: bool = True  # partial text on the overlay while you talk (airvibe.stt.streaming)
    dictate_stream_every_s: float = 0.7  # how often the partial text is redone
    dictate_learn: bool = True  # read the field again after typing and learn the words you corrected (airvibe.vocab)
    dictate_learn_after_s: float = 8.0  # how long after typing the field is read again
    dictate_learn_repeat: int = 2  # a correction is kept once you made it this many times (or one click in the console)
    vocab_file: str = ""  # where learned words live ("" = <data_dir>/vocabulary.json)
    wake_window_s: float = 10.0
    prompts: dict[str, str] = field(default_factory=dict)
    corrections: dict[str, str] = field(default_factory=dict)
    keep_audio: bool = False
    beam_size: int = 5

    @classmethod
    def from_config(cls, section: dict | None) -> VibeStt:
        sec = section or {}
        return cls(**{k: sec[k] for k in cls.__dataclass_fields__ if k in sec})

    def polishes(self, raw_key: bool = False) -> bool:
        """Whether a dictation is cleaned up by the fast model before it is typed: by default yes (like
        Typeless); never when it came from ``dictate_raw_key`` or while "原样输入" (``dictate_verbatim``) is on,
        which type exactly what was heard (the caller passes ``raw_key=True`` for both)."""
        return self.dictate_polish and not raw_key


# "…，发送" / "…发出去" / "…送信して" / "…, send it": the dictation ends with an instruction to send it. English needs
# a pause (comma or full stop) before it, so "a function to send" stays text.
_SEND_TAIL = re.compile(
    r"(?:[\s,，、。.!！]*(?:然后|再)?(?:发送|发出去|送信(?:して|する)?|送って)|[,，.。]\s*(?:and\s+)?send(?:\s+it)?)"
    r"[\s。.!！]*$", re.IGNORECASE)


def split_send(text: str) -> tuple[str, bool]:
    """(the text without a spoken "send" at its end, whether it had one)."""
    m = _SEND_TAIL.search(text or "")
    if not m or not text[:m.start()].strip():
        return text, False
    return text[:m.start()].rstrip(), True


def apply_corrections(text: str, corrections: dict[str, str]) -> str:
    """Replace known mishearings. Latin keys match whole words, case-insensitively; others match anywhere."""
    for wrong, right in sorted(corrections.items(), key=lambda x: -len(x[0])):
        if not wrong:
            continue
        if wrong.isascii():
            text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(wrong)}(?![A-Za-z0-9])", right, text, flags=re.IGNORECASE)
        else:
            text = text.replace(wrong, right)
    return text


def transcribe_command(engine, audio: np.ndarray, stt: VibeStt | None = None, data_dir: Path | None = None):
    """Transcribe one spoken command (mixed zh / ja / en allowed). Returns an SttResult."""
    from .stt.utterance import transcribe_utterance

    stt = stt or VibeStt()
    hot = list(dict.fromkeys([*DEFAULT_HOTWORDS, *stt.hotwords, *stt.wake_words[:3]]))
    t = time.perf_counter()
    r = transcribe_utterance(engine, audio, hotwords=hot, prompts=stt.prompts, beam_size=stt.beam_size)
    raw = r.text
    if stt.corrections:
        r.text = apply_corrections(r.text, stt.corrections)
    if stt.keep_audio and data_dir is not None:
        _keep(data_dir / "vibe_audio", audio, {"raw": raw, "text": r.text, "lang": r.lang,
                                               "ms": round((time.perf_counter() - t) * 1000)})
    return r


def _keep(folder: Path, audio: np.ndarray, meta: dict) -> None:
    try:
        import soundfile as sf

        folder.mkdir(parents=True, exist_ok=True)
        name = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}.wav"
        sf.write(folder / name, audio, 16000)
        with (folder / "log.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"file": name, **meta}, ensure_ascii=False) + "\n")
    except OSError:
        log.warning("could not keep vibe audio in %s", folder, exc_info=True)


@dataclass
class VibeSettings:
    workdir: str = ""  # project directory the agent works in; empty = default_workdir() (<Documents>/<app name>)
    permission_mode: str = "auto"  # see PERMISSION_MODES (Claude Code's own modes)
    model: str = ""  # empty = Claude Code's default model
    max_listen_s: float = 30.0  # push-to-talk safety stop
    silence_stop_s: float = 1.5  # stop listening after this much silence once speech started
    worktrees: bool = True  # in a git repo, session 2+ each work in their own worktree (claude -w)
    orchestrator: bool = True  # session 0 takes unaddressed commands and hands the work to the others (vibe_hub)
    max_parallel: int | str = "auto"  # sessions that may work at the same time, 1-100; "auto" = by free memory (vibe_hub)
    # the coding agent new sessions run: "" = Claude Code (claude -p); an ACP agent's name ("codex", "gemini",
    # "antigravity" or one in acp_agents) runs every new session on it, session 0 too; "t3code" (T3 Code
    # threads) has no session 0 (driver = "airvibe" only)
    agent: str = ""
    budget_warn: float = 0.90  # plan usage at which the user is told once (overlay, phone when away); 0 = never
    budget_tight: float = 0.90  # plan usage (5-hour or 7-day) at which session 0 runs one worker at a time (0 = off)
    budget_stop: float = 0.98  # plan usage at which no new work is handed out (0 = off)
    driver: str = "airvibe"  # "airvibe": sessions are AirVibe's own claude -p; "orca": Orca chats and bots (airvibe.orca_driver)
    orca_cli: str = ""  # path to Orca's orca.exe; empty = found on its own
    orca_aliases: dict[str, str] = field(default_factory=dict)  # spoken name -> Orca bot name or part of a chat title
    orca_hub: str = ""  # Orca bot that is session 0: commands that name no session go to it (it routes them)
    orca_agent: str = "claude"  # the agent a new Orca chat opens on (Orca's id: claude, codex, antigravity, dsh, ...)
    orca_poll_s: float = 5.0  # with Orca: how often chats are checked for one that waits for the user (0 = never)
    # other coding agents through ACP (airvibe.acp_agent); only with driver = "airvibe"
    acp_agents: dict[str, str] = field(default_factory=dict)  # name -> command line; adds to / replaces the presets
    acp_fallback: str = ""  # ACP agent that takes the workers' tasks once plan usage reaches budget_warn ("" = off)
    acp_permissions: str = "ask"  # an ACP agent asks permission: "ask" = refuse and ask the user, "allow" = allow once
    # the model Gemini CLI runs (-m), a Flash model of the free tier: the CLI's own default ("auto", Pro first) used up
    # a free API key's daily quota in two commands (2026-12-11); "" = the CLI's default, GEMINI_MODEL set wins
    gemini_model: str = "gemini-3-flash-preview"
    # agent = "t3code" (airvibe.t3_driver): "provider/model" of a new T3 Code thread, e.g. "codex/gpt-5.6-luna";
    # "" = the default model of the T3 Code project
    t3_model: str = ""

    @property
    def cwd(self) -> str:
        """Where the agent works: the chosen project folder, else default_workdir(); never the folder the engine
        happened to start in (the app's install folder when started from the Start menu)."""
        if self.workdir and not unsafe_workdir(self.workdir):
            return self.workdir
        return default_workdir()


def _documents() -> Path:
    """The user's Documents folder (Windows: the known folder, which may be moved, e.g. into OneDrive)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

        documents = GUID(0xFDD39AD0, 0x238F, 0x46AF, (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
        out = ctypes.c_wchar_p()
        try:
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(documents), 0, None, ctypes.byref(out)) == 0:
                path = out.value
                ctypes.windll.ole32.CoTaskMemFree(out)
                if path:
                    return Path(path)
        except OSError:
            pass
    return Path.home() / "Documents"


def default_workdir() -> str:
    """The agent's folder when no project folder is chosen: <Documents>/<app name>, made on first
    use; the home folder if it cannot be made."""
    from .config import APP_DIR

    for folder in (_documents() / APP_DIR, Path.home() / APP_DIR):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            return str(folder)
        except OSError:
            continue
    return str(Path.home())


def _app_dirs() -> list[Path]:
    """Folders the agent must never work in: the installed app (its engine is installed editable from there, so
    an edit there changes the app) and Windows itself."""
    dirs = []
    engine = Path(__file__).resolve().parent.parent  # <app>/resources/engine in an installed app
    if engine.parent.name.lower() == "resources":
        dirs.append(engine.parent.parent)
    if sys.platform == "win32" and os.environ.get("SystemRoot"):
        dirs.append(Path(os.environ["SystemRoot"]))
    return dirs


def unsafe_workdir(path: str) -> str:
    """The protected folder ``path`` is in (see _app_dirs), or "" when the agent may work there."""
    try:
        p = Path(path).resolve()
    except (OSError, ValueError):
        return ""
    for d in _app_dirs():
        d = d.resolve()
        if p == d or d in p.parents:
            return str(d)
    return ""


# the overlay's note at the first command when the agent does not work in a chosen project folder
WORKDIR_NOTICE = {
    "zh": "还没选项目文件夹，Agent 在 {path} 里干活。要换的话，在设置里改「工作文件夹」",
    "zh-Hant": "還沒選專案資料夾，Agent 在 {path} 裡幹活。要換的話，在設定裡改「工作資料夾」",
    "ja": "プロジェクトのフォルダがまだ選ばれていないため、エージェントは {path} で作業します。変えるときは設定の"
          "「作業フォルダ」で選んでください",
    "en": "No project folder chosen yet, so the agent works in {path}. To change it, pick the Working folder in the "
          "settings",
}
WORKDIR_REFUSED = {
    "zh": "工作文件夹 {chosen} 是应用自己的安装位置或系统文件夹，Agent 不在那里干活，改在 {path} 里。请在设置里换一个「工作文件夹」",
    "zh-Hant": "工作資料夾 {chosen} 是應用程式自己的安裝位置或系統資料夾，Agent 不在那裡幹活，改在 {path} 裡。請在設定裡換一個「工作資料夾」",
    "ja": "作業フォルダ {chosen} はアプリ自身のインストール先かシステムのフォルダなので、エージェントはそこでは作業せず "
          "{path} で作業します。設定の「作業フォルダ」で別のフォルダを選んでください",
    "en": "The Working folder {chosen} is where the app itself is installed or a system folder, so the agent works in "
          "{path} instead. Pick another Working folder in the settings",
}


def workdir_notice(settings: VibeSettings, lang: str) -> str:
    """What to tell the user when the agent does not work in the folder they chose ("" when it does)."""
    if settings.workdir and not unsafe_workdir(settings.workdir):
        return ""
    if settings.workdir:
        return WORKDIR_REFUSED.get(lang, WORKDIR_REFUSED["en"]).format(chosen=settings.workdir, path=settings.cwd)
    return WORKDIR_NOTICE.get(lang, WORKDIR_NOTICE["en"]).format(path=settings.cwd)


def in_git_repo(path: str) -> bool:
    p = Path(path).resolve()
    return any((d / ".git").exists() for d in (p, *p.parents))


def _tool_detail(name: str, inp: dict) -> str:
    for key in ("description", "command", "file_path", "path", "pattern", "url", "query", "prompt"):
        if inp.get(key):
            v = str(inp[key]).replace("\n", " ")
            return v[:90]
    return ""


def _turn_tokens(result: dict) -> int | None:
    """Tokens this turn used (input incl. cache reads and writes, plus output), from a result event."""
    per_model = result.get("model_usage_since_last_result") or result.get("modelUsage")
    if isinstance(per_model, dict) and per_model:
        keys = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
        return sum(int(m.get(k) or 0) for m in per_model.values() if isinstance(m, dict) for k in keys)
    return None


class VibeAgent:
    def __init__(self, settings: VibeSettings, emit: Callable[[dict], None], exe: str | list[str] | None = None,
                 worktree: str = "", system_prompt: str = "", extra_settings: str = "") -> None:
        from .llm.providers import _find_claude_exe

        self.settings = settings
        self.worktree = worktree  # non-empty: run in the git worktree of this name (created on first use)
        self.system_prompt = system_prompt  # appended to Claude Code's own system prompt
        self.extra_settings = extra_settings  # --settings JSON (AirVibe's undo backup hook)
        self.turn_started_at = 0.0  # wall clock of the last command (undo restores what changed since)
        self.note = ""  # told to the agent with its next command (e.g. that the user undid its last step)
        self.resume_id = ""  # continue this Claude Code conversation when the process starts (after a restart)
        self.wrap: Callable[[str], str] | None = None  # what is actually sent for a command (the overlay shows the command)
        self.last_result = ""  # the whole final reply of the last turn (vibe_done carries a shortened one)
        # every text the agent wrote in this turn: a Stop hook can send it back for a second reply, and
        # then the final reply alone misses what came before
        self.turn_text = ""
        self.emit = emit
        self.exe = exe or os.environ.get("AIRVIBE_CLAUDE_EXE") or _find_claude_exe() or "claude"
        self._proc = None
        self._key = None
        self._reader: asyncio.Task | None = None
        self._reply = ""
        self._started = 0.0
        self.busy = False
        self.session_id = ""

    async def _ensure(self):
        s = self.settings
        key = (s.cwd, s.permission_mode, s.model)
        if self._proc and self._proc.returncode is None and self._key == key:
            return self._proc
        await self.close()
        if self._key and self._key[0] != s.cwd:
            self.resume_id = ""  # released in another project: Claude Code finds a conversation only in its own
        base = list(self.exe) if isinstance(self.exe, list | tuple) else [self.exe]
        args = [*base, "-p", "--input-format", "stream-json", "--output-format", "stream-json",
                "--include-partial-messages", "--verbose", "--permission-mode", s.permission_mode]
        if s.model:
            args += ["--model", s.model]
        if self.worktree:
            args += ["--worktree", self.worktree]
        if self.system_prompt:
            args += ["--append-system-prompt", self.system_prompt]
        if self.extra_settings:
            args += ["--settings", self.extra_settings]
        if self.resume_id:  # AirVibe restarted: pick the conversation up where it was
            args += ["--resume", self.resume_id]
            self.resume_id = ""
        self._proc = await asyncio.create_subprocess_exec(
            *args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, cwd=s.cwd, limit=1 << 24, env=child_env())
        self._key = key
        self._reader = asyncio.ensure_future(self._read(self._proc))
        return self._proc

    async def send(self, text: str, images: list[bytes] | None = None) -> None:
        """One command; ``images`` (JPEG screenshots) go in the same message, before the text."""
        text = text.strip()
        if not text:
            return
        proc = await self._ensure()
        self._reply = ""
        self.turn_text = ""
        self._started = time.monotonic()
        self.turn_started_at = time.time()
        self.busy = True
        self.emit({"type": "vibe_user", "text": text, **({"images": len(images)} if images else {})})
        self.emit({"type": "vibe_state", "state": "working"})
        content: str | list = self.wrap(text) if self.wrap else text
        if self.note:
            content, self.note = f"{self.note}\n\n{content}", ""
        if images:
            content = [*({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                      "data": base64.b64encode(b).decode("ascii")}} for b in images),
                       {"type": "text", "text": content}]
        msg = {"type": "user", "message": {"role": "user", "content": content}}
        proc.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
        await proc.stdin.drain()

    async def _read(self, proc) -> None:
        while True:
            line = await proc.stdout.readline()
            if not line:
                if self.busy:
                    self.busy = False  # before the event: the hub reports the task as failed and goes on
                    self.emit({"type": "vibe_error", "error": "Claude Code exited"})
                    self.emit({"type": "vibe_state", "state": "idle"})
                return
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            t = ev.get("type")
            if t == "system" and ev.get("subtype") == "init" and ev.get("session_id"):
                # the same conversation can be reopened later from Claude Code's history (CLI or IDE)
                self.session_id = ev["session_id"]
                # "none" = signed in with a Claude subscription: total_cost_usd is then only the API-price
                # equivalent, not money spent; what counts is the share of the usage limits
                billing = "subscription" if ev.get("apiKeySource") in (None, "none") else "api"
                self.emit({"type": "vibe_session", "id": self.session_id, "cwd": self.settings.cwd, "billing": billing})
            if t == "rate_limit_event":  # how much of the subscription's 5-hour and weekly limits is used
                info = ev.get("rate_limit_info") or {}
                windows = {k: {"utilization": w.get("utilization"), "resets_at": w.get("resetsAt"), "status": w.get("status")}
                           for k, w in (info.get("unifiedWindows") or {}).items() if isinstance(w, dict)}
                self.emit({"type": "vibe_limits", "status": info.get("status"), "windows": windows,
                           "overage": info.get("overageStatus")})
            elif t == "stream_event":
                d = ev.get("event", {}).get("delta", {})
                if d.get("type") == "text_delta" and d.get("text"):
                    self._reply += d["text"]
                    self.emit({"type": "vibe_text", "text": self._reply})
            elif t == "assistant":
                for c in ev.get("message", {}).get("content", []) or []:
                    if isinstance(c, dict) and c.get("type") == "text" and c.get("text"):
                        self.turn_text += c["text"] + "\n"
                    if isinstance(c, dict) and c.get("type") == "tool_use":
                        self._reply = ""  # text before a tool call is narration; the next text replaces it
                        self.emit({"type": "vibe_tool", "name": c.get("name", ""),
                                   "detail": _tool_detail(c.get("name", ""), c.get("input") or {})})
            elif t == "result":
                self.busy = False
                self.last_result = str(ev.get("result") or self._reply)
                from .llm.types import api_error

                self.emit({"type": "vibe_done", "result": self.last_result[:4000],
                           "ok": ev.get("subtype") == "success" and not api_error(self.last_result), "ms": round((time.monotonic() - self._started) * 1000),
                           "cost_usd": ev.get("total_cost_usd"), "tokens": _turn_tokens(ev),
                           "denied": [f"{d.get('tool_name', '')}: {_tool_detail(d.get('tool_name', ''), d.get('tool_input') or {})}"
                                      .strip(": ") for d in (ev.get("permission_denials") or []) if isinstance(d, dict)][:5]})
                self.emit({"type": "vibe_state", "state": "idle"})

    async def release(self) -> bool:
        """End the process of an idle session; the next command continues its conversation. False: nothing to end."""
        if self.busy or not self.session_id or not self._proc or self._proc.returncode is not None:
            return False
        self.resume_id = self.session_id
        await self.close()
        return True

    async def close(self) -> None:
        # taken first: a command that comes while an idle process ends (release) starts its own
        proc, self._proc = self._proc, None
        reader, self._reader = self._reader, None
        was_busy = self.busy
        if reader and not was_busy:
            reader.cancel()
        if proc and proc.returncode is None:
            try:
                proc.stdin.close()
                proc.kill()
                await asyncio.wait_for(proc.wait(), timeout=5)  # let the transport close cleanly
            except (ProcessLookupError, OSError, TimeoutError):
                pass
        if reader and was_busy:  # it has told of the turn that was cut off
            reader.cancel()
        if was_busy:
            self.busy = False


class PushToTalk:
    """Records the default mic until stopped, silence after speech, or the time limit; returns 16 kHz audio."""

    def __init__(self, settings: VibeSettings, until_stopped: bool = False) -> None:
        self.settings = settings
        self.until_stopped = until_stopped  # hold-to-talk: pauses do not end it, releasing the key does
        self.discarded = False  # set when the recording turned out to be typing, not talking
        self.on_audio: Callable[[np.ndarray], None] | None = None  # each 16 kHz chunk as it comes (partial text)
        # conversation mode (airvibe.talk): called once when speech starts (voice barge-in), from the recording thread
        self.on_speech: Callable[[], None] | None = None
        # conversation mode: wait for speech to start (the time limit counts from then); give up at the deadline
        self.wait_for_speech = False
        self._deadline: float | None = None  # monotonic time: no speech by then = nothing heard (see expire_in)
        self._stop = threading.Event()
        self.active = False
        self.listened_s = 0.0  # how long the last recording listened (the key held), for "nothing heard"

    def stop(self) -> None:
        self._stop.set()

    def expire_in(self, seconds: float) -> None:
        """Give up when no speech starts within ``seconds`` from now (auto-listen after a reply is read). No
        effect once speech has started."""
        self.wait_for_speech = True
        self._deadline = time.monotonic() + seconds

    def record(self) -> np.ndarray:
        import soxr

        from .audio.mic import MicStream, default_mic
        from .stt.vad import FRAME, SileroVad

        if self.discarded:  # cancelled before it started (conversation mode's listening, barged in)
            return np.zeros(0, dtype=np.float32)
        mic = default_mic()
        self._stop.clear()
        self.active = True
        self.listened_s = 0.0
        started = time.monotonic()
        stream = MicStream(mic)
        rs = soxr.ResampleStream(mic.samplerate, 16000, 1, dtype="float32")
        # the VAD is built while the mic is already being read: the first time after an install it takes seconds
        # (warm_up_voice at engine start normally did it), and audio not read by then was lost
        built: list = []
        vad_ready = threading.Event()

        def build() -> None:
            try:
                built.append(SileroVad())
            except BaseException as e:  # noqa: BLE001 - raised below, from the recording thread
                built.append(e)
            finally:
                vad_ready.set()

        threading.Thread(target=build, name="vad-build", daemon=True).start()
        out: list[np.ndarray] = []
        pending = np.zeros(0, dtype=np.float32)
        heard = False
        silence = 0.0
        speech = 0.0  # seconds of speech so far (on_speech needs a little, not one noisy frame)

        def score() -> None:  # the VAD over the audio not scored yet
            nonlocal pending, heard, silence, speech
            vad = built[0]
            if isinstance(vad, BaseException):
                raise vad
            while pending.size >= FRAME:
                prob = vad(pending[:FRAME])
                pending = pending[FRAME:]
                if prob >= 0.5:
                    heard, silence = True, 0.0
                    speech += FRAME / 16000
                    if self.on_speech is not None and speech >= 0.25:
                        cb, self.on_speech = self.on_speech, None
                        cb()
                elif heard:
                    silence += FRAME / 16000

        t0 = time.monotonic()
        try:
            while not self._stop.is_set() and time.monotonic() - t0 < self.settings.max_listen_s:
                if not heard and self.wait_for_speech:  # the time limit counts from the first word
                    t0 = time.monotonic()
                    if self._deadline is not None and t0 >= self._deadline:
                        break
                raw = stream.read()
                x = rs.resample_chunk(raw)
                out.append(x)
                if self.on_audio is not None and x.size:
                    self.on_audio(x)
                pending = np.concatenate([pending, x])
                if not vad_ready.is_set():
                    continue  # keep the audio; it is scored once the VAD is there
                score()
                if heard and silence >= self.settings.silence_stop_s and not self.until_stopped:
                    break
        finally:
            stream.close()
            self.active = False
            self.listened_s = time.monotonic() - started
        if not vad_ready.is_set():  # released before the VAD was built: score what was recorded
            vad_ready.wait()
            score()
        if not heard:  # nothing but silence or noise (always-on mode waits again)
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)


def warm_up_voice() -> None:
    """What the first recording would otherwise load while the user talks: the VAD's model, the resampler and the
    audio layer. Called once in a thread when the engine starts (no microphone is opened)."""
    import soxr

    from .stt import vad

    vad.warm_up()
    soxr.ResampleStream(48000, 16000, 1, dtype="float32").resample_chunk(np.zeros(480, dtype=np.float32))
    if os.name == "nt":
        import pyaudiowpatch  # noqa: F401
    else:
        import sounddevice  # noqa: F401


# the overlay's error when recording or transcribing a command or a dictation failed (no microphone, a speech model
# missing or broken): what happened and the two commands that find and fix it
VOICE_FAILED = {
    "zh": "没能录音或识别：{error}。在终端运行 airvibe doctor 查原因；语音模型缺文件时运行 airvibe setup --download",
    "zh-Hant": "沒能錄音或辨識：{error}。在終端機執行 airvibe doctor 查原因；語音模型缺檔案時執行 airvibe setup --download",
    "ja": "録音か音声認識に失敗しました：{error}。ターミナルで airvibe doctor を実行して原因を確認してください。"
          "音声モデルのファイルが足りないときは airvibe setup --download",
    "en": "Could not record or recognise speech: {error}. Run airvibe doctor in a terminal to see why; if the speech "
          "model is missing files, run airvibe setup --download",
}


# the overlay's notice when the talk or dictation key was held but no speech was heard: never a silent return to idle
NOTHING_HEARD = {
    "zh": "没听到说话（录了 {s:.0f} 秒），什么也没发送。看看麦克风是否静音、选的是不是这个麦克风，再说一次",
    "zh-Hant": "沒聽到說話（錄了 {s:.0f} 秒），什麼也沒送出。看看麥克風是否靜音、選的是不是這個麥克風，再說一次",
    "ja": "声が聞き取れなかったため（{s:.0f} 秒録音）、何も送っていません。マイクがミュートになっていないか、"
          "使うマイクが合っているか確認して、もう一度話してください",
    "en": "No speech heard ({s:.0f} s recorded), so nothing was sent. Check that the microphone is not muted and is "
          "the one in use, then say it again",
}
NOTHING_HEARD_MIN_S = 1.0  # a shorter hold is a slip of the key, not an attempt to talk


def nothing_heard_text(lang: str, seconds: float) -> str:
    return NOTHING_HEARD.get(lang, NOTHING_HEARD["en"]).format(s=max(1.0, seconds))


# once per run, when the model that cleans up dictation failed (the raw words were typed)
POLISH_FAILED = {
    "zh": "听写整理没成功，这次输入的是原话：{error}。检查 [[roles.fast]] 的模型和 key（airvibe doctor）",
    "zh-Hant": "聽寫整理沒成功，這次輸入的是原話：{error}。檢查 [[roles.fast]] 的模型和 key（airvibe doctor）",
    "ja": "ディクテーションの整形に失敗したため、聞き取ったままを入力しました：{error}。[[roles.fast]] のモデルとキーを"
          "確認してください（airvibe doctor）",
    "en": "Dictation cleanup failed, so the words were typed as heard: {error}. Check the model and key in "
          "[[roles.fast]] (airvibe doctor)",
}


def polish_failed_text(lang: str, why: str) -> str:
    return POLISH_FAILED.get(lang, POLISH_FAILED["en"]).format(error=str(why)[:160])


def voice_failed_text(lang: str, error: BaseException | str) -> str:
    text = str(error).strip() or type(error).__name__
    return VOICE_FAILED.get(lang, VOICE_FAILED["en"]).format(error=text[:160])


def load_settings(data_dir: Path, base: dict | None) -> VibeSettings:
    """config.toml [vibe] gives defaults; settings changed at runtime (tray menu) live in vibe.json."""
    s = VibeSettings(**{k: v for k, v in (base or {}).items() if k in VibeSettings.__dataclass_fields__})
    path = data_dir / "vibe.json"
    if path.exists():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            for k, v in saved.items():
                if k in VibeSettings.__dataclass_fields__:
                    setattr(s, k, v)
        except (OSError, ValueError):
            log.warning("could not read %s", path)
    if s.driver not in DRIVERS:
        s.driver = DRIVERS[0]
    return s


def save_settings(data_dir: Path, s: VibeSettings) -> None:
    (data_dir / "vibe.json").write_text(json.dumps(asdict(s), ensure_ascii=False, indent=1), encoding="utf-8")
