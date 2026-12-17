"""A session idle for 10 minutes ends its agent process; its next command continues the same conversation."""

import asyncio
import sys
from pathlib import Path

import pytest

from airvibe.acp_agent import AcpAgent
from airvibe.vibe import VibeAgent, VibeSettings
from airvibe.vibe_hub import ORCH, VibeHub

FAKE_CLAUDE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]
FAKE_ACP = [sys.executable, str(Path(__file__).with_name("fake_acp.py"))]


async def until(cond):
    for _ in range(500):
        if cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


def agent_of(kind, tmp_path, events):
    s = VibeSettings(workdir=str(tmp_path))
    return VibeAgent(s, events.append, exe=FAKE_CLAUDE) if kind == "claude" else AcpAgent(s, events.append, "fake", FAKE_ACP)


@pytest.mark.parametrize("kind", ["claude", "acp"])
async def test_release_ends_the_process_and_the_next_command_continues_the_conversation(tmp_path, kind):
    events = []
    agent = agent_of(kind, tmp_path, events)
    assert not await agent.release()  # nothing has run yet
    await agent.send("slow one")
    assert not await agent.release()  # it works
    await until(lambda: not agent.busy)
    sid = agent.session_id = "fake-acp-0042"  # not the id a new conversation gets
    proc = agent._proc
    assert await agent.release()
    assert proc.returncode is not None and agent._proc is None and not await agent.release()
    await agent.send("two")
    await until(lambda: not agent.busy)
    assert agent.session_id == sid and agent._proc is not None and agent._proc.pid != proc.pid
    assert [e["ok"] for e in events if e["type"] == "vibe_done"] == [True, True]
    assert not [e for e in events if e["type"] == "vibe_error"]
    await agent.close()


@pytest.mark.parametrize("kind", ["claude", "acp"])
async def test_a_command_during_the_release_is_not_lost(tmp_path, kind):
    events = []
    agent = agent_of(kind, tmp_path, events)
    await agent.send("one")
    await until(lambda: not agent.busy)
    going = asyncio.ensure_future(agent.release())
    await asyncio.sleep(0)  # the release has begun and waits for the process to end
    await agent.send("two")
    await going
    await until(lambda: len([e for e in events if e["type"] == "vibe_done"]) == 2)
    assert "two" in agent.last_result and not [e for e in events if e["type"] == "vibe_error"]
    await agent.close()


async def test_released_in_another_project_claude_starts_anew(tmp_path):
    agent = agent_of("claude", tmp_path, [])
    await agent.send("one")
    await until(lambda: not agent.busy)
    agent.session_id = "fake-acp-0042"
    await agent.release()
    (tmp_path / "other").mkdir()
    agent.settings.workdir = str(tmp_path / "other")
    await agent.send("two")
    await until(lambda: not agent.busy)
    assert agent.session_id == "fake-session-0001" and agent.resume_id == ""
    await agent.close()


async def test_an_acp_agent_that_cannot_load_a_conversation_keeps_its_process(tmp_path):
    agent = agent_of("acp", tmp_path, [])
    await agent.send("one")
    await until(lambda: not agent.busy)
    agent._caps = {}
    assert not await agent.release() and agent._proc.returncode is None
    await agent.close()


@pytest.fixture
def make(tmp_path, monkeypatch):
    """A hub with a short idle time whose agents record release() and stay busy until the test says so."""
    released = []

    async def send(self, text, images=None):
        self.busy = True

    async def release(self):
        released.append(self)
        return True

    monkeypatch.setattr(VibeAgent, "send", send)
    monkeypatch.setattr(VibeAgent, "release", release)
    hub = VibeHub(VibeSettings(workdir=str(tmp_path), max_parallel=1), lambda ev: None, exe=["none"])
    hub.IDLE_RELEASE_S = 0.05
    hub.REPORT_WAIT_S = 0

    def gone():
        return sorted(n for n, a in hub.agents.items() if a in released)

    return hub, gone


async def done(hub, n, result="ok"):
    a = hub.agents[n]
    a.busy, a.last_result = False, result
    hub._on_event(n, {"type": "vibe_done", "result": result, "ok": True})


async def test_the_hub_releases_an_idle_session_and_not_one_that_works(make):
    hub, gone = make
    for n in (1, 2):
        await hub._agent(n).send("x")
    await done(hub, 1)
    await done(hub, 2)
    await hub.agents[2].send("more")
    await until(lambda: gone() == [1])
    await asyncio.sleep(0.15)
    assert gone() == [1]  # 2 works
    await done(hub, 2)
    await until(lambda: gone() == [1, 2])
    await hub.close()


async def test_a_question_a_waiting_task_and_work_handed_out_keep_the_process(make):
    hub, gone = make
    await hub._agent(1).send("x")
    await done(hub, 1, "[ask] CSV or Excel?")
    await hub._agent(2).send("x")
    hub.assign(3, "job")  # over max_parallel: it waits
    await hub._agent(3).send("the user's own")
    await done(hub, 3)
    await hub._agent(ORCH).send("x")
    await done(hub, ORCH)
    await asyncio.sleep(0.2)
    assert hub.status[1]["asking"] and hub.queued[3] and gone() == []
    hub.status[1].pop("asking")
    hub.waiting.settle("agent:1")
    await until(lambda: gone() == [1])  # looked at again after the same time
    await hub.close()
