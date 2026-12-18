"""The ask sound and the sticky ❓ notice: with "播报" off, one short sound per burst of new questions (none
with "播报" on, none while ``in_call()``, never over a line being read); the overlay's notice stays until the question is
settled (answered by voice, in Orca or in the session) or closed."""

import asyncio
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient
from test_orca_driver import FakeOrca

from airvibe import chime
from airvibe import talk as talkmod
from airvibe.api.server import create_app
from airvibe.config import load_config
from airvibe.stt.base import SttResult
from airvibe.talk import RATE, Speaker, Talk, TalkSettings
from airvibe.vibe import VibeSettings
from airvibe.vibe_hub import VibeHub

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]
SOUND = np.full(int(RATE * 0.1), 0.5, dtype=np.float32)  # what the tests' ask sound plays (the voice plays 0.1)


class Voice:
    name = "fake"
    online = False

    def __init__(self, seconds=0.1):
        self.seconds = seconds
        self.said = []

    def has(self, lang):
        return True

    def synth(self, text, lang):
        self.said.append(text)
        return np.full(int(RATE * self.seconds), 0.1, dtype=np.float32)


class Out:
    """The sound card: every sound or utterance played (one sink each), what it was and when, how many at once."""

    def __init__(self):
        self.lock = threading.Lock()
        self.active = self.peak = 0
        self.plays = []  # (kind, start, end)

    def sink(self):
        out = self

        class Sink:
            def __init__(self):
                with out.lock:
                    out.active += 1
                    out.peak = max(out.peak, out.active)
                self.start, self.kind = time.monotonic(), None

            def write(self, block):
                if self.kind is None:
                    self.kind = "sound" if abs(float(block[0]) - 0.5) < 1e-6 else "voice"
                time.sleep(block.size / RATE)

            def close(self, drop):
                with out.lock:
                    out.active -= 1
                    out.plays.append((self.kind, self.start, time.monotonic()))

        return Sink()

    def kinds(self):
        return [k for k, _, _ in sorted(self.plays, key=lambda p: p[1])]


def make(announce=False, talk=False, call=None, seconds=0.1):
    events, voice, out = [], Voice(seconds), Out()
    t = Talk(TalkSettings(talk=talk), events.append, speaker=Speaker([voice], sink_factory=out.sink), lang="zh",
             announce=announce, in_call=lambda: bool(call and call[0]), chime=lambda: SOUND)
    return t, voice, out, events


async def idle(t, timeout=5.0):
    for _ in range(int(timeout / 0.01)):
        if not t.active:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("still playing")


# ---- the sound itself ------------------------------------------------------------------------------------
def test_the_built_in_sound_is_short_and_soft():
    x = chime.builtin(RATE)
    assert x.dtype == np.float32 and 0.3 < x.size / RATE < 0.45
    assert 0.45 < float(np.abs(x).max()) <= 0.5 and np.isfinite(x).all()


def test_a_file_is_read_as_mono_at_the_voice_rate(tmp_path):
    t = np.arange(44100) / 44100
    stereo = np.stack([0.3 * np.sin(2 * np.pi * 440 * t)] * 2, axis=1)
    sf.write(tmp_path / "a.wav", stereo, 44100)
    x = chime.load(tmp_path / "a.wav", RATE)
    assert x.ndim == 1 and abs(x.size - RATE) < 50 and abs(float(np.abs(x).max()) - 0.3) < 0.02
    try:
        sf.write(tmp_path / "a.mp3", stereo, 44100, format="MP3")
        mp3 = True
    except Exception:  # noqa: BLE001 - a libsndfile without MP3 writing
        mp3 = False
    if mp3:
        assert abs(chime.load(tmp_path / "a.mp3", RATE).size - RATE) < RATE * 0.1  # the owner's sound is an .mp3
    sf.write(tmp_path / "long.wav", np.full(44100 * 10, 0.2), 44100)
    long = chime.load(f'"{tmp_path / "long.wav"}"', RATE)  # a path pasted with quotes
    assert long.size == RATE * chime.MAX_S and abs(float(long[-1])) < 0.01  # cut with a fade
    (tmp_path / "notes.txt").write_text("not audio", encoding="utf-8")
    for bad in (tmp_path / "missing.wav", tmp_path / "notes.txt"):
        with pytest.raises(ValueError):
            chime.load(bad, RATE)


def test_the_configured_sound_follows_the_setting_and_falls_back(tmp_path):
    setting = {"path": str(tmp_path / "missing.mp3")}
    sound = chime.AskSound(lambda: setting["path"], RATE)
    assert sound().size == chime.builtin(RATE).size  # a file that cannot be used: the built-in sound
    sf.write(tmp_path / "mine.wav", np.full(44100 // 2, 0.4), 44100)
    setting["path"] = str(tmp_path / "mine.wav")
    first = sound()
    assert abs(first.size - RATE // 2) < 50 and sound() is first  # decoded once


# ---- when it plays ---------------------------------------------------------------------------------------
async def test_one_sound_per_burst_of_new_asks():
    t, voice, out, _ = make()
    assert t.ask_chime() is True
    assert t.ask_chime() is False and t.ask_chime() is False  # the same burst
    await idle(t)
    assert out.kinds() == ["sound"] and voice.said == []
    t._chimed_at -= chime.GAP_S  # a new ask after the gap: a sound again
    assert t.ask_chime() is True
    await idle(t)
    assert out.kinds() == ["sound", "sound"]


async def test_no_sound_with_announcements_on_or_in_a_call():
    t, _, out, _ = make(announce=True)
    assert t.ask_chime() is False  # the question itself is read instead
    call = [True]
    t2, _, out2, _ = make(call=call)
    assert t2.ask_chime() is False  # in_call(): the overlay only
    call[0] = False
    assert t2.ask_chime() is True  # in_call() over: as usual
    await idle(t2)
    assert out.plays == [] and out2.kinds() == ["sound"]


async def test_the_sound_waits_for_a_reply_being_read_and_never_overlaps_it():
    t, _, out, events = make(talk=True, seconds=0.3)
    t.sent(1)
    assert t.reply(1, "改好了，测试都过了。")
    await asyncio.sleep(0.05)
    assert t.ask_chime() is True
    await idle(t)
    assert out.kinds() == ["voice", "sound"] and out.peak == 1
    (_, _, a1), (_, b0, _) = sorted(out.plays, key=lambda p: p[1])
    assert b0 >= a1
    assert [e["state"] for e in events if e["type"] == "vibe_talk"][-1] == "idle"  # the sound changes no state


async def test_stop_drops_a_queued_sound_and_turning_announcements_on_keeps_quiet():
    t, _, out, _ = make(talk=True, seconds=1.0)
    t.sent(1)
    t.reply(1, "很长的回复。")
    await asyncio.sleep(0.05)
    t.ask_chime()
    t.stop("button")
    await idle(t)
    assert "sound" not in out.kinds() and t._sounds == {}


# ---- through the hub: Orca chats and bots ----------------------------------------------------------------
def _orca(tmp_path, fake, **kw):
    events = []
    t, voice, out, _ = make(**kw)
    hub = VibeHub(VibeSettings(workdir="C:/AI", driver="orca", orca_cli="orca.exe", orca_hub="调度 Hub"), events.append,
                  state_path=tmp_path / "vibe_state.json", talk=t)
    hub._orca_cli._run = fake
    return hub, events, voice, out


def _chat(sid, title, state="working"):
    return {"orcaSessionId": sid, "kind": "chat", "state": state, "title": title, "updatedAt": 1}


def test_new_asks_in_orca_one_sound_and_the_notice_until_settled(tmp_path):
    fake = FakeOrca(bots=("调度 Hub",))
    a, b, c = _chat("c1", "修登录页"), _chat("c2", "写周报"), _chat("c3", "查日志")
    fake.chats = [a, b, c]
    hub, events, voice, out = _orca(tmp_path, fake)

    async def go():
        await hub.orca_poll()  # nothing waits
        a["state"], b["state"] = "blocked", "waiting"  # two chats stop in the same round
        fake.pending.update(c1="用 JWT 吗？", c2="发给谁？")
        await hub.orca_poll()
        await asyncio.sleep(0.2)
        c["state"] = "waiting"  # a third, a few seconds later: the same burst
        fake.pending["c3"] = "删旧日志吗？"
        await hub.orca_poll()
        await idle(hub.talk)
        asks = [e for e in events if e["type"] == "vibe_ask"]
        assert len(asks) == 3 and out.kinds() == ["sound"] and voice.said == []  # 播报 off: no speech, one sound
        keys = {e["who"]: e["key"] for e in asks}
        assert keys["修登录页"] == f"agent:{asks[0]['agent']}"
        await hub.orca_poll()  # still waiting: no new ask, no sound, nothing settled
        assert not [e for e in events if e["type"] == "vibe_ask_settled"]
        a["state"] = "done"  # answered in Orca
        await hub.orca_poll()
        assert [e["key"] for e in events if e["type"] == "vibe_ask_settled"] == [keys["修登录页"]]
        ask = hub.asks["chat:c2"]
        await hub.answer(ask, "发给部长")  # answered by voice
        assert [e["key"] for e in events if e["type"] == "vibe_ask_settled"][-1] == keys["写周报"]
        await idle(hub.talk)
        assert out.kinds() == ["sound"]

    asyncio.run(go())


def test_what_waited_at_start_is_one_sound_and_one_entry_each(tmp_path):
    fake = FakeOrca(bots=("调度 Hub",))
    fake.chats = [_chat("c1", "a", "waiting"), _chat("c2", "b", "blocked")]
    hub, events, _, out = _orca(tmp_path, fake)

    async def go():
        await hub.orca_poll()
        await idle(hub.talk)
        summary = [e for e in events if e["type"] == "vibe_ask"]
        assert [e["kind"] for e in summary] == ["summary"] and len(summary[0]["asks"]) == 2
        assert all(x["key"].startswith("agent:") for x in summary[0]["asks"])
        assert out.kinds() == ["sound"]
        fake.chats[0]["state"] = "done"
        await hub.orca_poll()
        settled = [e["key"] for e in events if e["type"] == "vibe_ask_settled"]
        assert settled == [summary[0]["asks"][0]["key"]]

    asyncio.run(go())


def test_announcements_on_read_the_question_instead_of_the_sound(tmp_path):
    fake = FakeOrca(bots=("调度 Hub",))
    a = _chat("c1", "修登录页")
    fake.chats = [a]
    hub, _, voice, out = _orca(tmp_path, fake, announce=True)

    async def go():
        await hub.orca_poll()
        a["state"] = "blocked"
        fake.pending["c1"] = "用 JWT 吗？"
        await hub.orca_poll()
        await idle(hub.talk)

    asyncio.run(go())
    assert out.kinds() == ["voice"] and "用 JWT 吗？" in voice.said[0]


def test_no_sound_while_a_call_is_recorded(tmp_path):
    fake = FakeOrca(bots=("调度 Hub",))
    a = _chat("c1", "修登录页")
    fake.chats = [a]
    call = [True]
    hub, events, _, out = _orca(tmp_path, fake, call=call)

    async def go():
        await hub.orca_poll()
        a["state"] = "blocked"
        await hub.orca_poll()
        await asyncio.sleep(0.2)

    asyncio.run(go())
    assert [e["type"] for e in events if e["type"] == "vibe_ask"] == ["vibe_ask"] and out.plays == []  # shown only


async def test_a_sessions_own_question_sounds_and_settles_when_answered(tmp_path):
    events = []
    t, _, out, _ = make()
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, lang="zh", exe=FAKE, talk=t)
    try:
        hub._on_event(1, {"type": "vibe_done", "ok": True, "result": "改好了。\n[ask] 要合并到 main 吗 | 合并 | 先不合并"})
        hub._on_event(2, {"type": "vibe_done", "ok": False, "result": "", "denied": ["Bash: rm -rf build"]})
        await idle(t)
        asks = [e for e in events if e["type"] == "vibe_ask"]
        assert [e["key"] for e in asks] == ["agent:1", "agent:2"] and out.kinds() == ["sound"]
        hub._on_event(1, {"type": "vibe_user", "text": "合并"})
        assert [e["key"] for e in events if e["type"] == "vibe_ask_settled"] == ["agent:1"]
        hub._on_event(1, {"type": "vibe_user", "text": "再跑一遍测试"})  # nothing was waiting any more
        assert len([e for e in events if e["type"] == "vibe_ask_settled"]) == 1
    finally:
        await hub.close()


# ---- settings and the 试听 button --------------------------------------------------------------------------
class FakeEngine:
    name = "fake"

    def transcribe(self, audio, lang_hint=None, hotwords=None, context=None):
        return SttResult(text="", lang="en")


def test_settings_and_the_try_buttons(tmp_path, monkeypatch):
    played = []
    monkeypatch.setattr(talkmod.Talk, "preview", lambda self, kind, sound=None: played.append(
        (kind, sound is not None)) or True)
    app = create_app(load_config(tmp_path), engine_factory=FakeEngine)
    with TestClient(app) as c:
        h = {"x-airvibe-token": (tmp_path / "api-token").read_text().strip()}
        s = c.get("/settings", headers=h).json()
        keys = {i["key"]: i for i in s["schema"]}
        assert keys["vibe.ask_sound"]["type"] == "text" and not keys["vibe.ask_sound"].get("restart")
        assert s["values"]["vibe.ask_sound"] == "" and s["values"]["vibe.ask_volume"] == 0.6
        talk = app.state.vibe["hub"].talk
        assert talk.chime().size == chime.builtin(RATE).size  # the built-in sound by default

        def put(**values):
            r = c.put("/settings", headers=h, json={"values": {f"vibe.{k}": v for k, v in values.items()}})
            assert r.json()["restart"] == []  # applies at once

        def hear(kind):
            played.clear()
            return c.post("/vibe/sound/test", headers=h, json={"kind": kind})

        assert c.post("/vibe/sound/test", json={"kind": "ask"}).status_code == 401 and hear("song").status_code == 400
        assert hear("ask").json() == {"ok": True, "silent": "", "waits": False} and played == [("ask", True)]
        assert hear("all").status_code == 200 and played == [("announce", False), ("reply", False), ("ask", True)]
        sf.write(tmp_path / "mine.wav", np.full(4410, 0.4), 44100)
        put(ask_sound=str(tmp_path / "mine.wav"), ask_volume=0.5, talk_volume=0)
        assert abs(talk.chime().size - RATE // 10) < 50 and talk.volume("ask") == 0.5
        assert abs(float(np.median(talk.chime())) - 0.4) < 0.01  # the samples do not keep the volume
        assert hear("reply").json()["silent"] == "own" and played == []  # silent: said, nothing queued
        assert hear("all").json()["silent"] == "" and played == [("announce", False), ("ask", True)]
        put(ask_volume=0, announce_volume=0)
        assert hear("all").json()["silent"] == "all"
        put(master_volume=0)
        assert hear("ask").json()["silent"] == "master"
        put(mute_all=True)
        assert hear("all").json()["silent"] == "mute" and played == []
        put(mute_all=False, master_volume=1, ask_volume=0.6, ask_sound=str(tmp_path / "nope.mp3"))
        r = hear("ask")
        assert r.status_code == 400 and "nope.mp3" in r.json()["detail"]


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_overlay_notice_under_node():
    script = Path(__file__).parent / "js" / "overlay_asks.test.cjs"
    p = subprocess.run([shutil.which("node"), str(script)], check=False, capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
