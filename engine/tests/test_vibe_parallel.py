"""Session 0 gives work to as many sessions as it needs; ``[vibe] max_parallel`` of them work at once."""

import asyncio

import pytest

from airvibe import settings, vibe_hub
from airvibe.config import Config, load_config
from airvibe.vibe import VibeAgent, VibeSettings, max_parallel
from airvibe.vibe_hub import VibeHub, parse_dispatch, show_dispatch


@pytest.fixture
def make(tmp_path, monkeypatch):
    """hub(max_parallel, free GB) whose sessions stay busy until done(hub, n); ``sent``: (worktree, text)."""
    sent = []

    async def fake_send(self, text, images=None):
        self.busy = True
        sent.append((self.worktree, text))

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    (tmp_path / ".git").mkdir()

    def hub(limit="auto", free=64.0, **kw):
        monkeypatch.setattr(vibe_hub, "ram_free_now", lambda: free)
        h = VibeHub(VibeSettings(workdir=str(tmp_path), max_parallel=limit, **kw), lambda ev: None, exe=["none"])
        h.REPORT_WAIT_S = 0
        return h

    return hub, sent


async def done(hub, n, result="ok", **ev):
    a = hub.agents[n]
    a.busy, a.last_result = False, result
    hub._on_event(n, {"type": "vibe_done", "result": result, "ok": True, **ev})
    await asyncio.sleep(0.01)


def worked(sent):
    return [t for _, t in sent if not t.startswith("[report")]


def test_dispatch_to_any_session():
    reply = '<dispatch to="3">a</dispatch><dispatch to="12">b</dispatch><dispatch to="100">c</dispatch>'
    assert parse_dispatch(reply) == [(3, "a"), (12, "b"), (100, "c")]
    assert "**12号**：b" in show_dispatch(reply)


async def test_a_request_with_four_parts_opens_four_sessions_with_their_own_worktrees(make):
    hub, sent = make[0](), make[1]
    reply = "".join(f'<dispatch to="{n}">job {n}</dispatch>' for n in (1, 2, 3, 4))
    hub._agent(0).last_result = reply
    hub._on_event(0, {"type": "vibe_done", "result": reply, "ok": True})
    await asyncio.sleep(0.01)
    assert sent == [("", "job 1"), ("vibe-2", "job 2"), ("vibe-3", "job 3"), ("vibe-4", "job 4")]
    head = hub._orch_message("next")
    assert "#4 working" in head and "next new session: #5" in head
    await hub.close()


async def test_tasks_over_the_limit_wait_and_none_is_lost(make):
    hub, sent = make[0](limit=2), make[1]
    for n in range(1, 8):
        hub.assign(n, f"job {n}")
    await asyncio.sleep(0.01)
    assert worked(sent) == ["job 1", "job 2"]
    for n in range(1, 8):  # each one that ends lets the oldest waiting task start
        assert len([k for k in hub.agents if k and hub.agents[k].busy]) <= 2
        await done(hub, n)
    assert worked(sent) == [f"job {n}" for n in range(1, 8)] and not any(hub.queued.values())
    assert sum("[report from" in t for _, t in sent) >= 1
    await hub.close()


async def test_a_higher_limit_or_a_closed_session_starts_what_waits(make):
    hub, sent = make[0](limit=1), make[1]
    for n in (1, 2, 3):
        hub.assign(n, f"job {n}")
    await asyncio.sleep(0.01)
    hub.settings.max_parallel = 2
    hub.start_waiting()
    await asyncio.sleep(0.01)
    assert worked(sent) == ["job 1", "job 2"]
    await hub.reset(1)
    await asyncio.sleep(0.01)
    assert worked(sent) == ["job 1", "job 2", "job 3"]
    await hub.close()


@pytest.mark.parametrize(("free", "at_once"), [(0.0, 2), (3.0, 2), (6.0, 2), (7.0, 4), (10.0, 8), (64.0, 10)])
async def test_auto_goes_by_free_memory_and_never_below_two(make, free, at_once):
    hub, sent = make[0](free=free), make[1]
    for n in range(1, 11):
        hub.assign(n, f"job {n}")  # started together: what each will take is counted before it is taken
    await asyncio.sleep(0.01)
    assert len(worked(sent)) == at_once and sum(map(len, hub.queued.values())) == 10 - at_once
    await hub.close()


async def test_a_session_that_asks_keeps_its_queue_and_the_others_go_on(make):
    hub, sent = make[0](limit=1), make[1]
    for n, task in ((1, "first"), (1, "second"), (2, "other")):
        hub.assign(n, task)
    await asyncio.sleep(0.01)
    await done(hub, 1, "[ask] which one? | a | b")
    assert worked(sent) == ["first", "other"] and hub.queued[1] == ["second"]
    await done(hub, 2)
    assert worked(sent) == ["first", "other"]  # still waiting for the answer
    await hub.command("1号，a")
    await done(hub, 1)
    assert worked(sent) == ["first", "other", "a", "second"]
    await hub.close()


async def test_near_the_plans_limit_one_works_at_a_time_also_what_waited(make):
    hub, sent = make[0](limit=2), make[1]
    for n in (1, 2, 3, 4):
        hub.assign(n, f"job {n}")
    await asyncio.sleep(0.01)
    hub._on_event(0, {"type": "vibe_limits", "windows": {"seven_day": {"utilization": 0.93}}})
    await done(hub, 1)
    assert worked(sent) == ["job 1", "job 2"]  # 2 still works
    await done(hub, 2)
    assert worked(sent) == ["job 1", "job 2", "job 3"]
    await hub.close()


async def test_a_worker_that_dies_reports_and_lets_the_next_start(make, tmp_path):
    import sys

    hub = VibeHub(VibeSettings(workdir=str(tmp_path), max_parallel=1), lambda ev: None, exe=[sys.executable, "-c", "pass"])
    hub.REPORT_WAIT_S = 0
    agent = hub._agent(1)
    hub.assigned[1], hub.queued[2] = ["job 1"], ["job 2"]
    agent.busy = True

    class Ended:
        class stdout:
            @staticmethod
            async def readline():
                return b""

    await agent._read(Ended)
    await asyncio.sleep(0.01)
    assert not hub.assigned[1] and worked(make[1]) == ["job 2"]
    assert any("[report from #1] (failed)" in t for _, t in make[1])
    await hub.close()


async def test_unfinished_tasks_are_handed_out_one_after_the_other_without_session_0(make):
    hub, sent = make[0](limit=1, orchestrator=False), make[1]
    hub.unfinished = [(1, "a"), (1, "b"), (2, "c")]
    assert hub.resume_tasks() == 3
    for want in (["a"], ["a", "b"], ["a", "b", "c"]):
        await asyncio.sleep(0.01)
        assert [t[-1] for t in worked(sent)] == want
        await done(hub, next(k for k, a in hub.agents.items() if a.busy))
    assert not any(hub.assigned.values()) and not any(hub.queued.values())
    await hub.close()


async def test_a_number_that_is_no_session_gets_the_next_new_one(make):
    hub, sent = make[0](), make[1]
    hub.assign(1, "a")
    hub.assign(250, "b")
    await asyncio.sleep(0.01)
    assert sent == [("", "a"), ("vibe-2", "b")]
    await hub.close()


def test_the_status_line_stays_short_with_many_idle_sessions(make):
    hub = make[0]()
    for n in range(1, 61):
        hub._agent(n)
        hub.status[n].update(task=f"job {n}", ended=n)
    head = hub._orch_message("go").splitlines()[0]
    assert "#60 idle (last: job 60)" in head and "#1 idle" not in head and "48 more idle" in head
    assert "next new session: #61" in head


@pytest.mark.parametrize(("value", "want"), [("auto", 0), ("", 0), (None, 0), (3, 3), ("7", 7), (100, 100), (400, 100), (-1, 0), ("x", 0)])
def test_max_parallel_value(value, want):
    assert max_parallel(value) == want


def test_max_parallel_in_the_settings(tmp_path):
    key = "vibe.max_parallel"
    assert settings.values(Config(data_dir=tmp_path))[key] == "auto"
    assert settings.save(tmp_path, {key: "4"}) == [] and settings.values(load_config(tmp_path))[key] == 4
    settings.save(tmp_path, {key: ""})
    assert settings.values(load_config(tmp_path))[key] == "auto"
    for bad in ("0", "101", "1.5", "many", -2):
        with pytest.raises(ValueError):
            settings.save(tmp_path, {key: bad})
