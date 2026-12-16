"""Provider adapters on the official SDKs: ``anthropic`` and ``openai`` (plus every OpenAI-compatible API).

Both put the stable prefix first so prompt caches apply: Anthropic through an explicit cache breakpoint
on the last stable block, OpenAI-compatible APIs (OpenAI, DeepSeek, Gemini, ...) through automatic
prefix caching.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator

from ..childenv import child_env
from .types import ChatRequest, ProviderLimited, StreamResult, Usage, api_error, limit_until


class AnthropicProvider:
    def __init__(self, api_key: str | None = None, base_url: str | None = None, name: str = "anthropic") -> None:
        from anthropic import AsyncAnthropic

        self.name = name
        self.client = AsyncAnthropic(api_key=api_key, base_url=base_url, max_retries=1)

    async def stream(self, model: str, req: ChatRequest, result: StreamResult) -> AsyncIterator[str]:
        system = [{"type": "text", "text": s} for s in req.stable if s]
        if system:
            system[-1]["cache_control"] = {"type": "ephemeral"}
        kwargs: dict = {}
        if req.effort:
            kwargs["output_config"] = {"effort": req.effort}
        if not req.thinking and model.startswith("claude-haiku"):
            # Haiku allows thinking off at effort high or below: the fastest first token for short answers
            kwargs["thinking"] = {"type": "disabled"}
        t0 = time.perf_counter()
        async with self.client.messages.stream(
            model=model, max_tokens=req.max_tokens, system=system, messages=req.messages_with_images("anthropic"),
            timeout=req.timeout_s, **kwargs,
        ) as stream:
            async for text in stream.text_stream:
                if result.first_token_s is None:
                    result.first_token_s = time.perf_counter() - t0
                result.text += text
                yield text
            final = await stream.get_final_message()
        u = final.usage
        result.usage = Usage(u.input_tokens or 0, u.output_tokens or 0,
                             u.cache_read_input_tokens or 0, u.cache_creation_input_tokens or 0)
        result.model = final.model
        result.total_s = time.perf_counter() - t0


class OpenAICompatProvider:
    """OpenAI and every OpenAI-compatible endpoint (DeepSeek, Gemini, OpenRouter, Groq, Ollama, vLLM...)."""

    def __init__(self, api_key: str | None = None, base_url: str | None = None, name: str = "openai",
                 reasoning_effort_param: bool = False) -> None:
        from openai import AsyncOpenAI

        self.name = name
        self.reasoning_effort_param = reasoning_effort_param
        self.client = AsyncOpenAI(api_key=api_key or "not-needed", base_url=base_url, max_retries=1)

    async def stream(self, model: str, req: ChatRequest, result: StreamResult) -> AsyncIterator[str]:
        prefix = "\n\n".join(s for s in req.stable if s)
        messages = ([{"role": "system", "content": prefix}] if prefix else []) + req.messages_with_images("openai")
        kwargs: dict = {}
        if self.reasoning_effort_param and req.effort:
            kwargs["reasoning_effort"] = req.effort
        t0 = time.perf_counter()
        stream = await self.client.chat.completions.create(
            model=model, messages=messages, max_completion_tokens=req.max_tokens, stream=True,
            stream_options={"include_usage": True}, timeout=req.timeout_s, **kwargs,
        )
        async for chunk in stream:
            if chunk.choices:
                delta = chunk.choices[0].delta.content or ""
                if delta:
                    if result.first_token_s is None:
                        result.first_token_s = time.perf_counter() - t0
                    result.text += delta
                    yield delta
            if chunk.usage:
                u = chunk.usage
                details = getattr(u, "prompt_tokens_details", None)
                cached = (getattr(details, "cached_tokens", 0) or 0) if details else 0
                cached = cached or (getattr(u, "prompt_cache_hit_tokens", 0) or 0)  # DeepSeek
                result.usage = Usage(max(0, (u.prompt_tokens or 0) - cached), u.completion_tokens or 0, cached, 0)
            if chunk.model:
                result.model = chunk.model
        result.total_s = time.perf_counter() - t0


class ClaudeCodeProvider:
    """Uses the locally installed Claude Code CLI (``claude``) as the model, for personal use.

    Calls count against the user's own Claude subscription. One ``claude -p`` process is kept alive in
    stream-json mode so each request costs only model latency (about 1 s to first token with Haiku),
    not a process start. The system prompt is the stable prefix; each request is sent as the next user
    turn, so the conversation itself carries earlier transcript.

    A request that asks for no extended reasoning on a Haiku model (the dictation clean-up) runs
    with ``--effort <req.effort>``, as :class:`AnthropicProvider` disables thinking there: by default the CLI
    lets Haiku think first, which put 2-3 s of hidden reasoning before every quick answer (measured).

    A request given up before its reply ends (an answer no longer needed, a timeout) is interrupted: the CLI
    gets an ``interrupt`` control request, which ends the turn at once and keeps the process and its
    conversation; the rest of that reply is read and thrown away in the background before the next request
    starts (measured: the CLI answers the interrupt within 10 ms). A process that sends nothing for
    ``stall_s`` seconds in the middle of a quick request (Haiku with ``--effort``: short answers, polish;
    ``stall_slow_s`` for the others, which may think or read a long prompt first) is killed and the request
    fails, so the next one starts a fresh process instead of waiting behind a hung one.

    By default the process has no tools and no MCP servers. ``tools`` (the CLI's ``--tools`` list, e.g.
    "WebSearch") and ``extra_args`` (e.g. ``--mcp-config``, ``--allowedTools``) give it some; a turn
    that uses them is still one request here, and ``on_event`` (a callback) is given every stream-json event of
    it, so the caller sees the tool calls and what they returned. ``effort`` is the ``--effort`` of a process
    whose model gets none from :func:`cli_effort`.
    """

    def __init__(self, exe: str | None = None, name: str = "claude_code", workdir: str | None = None,
                 max_context_tokens: int = 80_000, stall_s: float = 15.0, stall_slow_s: float = 90.0,
                 drain_s: float = 5.0, tools: str = "", extra_args: tuple[str, ...] = (),
                 effort: str | None = None) -> None:
        import shutil
        from pathlib import Path

        self.name = name
        # The kept-alive conversation grows with every request, yet our requests are self-contained (each
        # carries all it needs): a long run of large requests read 261k tokens in one. Past this size the next
        # request starts a fresh conversation instead.
        # (Measured: a fresh process answers as fast as a warm one; the prompt cache is shared.)
        self.max_context_tokens = max_context_tokens
        self._last_in = 0
        self.exe = exe or os.environ.get("AIRVIBE_CLAUDE_EXE") or _find_claude_exe() or shutil.which("claude")
        self.workdir = workdir or str(Path.home())
        self._proc = None
        self._key: tuple[str, str, str | None] | None = None
        self._lock = None
        # a request given up before its result (timeout, cancel) leaves its reply in the pipe; the next request
        # would read that reply as its own: it is interrupted and drained (_abandon), or, when that fails, a
        # fresh process is started instead
        self._unfinished = False
        self.stall_s = stall_s  # nothing at all from the process for this long during a request: it is hung
        self.stall_slow_s = stall_slow_s
        self.drain_s = drain_s  # an interrupted reply must end within this, or the process is replaced
        self._interrupts = 0
        self._forget = False
        self.tools = tools
        self.extra_args = tuple(extra_args)
        self.effort = effort
        self.on_event = None  # callback(dict): every stream-json event of the running request

    def _needs_restart(self, model: str, system: str, effort: str | None = None) -> bool:
        alive = self._proc is not None and self._proc.returncode is None and self._key == (model, system, effort)
        return not alive or self._unfinished or self._forget or self._last_in > self.max_context_tokens

    def starts_fresh(self, model: str, req: ChatRequest) -> bool:
        """Whether ``req`` would start a new conversation (one that knows nothing of the earlier requests)."""
        system = "\n\n".join(s for s in req.stable[:2] if s)
        return self._needs_restart(model, system, cli_effort(model, req) or self.effort)

    def forget(self) -> None:
        """Start the next request in a fresh conversation (what earlier replies said no longer steers it)."""
        self._forget = True

    async def _ensure(self, model: str, system: str, effort: str | None = None):
        import asyncio
        import tempfile
        from pathlib import Path

        if not self._needs_restart(model, system, effort):
            return self._proc
        await self._stop_proc()
        self._last_in = 0
        self._unfinished = self._forget = False
        empty = tempfile.mkdtemp(prefix="airvibe-cc-")  # no project CLAUDE.md, no tools, no MCP
        # a long system prompt easily exceeds the 32k-character Windows command line: use a file
        prompt_file = Path(empty) / "system.txt"
        prompt_file.write_text(system, encoding="utf-8")
        base = list(self.exe) if isinstance(self.exe, list | tuple) else [self.exe]
        self._proc = await asyncio.create_subprocess_exec(
            *base, "-p", "--model", model, "--input-format", "stream-json", "--output-format", "stream-json",
            "--include-partial-messages", "--verbose", "--system-prompt-file", str(prompt_file), "--tools", self.tools,
            "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence",
            *(["--effort", effort] if effort else []), *self.extra_args,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            cwd=empty, limit=1 << 24, env=child_env(),  # not a child of the session that started AirVibe
        )
        self._key = (model, system, effort)
        return self._proc

    async def stream(self, model: str, req: ChatRequest, result: StreamResult) -> AsyncIterator[str]:
        import json

        system = "\n\n".join(s for s in req.stable[:2] if s)
        prompt = req.last_user_blocks("anthropic") if req.images else (req.messages[-1]["content"] if req.messages else "")
        if self._lock is None:
            self._lock = asyncio.Lock()
        await self._lock.acquire()  # one request at a time; restarts happen under the lock too
        handed_over = False  # the lock goes to the background drain of an abandoned reply
        try:
            effort = cli_effort(model, req) or self.effort
            proc = await self._ensure(model, system, effort)
            stall = self.stall_s if effort else self.stall_slow_s
            t0 = time.perf_counter()
            self._unfinished = True  # until this request's result has been read
            proc.stdin.write((json.dumps({"type": "user", "message": {"role": "user", "content": prompt}},
                                         ensure_ascii=False) + "\n").encode("utf-8"))
            await proc.stdin.drain()
            try:
                while True:
                    line = await self._readline(proc, stall)
                    if not line:
                        self._proc = None
                        raise RuntimeError("Claude Code process exited (is `claude` logged in?)")
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if self.on_event is not None:
                        self.on_event(ev)
                    if ev.get("type") == "stream_event":
                        d = ev.get("event", {}).get("delta", {})
                        if d.get("type") == "text_delta" and d.get("text"):
                            if result.first_token_s is None:
                                result.first_token_s = time.perf_counter() - t0
                            result.text += d["text"]
                            yield d["text"]
                    elif ev.get("type") == "result":
                        self._unfinished = False
                        result.usage = self._usage(ev)
                        result.model = f"claude-code/{model}"
                        result.total_s = time.perf_counter() - t0
                        if ev.get("is_error") or api_error(str(ev.get("result") or result.text)):
                            msg = str(ev.get("result") or result.text)[:300]
                            until = limit_until(msg)
                            if until is not None:
                                raise ProviderLimited(msg, until)
                            raise RuntimeError(msg[:200])
                        return
            finally:
                if self._unfinished and self._proc is proc and proc.returncode is None:
                    handed_over = self._abandon(proc)  # given up before its result (cancelled, timed out)
        finally:
            if not handed_over:
                self._lock.release()

    def _usage(self, ev: dict) -> Usage:
        u = ev.get("usage") or {}
        usage = Usage(u.get("input_tokens", 0) or 0, u.get("output_tokens", 0) or 0,
                      u.get("cache_read_input_tokens", 0) or 0, u.get("cache_creation_input_tokens", 0) or 0)
        self._last_in = usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens
        return usage

    async def _readline(self, proc, stall: float) -> bytes:
        """The next line from the process; a process silent for ``stall`` seconds is killed (the watchdog)."""
        try:
            return await asyncio.wait_for(proc.stdout.readline(), stall)
        except TimeoutError:
            await self._stop_proc()
            raise TimeoutError(f"Claude Code sent nothing for {stall:.0f} s; it is restarted") from None

    def _abandon(self, proc) -> bool:
        """Interrupt the turn a caller gave up on and read its end in the background, keeping the process.

        Returns True when the drain took over the lock (it releases it), False when the process was killed."""
        import json

        self._interrupts += 1
        rid = f"airvibe-interrupt-{self._interrupts}"
        try:
            proc.stdin.write((json.dumps({"type": "control_request", "request_id": rid,
                                          "request": {"subtype": "interrupt"}}) + "\n").encode("utf-8"))
            asyncio.ensure_future(self._drain(proc, rid))
            return True
        except (OSError, RuntimeError):  # the pipe is gone, or no running loop (shutdown)
            proc.kill()
            self._proc = None
            return False

    async def _drain(self, proc, rid: str) -> None:
        """Read what is left of an interrupted turn: up to its result (and the interrupt's own answer)."""
        import json

        try:
            got_result = got_answer = False
            deadline = time.monotonic() + self.drain_s
            while not (got_result and got_answer):
                left = deadline - time.monotonic()
                if got_result:  # a CLI that does not answer the interrupt: the turn is over anyway
                    left = min(left, 1.0)
                if left <= 0:
                    break
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), left)
                except TimeoutError:
                    break
                if not line:
                    break
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if ev.get("type") == "result":
                    got_result = True
                    self._usage(ev)
                elif ev.get("type") == "control_response" and (ev.get("response") or {}).get("request_id") == rid:
                    got_answer = True
            if got_result and self._proc is proc and proc.returncode is None:
                self._unfinished = False  # the conversation goes on in the same process
            else:
                await self._stop_proc()  # still talking or gone: the next request starts a fresh one
        except Exception:  # noqa: BLE001 - never leave the lock held
            await self._stop_proc()
        finally:
            self._lock.release()

    async def close(self) -> None:
        await self._stop_proc()

    async def _stop_proc(self) -> None:
        if self._proc and self._proc.returncode is None:
            try:
                self._proc.stdin.close()
                self._proc.kill()
                await asyncio.wait_for(self._proc.wait(), timeout=5)  # let the transport close cleanly
            except (ProcessLookupError, OSError, TimeoutError):
                pass
        self._proc = None


def cli_effort(model: str, req: ChatRequest) -> str | None:
    """``--effort`` for a Claude Code process: only where the API provider turns thinking off (Haiku)."""
    if req.thinking or not req.effort or "haiku" not in model.lower():
        return None
    return req.effort


def _find_claude_exe() -> str | None:
    """The native binary behind npm's ``claude.cmd`` (calling the .cmd would mangle multi-line args)."""
    import shutil
    from pathlib import Path

    cmd = shutil.which("claude.cmd") or shutil.which("claude")
    if not cmd:
        return None
    exe = Path(cmd).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    return str(exe) if exe.exists() else None


class ScriptedProvider:
    """Test double: streams canned replies with configurable delays."""

    def __init__(self, replies: list[str], first_token_delay: float = 0.0, chunk: int = 8, name: str = "scripted"):
        self.name = name
        self.replies = list(replies)
        self.first_token_delay = first_token_delay
        self.chunk = chunk
        self.requests: list[ChatRequest] = []

    async def stream(self, model: str, req: ChatRequest, result: StreamResult) -> AsyncIterator[str]:
        import asyncio

        self.requests.append(req)
        reply = self.replies.pop(0) if self.replies else "NONE"
        t0 = time.perf_counter()
        await asyncio.sleep(self.first_token_delay)
        for i in range(0, len(reply), self.chunk):
            piece = reply[i : i + self.chunk]
            if result.first_token_s is None:
                result.first_token_s = time.perf_counter() - t0
            result.text += piece
            yield piece
            await asyncio.sleep(0)
        result.usage = Usage(sum(len(s) for s in req.stable) // 4, len(reply) // 4)
        result.model = model
        result.total_s = time.perf_counter() - t0
