import asyncio
import sys
from pathlib import Path

from airvibe.notify import Notifier, idle_seconds
from airvibe.vibe import VibeSettings
from airvibe.vibe_hub import VibeHub

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]


def test_sends_only_when_away_and_fills_in_the_text():
    sent = []
    n = Notifier(cmd=["bot", "send", "--text", "{text}"], away_s=300, idle=lambda: 10, run=sent.append)
    assert n("1号完成了") is False and sent == []  # at the keyboard: nothing
    n.idle = lambda: 600
    assert n("1号完成了") is True
    assert sent == [["bot", "send", "--text", "1号完成了"]]
    # no placeholder: the text goes last; away_s = 0 sends even at the keyboard
    m = Notifier(cmd=["ntfy", "publish", "topic"], away_s=0, idle=lambda: 1, run=sent.append)
    m("done")
    assert sent[-1] == ["ntfy", "publish", "topic", "done"]
    # an OS that cannot say how long it has been idle counts as away
    assert Notifier(cmd=["x"], idle=lambda: None, run=sent.append)("hi") is True


def test_from_config():
    assert not Notifier.from_config({}).enabled
    n = Notifier.from_config({"notify_cmd": ["a", "{text}"], "notify_away_s": 60})
    assert n.enabled and n.cmd == ["a", "{text}"] and n.away_s == 60


def test_idle_seconds_is_a_number_on_windows():
    v = idle_seconds()
    assert v is None if sys.platform != "win32" else v >= 0


async def _settle(hub, events, done_n, timeout=10):
    for _ in range(int(timeout / 0.02)):
        if sum(e["type"] == "vibe_done" for e in events) >= done_n and not hub.busy and not hub._in_flight():
            return
        await asyncio.sleep(0.02)


async def test_orchestrator_sends_one_message_when_the_whole_job_is_done(tmp_path):
    events, msgs = [], []
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), events.append, exe=FAKE, notify=lambda t: msgs.append(t) or True)
    hub.REPORT_WAIT_S = 0
    await hub.command('两件事 <dispatch to="1">改文档</dispatch><dispatch to="2">补测试</dispatch>')
    await _settle(hub, events, 4)  # 0 plans, 1 and 2 work, 0 sums up (maybe twice if reports come apart)
    await asyncio.sleep(0.2)
    await hub.close()
    assert len(msgs) == 1 and msgs[0].startswith("AirVibe · 0号完成了")


async def test_failures_always_send_and_without_orchestrator_each_turn_does(tmp_path):
    msgs = []
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), lambda ev: None, exe=FAKE,
                  notify=lambda t: msgs.append(t) or True)
    hub._agent(1)
    hub._on_event(1, {"type": "vibe_done", "result": "测试都过了。另外改了文档。", "ok": True})
    hub._on_event(1, {"type": "vibe_done", "result": "pytest 挂了", "ok": False})
    await hub.close()
    assert msgs == ["AirVibe · 1号完成了。测试都过了。", "AirVibe · 1号出错了。 pytest 挂了"]
