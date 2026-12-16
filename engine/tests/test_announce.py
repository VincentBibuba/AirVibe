"""One voice for everything AirVibe says: the "播报" switch (off by default), one utterance at a time, a newer
line of the same kind replacing a queued one, the speed, and the switch from the overlay, the settings and by voice."""

import asyncio
import io
import sys
import threading
import time
import types
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from airvibe import talk as talkmod
from airvibe.api.server import create_app
from airvibe.config import load_config
from airvibe.orca_voice import Ask
from airvibe.stt.base import SttResult
from airvibe.talk import (
    RATE,
    EdgeVoice,
    Speaker,
    Talk,
    TalkSettings,
    backends_for,
    edge_rate,
    parse_announce_command,
    sapi_rate,
)
from airvibe.vibe import VibeSettings
from airvibe.vibe_hub import VibeHub

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]


class Voice:
    """A voice that takes ``seconds`` of audio per line."""

    name = "fake"

    def __init__(self, seconds=0.15, latency=0.0, online=False):
        self.seconds, self.latency, self.online = seconds, latency, online
        self.said = []

    def has(self, lang):
        return True

    def synth(self, text, lang):
        time.sleep(self.latency)  # an online voice takes a while before the first sound
        self.said.append(text)
        return np.full(int(RATE * self.seconds), 0.1, dtype=np.float32)


class Meter:
    """The output device: how many utterances play at the same moment, and when each played."""

    def __init__(self):
        self.lock = threading.Lock()
        self.active = self.peak = 0
        self.spans = []

    def sink(self):
        meter = self

        class Sink:
            def __init__(self):
                with meter.lock:
                    meter.active += 1
                    meter.peak = max(meter.peak, meter.active)
                self.start = time.monotonic()

            def write(self, block):
                time.sleep(block.size / RATE)  # in real time, like the sound card

            def close(self, drop):
                with meter.lock:
                    meter.active -= 1
                meter.spans.append((self.start, time.monotonic()))

        return Sink()


def make(announce=True, talk=False, seconds=0.15, latency=0.0, online=False):
    events, voice, meter = [], Voice(seconds, latency, online), Meter()
    sp = Speaker([voice], sink_factory=meter.sink)
    t = Talk(TalkSettings(talk=talk), events.append, speaker=sp, lang="zh", announce=announce)
    return t, voice, meter, events


async def idle(t, timeout=5.0):
    for _ in range(int(timeout / 0.01)):
        if not t.active:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("still speaking")


# ---- the queue -------------------------------------------------------------------------------------------
async def test_two_lines_fired_together_play_one_after_the_other():
    t, voice, meter, _ = make()
    assert t.say("1号完成了。", kind="done:1") and t.say("修登录页在问：要合并吗？", kind="ask:c1")
    await idle(t)
    assert voice.said == ["1号完成了。", "修登录页在问：要合并吗？"]
    assert meter.peak == 1 and len(meter.spans) == 2  # never two at once
    (a0, a1), (b0, b1) = meter.spans
    assert b0 >= a1 and a1 - a0 >= 0.12 and b1 - b0 >= 0.12  # the second starts when the first has ended


async def test_a_waiting_line_is_fetched_ahead_from_an_online_voice():
    t, voice, meter, _ = make(seconds=0.5, latency=0.4, online=True)
    t.say("1号完成了。")
    t.say("2号完成了。")
    await idle(t)
    assert sorted(voice.said) == ["1号完成了。", "2号完成了。"] and meter.peak == 1  # the second fetched meanwhile
    (_, a1), (b0, _) = meter.spans
    assert b0 - a1 < 0.2  # without fetching ahead the second would wait the voice's 0.4 s


async def test_a_newer_line_of_the_same_kind_replaces_the_queued_one():
    t, voice, _, _ = make()
    t.say("正在读的一条。")
    t.say("1号完成了：第一版。", kind="done:1")
    t.say("2号完成了。", kind="done:2")
    t.say("1号完成了：第二版。", kind="done:1")  # the queued 1号 line is stale: replaced in its place
    await idle(t)
    assert voice.said == ["正在读的一条。", "1号完成了：第二版。", "2号完成了。"]


async def test_a_question_answered_elsewhere_is_not_read():
    t, voice, _, _ = make()
    t.say("正在读的一条。")
    t.say("修登录页在问：要合并吗？", kind="ask:chat:c1")
    t.drop("ask:chat:c1")
    await idle(t)
    assert voice.said == ["正在读的一条。"]


async def test_stop_clears_the_queue():
    t, voice, meter, _ = make(seconds=2.0)
    t.say("很长的一条。")
    t.say("下一条。")
    await asyncio.sleep(0.1)
    t.stop("button")
    await idle(t)
    assert voice.said == ["很长的一条。"] and meter.spans[0][1] - meter.spans[0][0] < 1.0


async def test_the_switch_off_silences_airvibes_lines_and_stops_the_one_being_read():
    t, voice, meter, events = make(announce=False, seconds=2.0)
    assert t.say("1号完成了。") is False  # off by default: nothing is read
    assert t.say("已回复：用 JWT。", own=True) is False  # an answer too, unless conversation mode is on
    t.set_announce(True)
    t.say("很长的一条。")
    t.say("排队的一条。")
    await asyncio.sleep(0.1)
    t.set_announce(False)
    await idle(t)
    assert voice.said == ["很长的一条。"] and meter.spans[0][1] - meter.spans[0][0] < 1.0
    assert [e["state"] for e in events if e["type"] == "vibe_talk"][-1] == "off"


async def test_a_reply_and_a_line_never_overlap_in_conversation_mode():
    t, voice, meter, _ = make(talk=True)
    t.sent(1)
    assert t.reply(1, "改好了，测试都过了。")
    t.say("2号完成了。", kind="done:2")
    await idle(t)
    assert voice.said == ["改好了，测试都过了。", "2号完成了。"] and meter.peak == 1


# ---- every source through the hub --------------------------------------------------------------------------
async def _fire_everything(hub, a=1):
    """A digest with a question in the same moment, a permission stop, an Orca question, a confirmation; from
    sessions ``a`` and ``a + 1`` (a question already listed is not announced again)."""
    hub._on_event(a, {"type": "vibe_done", "ok": True, "result": "改好了。\n[ask] 要合并到 main 吗 | 合并 | 先不合并"})
    hub._on_event(a + 1, {"type": "vibe_done", "ok": False, "result": "", "denied": ["Bash: rm -rf build"]})
    hub._announce(Ask("chat", "修登录页", "登录用 JWT 还是 session？", f"c{a}", key=f"chat:c{a}"))
    await hub.command("显示 10 条已完成")


async def test_the_switch_off_silences_every_source(tmp_path):
    events = []
    t, voice, meter, _ = make(announce=False, seconds=0.05)
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, lang="zh", exe=FAKE, talk=t)
    try:
        await _fire_everything(hub)
        await asyncio.sleep(0.1)
        assert voice.said == [] and not t.active
        assert any(e["type"] == "vibe_ask" for e in events)  # still on the overlay
        t.set_announce(True)
        await _fire_everything(hub, 3)  # new questions (the first ones are still listed)
        await idle(t)
        assert meter.peak == 1  # every source, one at a time
        said = " | ".join(voice.said)
        for part in ("3号完成了", "要合并到 main 吗", "rm -rf build", "登录用 JWT 还是 session", "已完成显示 10 条"):
            assert part in said
    finally:
        await hub.close()


async def test_the_switch_by_voice(tmp_path):
    t, voice, _, _ = make(announce=False)
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), [].append, lang="zh", exe=FAKE, talk=t)
    try:
        assert await hub.command("播报开") is None and t.announce  # handled by AirVibe, never sent
        await idle(t)
        assert voice.said == ["语音播报开了。"]
        assert await hub.command("关闭语音播报。") is None and not t.announce
        await asyncio.sleep(0.05)
        assert voice.said == ["语音播报开了。"] and not hub.agents
    finally:
        await hub.close()


@pytest.mark.parametrize(("text", "want"), [
    ("播报开", "on"), ("播报，开。", "on"), ("打开播报", "on"), ("开启语音播报", "on"), ("语音播报打开吧", "on"),
    ("播报关", "off"), ("关闭播报", "off"), ("关掉语音播报", "off"), ("别播报了", "off"), ("播报 off", "off"),
    ("読み上げオン", "on"), ("読み上げをオフにして", "off"),
    ("announcements on", "on"), ("Turn off voice announcements.", "off"), ("mute announcements", "off"),
    # a sentence that only mentions it still goes to the agent
    ("播报功能写好了吗", None), ("把播报改成1.5倍速", None), ("播报", None), ("", None),
])
def test_parse_announce_command(text, want):
    assert parse_announce_command(text) == want


# ---- speed -------------------------------------------------------------------------------------------------
def test_speed_for_each_voice():
    assert sapi_rate(1.0) == 0 and sapi_rate(1.5) == 4 and sapi_rate(3.0) == 10 and sapi_rate(9) == 10
    assert edge_rate(1.5) == "+50%" and edge_rate(1.0) == "+0%" and edge_rate(0.8) == "-20%"
    edge, win = backends_for(TalkSettings())  # default: the neural voices first, Windows when offline
    assert (edge.name, win.name, edge.rate, win.rate) == ("edge", "windows", "+50%", 4)
    assert [b.name for b in backends_for(TalkSettings(talk_tts="auto"))] == ["windows", "edge"]
    assert [b.name for b in backends_for(TalkSettings(talk_tts="windows"))] == ["windows"]


def test_the_edge_voice_is_asked_for_the_speed(monkeypatch):
    asked = []

    class Communicate:
        def __init__(self, text, voice, rate="+0%"):
            asked.append((voice, rate))

        async def stream(self):
            buf = io.BytesIO()
            sf.write(buf, np.zeros(2400, dtype=np.float32), RATE, format="WAV")
            yield {"type": "audio", "data": buf.getvalue()}

    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=Communicate))
    x = EdgeVoice(rate=1.5).synth("你好。", "zh")
    assert x is not None and asked == [("zh-CN-XiaoxiaoNeural", "+50%")]
    assert talkmod.EDGE_VOICES == {"zh": "zh-CN-XiaoxiaoNeural", "ja": "ja-JP-NanamiNeural", "en": "en-US-AvaNeural"}


def test_a_windows_voice_reads_about_1_5x_faster():
    pytest.importorskip("comtypes")
    normal, fast = talkmod.WindowsVoice(rate=1.0), talkmod.WindowsVoice(rate=1.5)
    lang = next((x for x in ("zh", "en", "ja") if normal.has(x)), None)
    if lang is None:
        pytest.skip("no Windows voice")
    text = {"zh": "二号完成了：登录页的测试全部通过，可以合并了。", "en": "Session two is done, all login tests pass.",
            "ja": "二号が終わりました。テストはすべて通りました。"}[lang]
    ratio = normal.synth(text, lang).size / fast.synth(text, lang).size
    assert 1.35 <= ratio <= 1.75


# ---- the switch in the API: overlay button, settings window, voice -----------------------------------------
class FakeEngine:
    name = "fake"

    def transcribe(self, audio, lang_hint=None, hotwords=None, context=None):
        return SttResult(text="", lang="en")


def _next(ws, kind):
    while True:
        ev = ws.receive_json()
        if ev.get("type") == kind:
            return ev


def test_announce_endpoints_and_settings(tmp_path, monkeypatch):
    played = []
    monkeypatch.setattr(Speaker, "_play_all", lambda self, parts: played.append(parts) or True)  # no real sound
    app = create_app(load_config(tmp_path), engine_factory=FakeEngine)
    with TestClient(app) as c:
        h = {"x-airvibe-token": (tmp_path / "api-token").read_text().strip()}
        assert c.get("/vibe/announce").status_code == 401
        assert c.get("/vibe/announce", headers=h).json() == {"on": False}  # off by default
        assert c.post("/vibe/announce", headers=h, json={"on": "yes"}).status_code == 400
        with c.websocket_connect(f"/ws?token={h['x-airvibe-token']}&replay=0") as ws:
            assert c.post("/vibe/announce", headers=h, json={"on": True}).json() == {"on": True}
            assert _next(ws, "vibe_announce")["on"] is True
            # the settings window: the same switch, applied at once
            r = c.put("/settings", headers=h, json={"values": {"vibe.announce": False}}).json()
            assert r["values"]["vibe.announce"] is False and r["restart"] == []
            assert _next(ws, "vibe_announce")["on"] is False
            # by voice
            assert c.post("/vibe/send", headers=h, json={"text": "播报开"}).json()["agent"] is None
            assert _next(ws, "vibe_announce")["on"] is True
        assert c.get("/vibe/announce", headers=h).json() == {"on": True}
        v = c.get("/settings", headers=h).json()["values"]
        assert v["vibe.announce"] is True and v["vibe.talk_rate"] == 1.5 and v["vibe.talk_tts"] == "edge"
    assert load_config(tmp_path).vibe["announce"] is True  # kept in settings.json across a restart
