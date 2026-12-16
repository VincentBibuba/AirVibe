"""Vibe coding mode against a fake Claude Code process."""

import asyncio
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from airvibe.vibe import VibeAgent, VibeSettings, load_settings, save_settings

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]


async def test_agent_streams_tool_text_and_result(tmp_path):
    events = []
    agent = VibeAgent(VibeSettings(workdir=str(tmp_path), permission_mode="auto"), events.append, exe=FAKE)
    await agent.send("add a test")
    for _ in range(200):
        if any(e["type"] == "vibe_done" for e in events):
            break
        await asyncio.sleep(0.02)
    await agent.close()
    assert agent.session_id == "fake-session-0001"
    assert any(e["type"] == "vibe_session" and e["id"] == "fake-session-0001" for e in events)
    types = [e["type"] for e in events if e["type"] != "vibe_session"]
    assert types[0] == "vibe_user" and "vibe_tool" in types and types[-1] == "vibe_state"
    tool = next(e for e in events if e["type"] == "vibe_tool")
    assert tool["name"] == "Bash" and tool["detail"] == "Say hi"
    done = next(e for e in events if e["type"] == "vibe_done")
    assert done["ok"] and done["result"] == "Done: add a test"
    assert next(e for e in reversed(events) if e["type"] == "vibe_text")["text"] == "Done: add a test"


def test_settings_roundtrip(tmp_path):
    s = load_settings(tmp_path, {"workdir": "C:/x", "permission_mode": "auto"})
    assert (s.workdir, s.permission_mode) == ("C:/x", "auto")
    s.permission_mode = "acceptEdits"
    save_settings(tmp_path, s)
    s2 = load_settings(tmp_path, {"workdir": "C:/x", "permission_mode": "auto"})
    assert s2.permission_mode == "acceptEdits"  # runtime change wins over config.toml


class _DeviceStream:
    """A microphone in real time: 30 ms blocks, speech (0.2) for ``speech_s`` from the moment it opens, then
    silence; like a real device it keeps only the last few blocks that were not read in time."""

    def __init__(self, speech_s: float, keep_blocks: int = 3) -> None:
        self.block, self.speech_s, self.keep = 480, speech_s, keep_blocks
        self.t0 = None
        self.next = 0

    def __call__(self, mic, block_s=0.03):  # stands in for MicStream(mic)
        self.t0 = time.monotonic()
        return self

    def read(self, frames=None):
        due = self.next * 0.03 - (time.monotonic() - self.t0)
        if due > 0:
            time.sleep(due)
        now = int((time.monotonic() - self.t0) / 0.03)
        self.next = max(self.next, now - self.keep)  # blocks older than the device's buffer are gone
        level = 0.2 if self.next * 0.03 < self.speech_s else 0.0
        self.next += 1
        return np.full(self.block, level, dtype=np.float32)

    def close(self):
        pass


def _slow_vad(build_s: float):
    class SlowVad:
        def __init__(self):
            time.sleep(build_s)  # the first build after an install (onnxruntime, the virus scan): seconds

        def __call__(self, frame):
            return 0.9 if float(np.abs(frame).mean()) > 0.05 else 0.0

    return SlowVad


def _fake_mic(monkeypatch, speech_s: float, build_s: float):
    from airvibe.audio import mic as micmod
    from airvibe.stt import vad as vadmod

    monkeypatch.setattr(micmod, "default_mic", lambda: micmod.Mic("test mic", 16000, 1))
    monkeypatch.setattr(micmod, "MicStream", _DeviceStream(speech_s))
    monkeypatch.setattr(vadmod, "SileroVad", _slow_vad(build_s))


def test_push_to_talk_keeps_the_words_said_while_its_vad_is_built(monkeypatch):
    """the first recording after an install built its VAD for seconds before reading the mic, and the
    words said meanwhile were gone (listening -> idle, nothing sent). The mic is read from the start now."""
    from airvibe.vibe import PushToTalk, VibeSettings

    _fake_mic(monkeypatch, speech_s=0.6, build_s=0.9)
    ptt = PushToTalk(VibeSettings(max_listen_s=5, silence_stop_s=0.3))
    audio = ptt.record()
    assert audio.size, "the speech before the VAD was ready was lost"
    assert float(audio[: 16000 * 3 // 10].mean()) > 0.1  # the first words are there
    assert ptt.listened_s > 0 and not ptt.active


def test_push_to_talk_released_before_its_vad_is_built_still_keeps_the_words(monkeypatch):
    import threading

    from airvibe.vibe import PushToTalk, VibeSettings

    _fake_mic(monkeypatch, speech_s=0.4, build_s=0.8)
    ptt = PushToTalk(VibeSettings(max_listen_s=5), until_stopped=True)
    threading.Timer(0.5, ptt.stop).start()  # the key released while the VAD is still being built
    audio = ptt.record()
    assert audio.size and float(audio[: 16000 * 3 // 10].mean()) > 0.1


def test_push_to_talk_a_broken_vad_still_raises(monkeypatch):
    from airvibe.audio import mic as micmod
    from airvibe.stt import vad as vadmod
    from airvibe.vibe import PushToTalk, VibeSettings

    def broken():
        raise RuntimeError("no VAD model")

    monkeypatch.setattr(micmod, "default_mic", lambda: micmod.Mic("test mic", 16000, 1))
    monkeypatch.setattr(micmod, "MicStream", _DeviceStream(0.3))
    monkeypatch.setattr(vadmod, "SileroVad", broken)
    with pytest.raises(RuntimeError, match="no VAD model"):
        PushToTalk(VibeSettings(max_listen_s=2)).record()


def test_the_silero_session_is_built_once_and_shared(monkeypatch):
    from airvibe.stt import vad as vadmod

    built = []

    class FakeOrt:
        class SessionOptions:
            pass

        @staticmethod
        def InferenceSession(path, providers=None, sess_options=None):  # onnxruntime's name
            built.append(path)
            return object()

    monkeypatch.setitem(__import__("sys").modules, "onnxruntime", FakeOrt)
    monkeypatch.setattr(vadmod, "_sessions", {})
    monkeypatch.setattr(vadmod, "_silero_path", lambda: Path("silero.onnx"))
    vadmod.warm_up()
    a, b = vadmod.SileroVad(), vadmod.SileroVad()
    assert built == ["silero.onnx"] and a._sess is b._sess


def test_nothing_heard_names_the_seconds_in_every_language():
    from airvibe.vibe import NOTHING_HEARD, nothing_heard_text

    for lang in NOTHING_HEARD:
        assert "3" in nothing_heard_text(lang, 3.2)
    assert nothing_heard_text("ko", 2) == nothing_heard_text("en", 2)
