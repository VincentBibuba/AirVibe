"""`airvibe selftest`, the cross-platform microphone layer, and the agent detection the installers read."""

import json
import sys
import types

import numpy as np
import pytest

from airvibe import agent_setup, selftest
from airvibe.config import Config
from airvibe.stt.base import SttResult


def test_heard_share_counts_each_word_as_often_as_it_was_said():
    assert selftest.heard_share(selftest.SAID, selftest.SAID) == 1.0
    assert selftest.heard_share("and so my fellow americans ask not what your country can do for you") < 0.7
    assert selftest.heard_share("") == 0.0
    assert selftest.heard_share("country country country", "your country, my country") == 0.5


def test_the_bundled_clip_is_16k_mono_and_eleven_seconds():
    audio = selftest.load_clip(selftest.CLIP)
    assert audio.dtype == np.float32 and audio.ndim == 1
    assert 10.5 < audio.size / 16000 < 11.5


class FakeEngine:
    name = "fake-cpu"

    def __init__(self, text):
        self.text = text

    def transcribe(self, audio, lang_hint=None, hotwords=None, context=None):
        assert audio.size > 16000
        return SttResult(self.text, "en")


@pytest.mark.parametrize(("text", "ok"), [(selftest.SAID, True), ("thank you for watching", False)])
def test_stt_check_passes_only_when_the_words_come_back(tmp_path, monkeypatch, text, ok):
    import airvibe.engines

    monkeypatch.setattr(airvibe.engines, "build_engine", lambda cfg: FakeEngine(text))
    out = selftest.check_stt(Config(data_dir=tmp_path))
    assert out["ok"] is ok and out["engine"] == "fake-cpu" and out["text"] == text
    assert ok or "fix" in out


def test_stt_check_names_the_fix_when_the_model_is_missing(tmp_path, monkeypatch):
    import airvibe.engines

    def missing(cfg):
        raise FileNotFoundError("model.int8.onnx")

    monkeypatch.setattr(airvibe.engines, "build_engine", missing)
    out = selftest.check_stt(Config(data_dir=tmp_path))
    assert not out["ok"] and "model.int8.onnx" in out["error"] and "--download" in out["fix"]


def test_report_ends_with_one_json_line(capsys):
    code = selftest.report({"ok": False, "serve": {"ok": True, "port": 1, "start_s": 2.0},
                            "stt": {"ok": False, "error": "boom", "fix": "airvibe setup --download"}})
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert code == 1 and json.loads(last)["stt"]["error"] == "boom"


def test_the_engine_starts_and_answers_health_on_a_port_of_its_own(tmp_path):
    pytest.importorskip("fastapi")
    pytest.importorskip("uvicorn")
    out = selftest.check_serve(Config(data_dir=tmp_path), timeout_s=60)
    assert out["ok"], out
    assert out["health"]["ok"] and out["port"] != Config().api_port


# ---- airvibe.audio.mic on macOS / Linux (sounddevice) ---------------------------------------------------
class FakeSd(types.ModuleType):
    def __init__(self):
        super().__init__("sounddevice")
        self.opened = []

    def query_devices(self, kind=None):
        assert kind == "input"
        return {"name": "MacBook Pro Microphone", "default_samplerate": 48000.0, "max_input_channels": 1, "index": 3}

    def InputStream(self, **kw):
        sd = self

        class Stream:
            def start(self):
                sd.opened.append(("in", kw))

            def read(self, n):
                return np.full((n, 1), 0.25, np.float32), False

            def stop(self):
                sd.opened.append(("stop",))

            def close(self):
                sd.opened.append(("close",))

        return Stream()

    def OutputStream(self, **kw):
        sd = self

        class Stream:
            def start(self):
                sd.opened.append(("out", kw))

            def write(self, block):
                assert block.shape[1] == 1
                sd.opened.append(("write", block.shape[0]))

            def stop(self):
                sd.opened.append(("stop",))

            def abort(self):
                sd.opened.append(("abort",))

            def close(self):
                sd.opened.append(("close",))

        return Stream()


@pytest.fixture
def mac(monkeypatch):
    sd = FakeSd()
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    monkeypatch.setattr(sys, "platform", "darwin")
    return sd


def test_mac_microphone_reads_mono_float32_through_sounddevice(mac):
    from airvibe.audio.mic import MicStream, default_mic

    mic = default_mic()
    assert (mic.name, mic.samplerate, mic.index) == ("MacBook Pro Microphone", 48000, 3)
    stream = MicStream(mic)
    x = stream.read()
    stream.close()
    assert x.dtype == np.float32 and x.shape == (1440,) and float(x[0]) == 0.25
    kind, kw = mac.opened[0]
    assert kind == "in" and kw["samplerate"] == 48000 and kw["channels"] == 1 and kw["device"] == 3
    assert mac.opened[-2:] == [("stop",), ("close",)]


def test_mac_voice_plays_through_sounddevice_and_stop_drops_the_buffer(mac):
    # what talk.SpeakerSink plays through (conftest silences that one)
    from airvibe.audio.mic import SpeakerStream

    sink = SpeakerStream(24000)
    sink.write(np.zeros(960, np.float32))
    sink.close(drop=True)
    assert ("write", 960) in mac.opened and ("abort",) in mac.opened


def test_doctor_on_mac_checks_the_microphone_the_keys_through_the_app_and_says_no_screen_context(mac, tmp_path,
                                                                                                monkeypatch):
    from airvibe import doctor

    assert doctor.check_microphone().status == doctor.OK
    assert doctor.check_platform().status == doctor.WARN and "Accessibility" in doctor.check_platform().detail
    monkeypatch.setattr(doctor, "check_port", lambda cfg, port=None: doctor.Check("Port", doctor.OK, "free"))
    checks = {c.name: c for c in doctor.run(Config(data_dir=tmp_path, vibe={"ptt_key": "alt_r", "dictate_key": "cmd_r"}))}
    assert checks["Key hook"].status == doctor.OK and "Accessibility" in checks["Key hook"].detail  # no pynput needed
    assert checks["Hotkeys"].status == doctor.OK and "alt_r" in checks["Hotkeys"].detail
    assert checks["Screen context"].status == doctor.WARN and "Screen Recording" in checks["Screen context"].detail


# ---- which agent an installer wires ---------------------------------------------------------------------
def test_detect_agents_and_the_recommended_one():
    have = {"claude", "codex", "codex-acp", "gemini", "copilot"}
    found = agent_setup.detect_agents(which_fn=lambda e: e if e in have else "",
                                      signed_fn=lambda a: {"claude": False, "codex": True, "gemini": False}.get(a))
    by = {a["agent"]: a for a in found}
    assert by["claude"]["installed"] and by["claude"]["signed_in"] is False
    assert not by["orca"]["installed"] and by["orca"]["signed_in"] is None
    assert by["copilot"]["installed"] and not by["copilot"]["supported"]
    assert agent_setup.recommend_agent(found) == "codex"  # Claude Code is installed but signed out
    nothing = agent_setup.detect_agents(which_fn=lambda e: "copilot" if e == "copilot" else "", signed_fn=lambda a: None)
    assert agent_setup.recommend_agent(nothing) == "none"


def test_stt_check_lets_the_engine_hear_english_when_the_user_chose_other_languages(tmp_path, monkeypatch):
    import airvibe.engines
    from airvibe.languages import asr

    seen = []
    monkeypatch.setattr(airvibe.engines, "build_engine", lambda cfg: seen.append(asr(cfg)) or FakeEngine(selftest.SAID))
    assert selftest.check_stt(Config(data_dir=tmp_path, languages=["ja"]))["ok"]
    assert seen == [("ja", "en")]


def test_the_speech_check_says_what_it_is_doing_and_passes_notices_on(tmp_path, monkeypatch):
    import threading

    import airvibe.engines
    from airvibe import memguard

    monkeypatch.setattr(memguard, "_listeners", [])
    monkeypatch.setattr(memguard, "_pending", [])
    monkeypatch.setattr(selftest, "HEARTBEAT_S", 0.05)

    still_loading, transcribing = threading.Event(), threading.Event()

    def slow(cfg):
        memguard.announce("hub_unreachable", {"engine": "Qwen/Qwen3-ASR-1.7B"})
        still_loading.wait(30)  # the model is there just as a "still loading" line is on its way
        return FakeEngine(selftest.SAID)

    monkeypatch.setattr(airvibe.engines, "build_engine", slow)
    said = []

    def say(line):
        if "still loading" in line:
            still_loading.set()
            transcribing.wait(0.5)  # a slow line: the next step must not be told before it
        said.append(line)
        if line.startswith("Transcribing"):
            transcribing.set()

    assert selftest.check_stt(Config(data_dir=tmp_path, ui_lang="en"), say=say)["ok"]
    assert said[0].startswith("Loading the speech model") and said[-1].startswith("Transcribing")
    assert any("network is not reachable" in s for s in said) and any("still loading" in s for s in said)
