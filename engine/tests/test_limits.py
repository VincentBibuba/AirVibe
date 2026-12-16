import time

from airvibe.llm.providers import ScriptedProvider
from airvibe.llm.router import AllTargetsFailed, CostMeter, Router, Target
from airvibe.llm.types import ChatRequest, ProviderLimited, StreamResult, limit_until

NOW = time.mktime((2026, 12, 1, 14, 0, 0, 0, 0, -1))


def test_limit_messages_are_recognised():
    assert limit_until("Claude AI usage limit reached|1796200000", NOW) == 1796200000
    assert limit_until("You've hit your limit · resets 3pm", NOW) == NOW + 3600
    assert limit_until("rate limit: try again in 20 minutes", NOW) == NOW + 1200
    assert limit_until("Usage limit reached", NOW) == NOW + 900  # no time given: 15 minutes
    assert limit_until("resets 1pm, usage limit", NOW) == NOW + 23 * 3600  # already past today -> tomorrow
    assert limit_until("Connection reset by peer", NOW) is None


class Limited:
    name = "cc"

    def __init__(self):
        self.calls = 0

    async def stream(self, model, req, result):
        self.calls += 1
        raise ProviderLimited("usage limit reached", time.time() + 600)
        yield ""  # pragma: no cover


async def _run(router):
    out = ""
    async for d in router.stream("fast", ChatRequest(stable=["s"], messages=[{"role": "user", "content": "q"}]),
                                 StreamResult()):
        out += d
    return out


async def test_limited_target_cools_down_and_falls_back():
    limited = Limited()
    backup = ScriptedProvider(["KIND: answer\nHEAD: backup", "KIND: answer\nHEAD: backup again"])
    status = []
    router = Router({"fast": [Target(limited, "haiku"), Target(backup, "other")]}, CostMeter())
    router.on_status = status.append
    assert "backup" in await _run(router)
    assert "backup again" in await _run(router)
    assert limited.calls == 1  # skipped while cooling down
    assert status and status[0]["type"] == "ai_limited" and status[0]["until"] > time.time()


async def test_all_limited_raises_with_resume_time():
    router = Router({"fast": [Target(Limited(), "haiku")]}, CostMeter())
    try:
        await _run(router)
    except AllTargetsFailed as e:
        assert "usage limit" in str(e)
    try:
        await _run(router)
        raise AssertionError("expected AllTargetsFailed")
    except AllTargetsFailed as e:
        assert "limited until" in str(e)


def test_claude_code_conversation_is_restarted_when_it_grows_too_big():
    from types import SimpleNamespace

    from airvibe.llm.providers import ClaudeCodeProvider

    p = ClaudeCodeProvider(exe="claude", max_context_tokens=80_000)
    p._proc, p._key = SimpleNamespace(returncode=None), ("m", "sys", None)
    p._last_in = 40_000
    assert not p._needs_restart("m", "sys")  # small: keep the warm process
    p._last_in = 261_000  # what one large request read after a long run
    assert p._needs_restart("m", "sys")
    p._last_in = 0
    assert p._needs_restart("m", "other system prompt")  # the fact sheet replaced the profile


async def test_claude_code_runs_haiku_with_the_requests_effort(tmp_path, monkeypatch):
    """The CLI lets Haiku think before a quick answer unless --effort is given (2-3 s, measured)."""
    import json
    import sys
    from pathlib import Path

    from airvibe.llm.providers import ClaudeCodeProvider
    from airvibe.llm.types import ChatRequest, StreamResult

    args = tmp_path / "args.jsonl"
    monkeypatch.setenv("AIRVIBE_FAKE_LOG", str(tmp_path / "fake.log"))
    monkeypatch.setenv("AIRVIBE_FAKE_ARGS", str(args))
    p = ClaudeCodeProvider(exe=[sys.executable, str(Path(__file__).with_name("fake_claude_provider.py"))])

    async def ask(model, **kw):
        async for _ in p.stream(model, ChatRequest(stable=["sys"], messages=[{"role": "user", "content": "q"}], **kw),
                                StreamResult()):
            pass

    await ask("haiku")  # quick answers: effort "low", thinking off
    await ask("haiku")  # same process
    await ask("opus")  # another model keeps the CLI's own default
    await ask("haiku", thinking=True)
    await p.close()
    runs = [json.loads(line) for line in args.read_text(encoding="utf-8").splitlines()]
    efforts = [r[r.index("--effort") + 1] if "--effort" in r else None for r in runs]
    assert efforts == ["low", None, None]


async def test_oversized_conversation_is_replaced_on_the_next_request(tmp_path, monkeypatch):
    import sys
    from pathlib import Path

    from airvibe.llm.providers import ClaudeCodeProvider
    from airvibe.llm.types import ChatRequest, StreamResult

    log = tmp_path / "fake.log"
    monkeypatch.setenv("AIRVIBE_FAKE_LOG", str(log))
    p = ClaudeCodeProvider(exe=[sys.executable, str(Path(__file__).with_name("fake_claude_provider.py"))],
                           max_context_tokens=80_000)

    async def ask(text):
        r = StreamResult()
        async for _ in p.stream("m", ChatRequest(stable=["sys"], messages=[{"role": "user", "content": text}]), r):
            pass
        return r

    await ask("one")    # 51k tokens: keep the process
    await ask("two")    # 101k: too big
    r = await ask("three")  # a fresh process
    await p.close()
    rows = [line.split(" ", 1) for line in log.read_text(encoding="utf-8").splitlines()]
    pids = [pid for pid, _ in rows]
    assert [t for _, t in rows] == ["one", "two", "three"]
    assert pids[0] == pids[1] != pids[2]
    assert r.text == "ok" and r.usage.cache_read_tokens == 50_000  # its first message again


async def test_a_reply_left_behind_by_a_timeout_never_answers_the_next_request(tmp_path, monkeypatch):
    import asyncio
    import sys
    from pathlib import Path

    from airvibe.llm.providers import ClaudeCodeProvider
    from airvibe.llm.types import ChatRequest, StreamResult

    monkeypatch.setenv("AIRVIBE_FAKE_LOG", str(tmp_path / "fake.log"))
    monkeypatch.setenv("AIRVIBE_FAKE_ECHO", "1")
    p = ClaudeCodeProvider(exe=[sys.executable, str(Path(__file__).with_name("fake_claude_provider.py"))])

    async def ask(text):
        out = ""
        async for d in p.stream("m", ChatRequest(stable=["sys"], messages=[{"role": "user", "content": text}]),
                                StreamResult()):
            out += d
        return out

    try:
        await asyncio.wait_for(ask("slow first"), 0.2)
    except TimeoutError:
        pass
    assert await ask("second") == "second"  # not "slow first", which was still in the pipe
    await p.close()
