import asyncio
import sys
from pathlib import Path

from airvibe.vibe import VibeAgent, VibeSettings
from airvibe.vibe_hub import VibeHub

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]


async def test_sessions_and_unfinished_tasks_survive_a_restart(tmp_path, monkeypatch):
    sent = []

    async def fake_send(self, text, images=None):
        self.busy = True
        sent.append((self.resume_id, text))

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    state = tmp_path / "vibe_state.json"
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), lambda ev: None, exe=FAKE, state_path=state)
    hub._agent(0).session_id = "sid-zero"
    hub.assign(1, "改登录页")
    hub.assign(1, "补测试")  # queued behind the first
    await asyncio.sleep(0.05)
    hub.agents[1].session_id = "sid-one"
    hub.status[1]["task"] = "改登录页"
    hub._board()
    assert state.exists()
    await hub.close()

    events = []  # AirVibe restarts
    hub2 = VibeHub(VibeSettings(workdir=str(tmp_path)), events.append, exe=FAKE, state_path=state)
    assert hub2.resume_ids == {0: "sid-zero", 1: "sid-one"}
    assert hub2.unfinished == [(1, "改登录页"), (1, "补测试")]
    assert hub2.status[1]["task"] == "改登录页" and hub2.status[1]["state"] == "idle"  # on the board right away
    restore = next(e for e in events if e["type"] == "vibe_restore")
    assert restore["count"] == 2 and "恢复任务" in restore["text"]
    # nothing runs by itself; "恢复任务" hands the tasks out again, in the resumed conversation
    sent.clear()
    await asyncio.sleep(0.05)
    assert sent == []
    assert await hub2.command("恢复任务") is None
    await asyncio.sleep(0.05)
    assert sent[0][0] == "sid-one" and sent[0][1].startswith("[note] AirVibe restarted") and sent[0][1].endswith("改登录页")
    assert hub2.queued[1][0].endswith("补测试") and not hub2.unfinished
    await hub2.close()


async def test_the_process_is_started_with_resume(tmp_path, monkeypatch):
    seen = []
    real = asyncio.create_subprocess_exec

    async def spy(*args, **kw):
        seen.append(args)
        return await real(*args, **kw)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spy)
    agent = VibeAgent(VibeSettings(workdir=str(tmp_path)), lambda ev: None, exe=FAKE)
    agent.resume_id = "abc-123"
    await agent.send("hi")
    await agent.close()
    assert "--resume" in seen[0] and seen[0][seen[0].index("--resume") + 1] == "abc-123"
    assert agent.resume_id == ""  # only for the first start


async def test_closing_a_session_forgets_it(tmp_path):
    state = tmp_path / "vibe_state.json"
    state.write_text('{"sessions": {"1": "sid-one", "2": "sid-two"}, "assigned": [[1, "x"]], "queued": [[2, "y"]]}',
                     encoding="utf-8")
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), lambda ev: None, exe=FAKE, state_path=state)
    await hub.reset(1)
    assert hub.resume_ids == {2: "sid-two"} and hub.unfinished == [(2, "y")]
    await hub.reset()
    assert hub.resume_ids == {} and hub.unfinished == []
    await hub.close()


async def test_switching_the_backend_starts_fresh_and_says_so_once(tmp_path):
    # after `airvibe setup --agent` moved from Codex back to Claude Code, session 0 resumed its old
    # conversation and said "1号现在切换到了 codex"; session 1 stayed on Codex
    state = tmp_path / "vibe_state.json"
    codex = VibeHub(VibeSettings(workdir=str(tmp_path), agent="codex"), lambda ev: None, exe=FAKE, state_path=state)
    assert codex.backend == "codex"
    codex.resume_ids = {1: "codex-sid"}
    codex.backends = {1: "codex"}
    codex.status[1] = {"agent": 1, "state": "idle", "summary": "改好了", "backend": "codex"}
    codex.unfinished = [(1, "补测试")]
    codex._board()
    await codex.close()

    events = []
    claude = VibeHub(VibeSettings(workdir=str(tmp_path)), events.append, exe=FAKE, state_path=state)
    assert claude.backend == "claude"
    assert claude.resume_ids == {} and claude.backends == {} and claude.unfinished == [] and 1 not in claude.status
    notice = [e for e in events if e["type"] == "vibe_restore"]
    assert len(notice) == 1 and notice[0]["count"] == 0 and "Codex" in notice[0]["text"] and "Claude Code" in notice[0]["text"]
    await claude.close()

    events.clear()  # the next start on the same backend: nothing to say, nothing old
    again = VibeHub(VibeSettings(workdir=str(tmp_path)), events.append, exe=FAKE, state_path=state)
    assert not [e for e in events if e["type"] == "vibe_restore"] and again.resume_ids == {}
    await again.close()


async def test_a_state_saved_before_the_backend_was_recorded_is_still_continued(tmp_path):
    state = tmp_path / "vibe_state.json"
    state.write_text('{"sessions": {"1": "sid-one"}}', encoding="utf-8")
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), lambda ev: None, exe=FAKE, state_path=state)
    assert hub.resume_ids == {1: "sid-one"}
    hub._board()
    assert '"backend": "claude"' in state.read_text(encoding="utf-8")
    await hub.close()
