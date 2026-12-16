"""The waiting list behind the ❓ notice and the ask sound: a sound only for an entry the list did not have
(same source, same id), once; one that flickers out and back within two minutes, an item whose question was
re-posted, or one listed before a restart makes none; handled entries leave at the next poll; every source is
listed with its source; each sound is a line in vibe_asks.log."""

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest
from test_ask_sound import FAKE, _chat, _orca, idle, make
from test_orca_driver import FakeOrca
from test_orca_voice import _item

from airvibe.vibe import VibeSettings
from airvibe.vibe_hub import VibeHub


def _hub(tmp_path, fake, **kw):
    """The hub on a fake Orca; every ask sound it asks for is counted, its waiting list runs on a fake clock."""
    hub, events, _, out = _orca(tmp_path, fake, **kw)
    chimes = []
    real = hub.talk.ask_chime

    def counted():
        chimes.append(1)
        return real()

    hub.talk.ask_chime = counted
    now = [1000.0]
    hub.waiting.clock = lambda: now[0]
    return hub, events, chimes, now, out


def listed(events):
    """What the overlay shows now: the last waiting list sent, as (key, source)."""
    last = [e for e in events if e["type"] == "vibe_waiting"]
    return [(x["key"], x["source"]) for x in last[-1]["entries"]] if last else []


def asklog(tmp_path):
    p = tmp_path / "vibe_asks.log"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def test_a_new_entry_sounds_once_and_is_shown_and_handled_ones_leave(tmp_path):
    fake = FakeOrca(bots=("调度 Hub",))
    a = _chat("c1", "修登录页")
    fake.chats = [a]
    hub, events, chimes, _, out = _hub(tmp_path, fake)

    async def go():
        await hub.orca_poll()  # nothing waits
        a["state"] = "waiting"
        fake.pending["c1"] = "用 JWT 吗？"
        await hub.orca_poll()
        key = f"agent:{hub.asks['chat:c1'].n}"
        assert len(chimes) == 1 and listed(events) == [(key, "chat")]  # new: one sound, shown with its source
        await hub.orca_poll()
        await hub.orca_poll(items=True)
        assert len(chimes) == 1 and listed(events) == [(key, "chat")]  # the same entry again: no sound
        await idle(hub.talk)
        assert out.kinds() == ["sound"]
        a["state"] = "done"  # handled in Orca
        await hub.orca_poll()
        assert listed(events) == []  # gone at the next poll
        return key

    key = asyncio.run(go())
    log = asklog(tmp_path)
    assert f"chime: {key} [chat]" in log and f"settled: {key} [chat]" in log and log.count("chime:") == 1


def test_an_entry_that_flickers_out_and_back_makes_no_second_sound(tmp_path):
    fake = FakeOrca(bots=("调度 Hub",))
    a = _chat("c1", "修登录页", "waiting")
    fake.chats = [a, _chat("c0", "别的")]
    hub, events, chimes, now, _ = _hub(tmp_path, fake)

    async def go():
        await hub.orca_poll()  # c1 already waits when AirVibe starts: one sound
        a["state"] = "working"
        await hub.orca_poll()
        assert listed(events) == []
        now[0] += 30
        a["state"] = "blocked"  # back within two minutes: the same entry
        await hub.orca_poll()
        assert len(chimes) == 1 and len(listed(events)) == 1  # shown again, no sound
        a["state"] = "done"
        await hub.orca_poll()
        now[0] += 150
        a["state"] = "waiting"  # stopped again much later: new
        await hub.orca_poll()
        assert len(chimes) == 2

    asyncio.run(go())
    assert "back after 30s" in asklog(tmp_path)


def test_a_reposted_item_question_and_a_restart_make_no_sound(tmp_path):
    """A bot's Needs-you item that stays open. Its question re-posted (a new event id) is the same
    entry; after AirVibe restarts it is listed again without a sound; only an item that is really new sounds."""
    fake = FakeOrca(bots=("调度 Hub",))
    item = _item(number=12, uid="a1b2", question="v2 要不要先发到测试环境？", chat="bot-调度")
    fake.items = {"调度 Hub": [item]}
    hub, events, chimes, _, _ = _hub(tmp_path, fake)

    async def go():
        await hub.orca_poll()
        assert len(chimes) == 1 and listed(events) == [("item:a1b2:0", "item")]
        item["question"]["eventId"] = "e10"  # the bot posted the question again
        await hub.orca_poll(items=True)
        assert len(chimes) == 1 and listed(events) == [("item:a1b2:0", "item")]
        await hub.close()

    asyncio.run(go())
    hub2, events2, chimes2, _, _ = _hub(tmp_path, fake)  # AirVibe restarted (same vibe_state.json)
    fake.items["调度 Hub"].append(_item(number=61, uid="9f1", question="周六去哪家店？", chat="bot-调度"))

    async def again():
        await hub2.orca_poll()
        assert listed(events2) == [("item:a1b2:0", "item"), ("item:9f1:0", "item")]  # both shown
        assert len(chimes2) == 1  # for #61 only
        await hub2.close()

    asyncio.run(again())
    assert "back (restart): item:a1b2:0" in asklog(tmp_path)


def test_a_chat_that_asks_again_right_after_a_spoken_answer_is_shown(tmp_path):
    """It used to be hidden for a minute after the answer (Orca's list says "waiting" a while longer)."""
    fake = FakeOrca(bots=("调度 Hub",))
    a = _chat("c1", "修登录页")
    fake.chats = [a]
    hub, events, _, _, _ = _hub(tmp_path, fake)

    async def go():
        await hub.orca_poll()
        a["state"] = "waiting"
        fake.pending["c1"] = "用 JWT 吗？"
        await hub.orca_poll()
        await hub.answer(hub.asks["chat:c1"], "用 JWT")
        assert listed(events) == []
        fake.pending["c1"] = "token 放 cookie 吗？"  # seconds later, a new question; Orca still says waiting
        await hub.orca_poll()
        assert [k for k, _ in listed(events)] == [f"agent:{hub.asks['chat:c1'].n}"]
        assert "token 放 cookie 吗？" in [e for e in events if e["type"] == "vibe_waiting"][-1]["entries"][0]["text"]

    asyncio.run(go())


async def test_a_sessions_own_question_is_listed_as_one(tmp_path):
    events = []
    t, _, _, _ = make()
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, lang="zh", exe=FAKE, talk=t,
                  state_path=tmp_path / "vibe_state.json")
    chimes = []
    t.ask_chime = lambda: chimes.append(1) or True
    try:
        hub._on_event(1, {"type": "vibe_done", "ok": True, "result": "改好了。\n[ask] 要合并到 main 吗 | 合并 | 先不合并"})
        hub._on_event(1, {"type": "vibe_done", "ok": True, "result": "[ask] 要合并到 main 吗 | 合并 | 先不合并"})
        assert listed(events) == [("agent:1", "session")] and len(chimes) == 1
        hub._on_event(1, {"type": "vibe_user", "text": "合并"})
        assert listed(events) == []
    finally:
        await hub.close()


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_overlay_shows_the_engines_list_under_node():
    script = Path(__file__).parent / "js" / "overlay_waiting.test.cjs"
    p = subprocess.run([shutil.which("node"), str(script)], check=False, capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
