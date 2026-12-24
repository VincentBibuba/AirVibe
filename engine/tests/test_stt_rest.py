"""The speech model is let go when nobody speaks and is back for the next word (airvibe.stt.lazy, D107)."""

import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from airvibe import preflight, settings
from airvibe import vibe as vibemod
from airvibe.api.server import create_app
from airvibe.config import Config, load_config, stt_rest_after_s
from airvibe.stt.base import SttResult
from airvibe.stt.lazy import LazyEngine


class Model:
    name = "model"
    uses_context = True
    made = 0

    def __init__(self) -> None:
        type(self).made += 1

    def transcribe(self, audio, lang_hint=None, hotwords=None, context=None):
        return SttResult(text="hello there", lang="en")

    def spell(self, audio, lang):
        return f"spelled {lang}"


@pytest.fixture(autouse=True)
def count():
    Model.made = 0


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def lazy(loader=Model, after=1800.0, busy=lambda: False, **kw) -> tuple[LazyEngine, Clock]:
    clock = Clock()
    return LazyEngine(loader, rest_after=lambda: after, busy=busy, clock=clock, check_every_s=3600, **kw), clock


def test_it_rests_after_the_time_without_a_use_and_loads_again():
    eng, clock = lazy()
    assert eng.transcribe(None).text == "hello there"
    clock.now += 1799
    assert not eng.rest_if_idle() and eng.ready
    eng.transcribe(None)  # a word: the time starts again
    clock.now += 1799
    assert not eng.rest_if_idle()
    clock.now += 1
    assert eng.rest_if_idle()
    assert not eng.ready and not eng.started and eng.loaded is None
    assert Model.made == 1  # looking at it does not load it
    assert eng.spell(None, "en") == "spelled en" and eng.uses_context  # ... using it does
    assert Model.made == 2 and eng.ready


def test_the_gpu_scratch_memory_goes_with_the_model(monkeypatch):
    """Without it 0.6 to 1.2 GB of the GPU stayed taken, more after every rest."""
    import sys
    from types import SimpleNamespace

    done = []
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(
        _C=SimpleNamespace(_cuda_clearCublasWorkspaces=lambda: done.append("scratch")),
        cuda=SimpleNamespace(empty_cache=lambda: done.append("cache"))))
    eng, clock = lazy()
    eng.get()
    clock.now += 1800
    assert eng.rest_if_idle() and done == ["scratch", "cache"]


def test_never_means_never():
    eng, clock = lazy(after=0)
    eng.get()
    clock.now += 1e9
    assert not eng.rest_if_idle() and eng.ready


def test_it_stays_during_a_call_and_the_time_counts_from_its_end():
    busy = [True]
    eng, clock = lazy(busy=lambda: busy[0])
    eng.get()
    clock.now += 7200
    assert not eng.rest_if_idle()
    busy[0] = False
    clock.now += 1000
    assert not eng.rest_if_idle() and eng.ready
    clock.now += 800
    assert eng.rest_if_idle()


def test_it_stays_while_a_sentence_is_being_recognised():
    inside, go_on = threading.Event(), threading.Event()

    class Slow(Model):
        def spell(self, audio, lang):
            inside.set()
            go_on.wait(30)
            return "the whole sentence"

    eng, clock = lazy(Slow)
    out = []
    t = threading.Thread(target=lambda: out.append(eng.spell(None, "en")))
    t.start()
    assert inside.wait(30)
    clock.now += 7200
    assert not eng.rest_if_idle() and eng.ready
    go_on.set()
    t.join(30)
    assert out == ["the whole sentence"]


def test_a_load_that_fails_after_a_rest_is_tried_again_at_the_next_word():
    """The memory may be full for a moment (a game): that must not end voice input until a restart."""
    bad = [False]

    def load():
        if bad[0]:
            raise RuntimeError("no room")
        return Model()

    eng, clock = lazy(load)
    eng.get()
    clock.now += 1800
    assert eng.rest_if_idle()
    bad[0] = True
    with pytest.raises(RuntimeError, match="no room"):
        eng.transcribe(None)
    bad[0] = False
    assert eng.transcribe(None).text == "hello there"


def test_the_loaded_engine_looks_by_itself():
    rested = threading.Event()
    eng = LazyEngine(Model, rest_after=lambda: 1e-6, check_every_s=0.01)
    look = eng.rest_if_idle
    eng.rest_if_idle = lambda: look() and rested.set()
    assert rested.wait(30) and not eng.started


def test_the_checks_at_start_do_not_load_a_model_nobody_asked_for(tmp_path, monkeypatch):
    """preload_stt off or AIRVIBE_NO_PRELOAD: preflight and the "loading" notice asked the engine for its model."""
    monkeypatch.setenv("AIRVIBE_NO_PREFLIGHT", "0")
    monkeypatch.setenv("AIRVIBE_NO_PRELOAD", "1")
    monkeypatch.setattr(preflight, "check_audio", list)
    monkeypatch.setattr(preflight, "check_models", lambda cfg: [])
    (tmp_path / "engine-advice-shown").write_text("", encoding="utf-8")
    app = create_app(Config(data_dir=tmp_path), engine_factory=Model)
    with TestClient(app) as c:
        tok = (tmp_path / "api-token").read_text().strip()
        with c.websocket_connect(f"/ws?token={tok}") as ws:
            seen = []
            while "preflight" not in seen:
                seen.append(ws.receive_json()["type"])
        assert "stt_loading" not in seen
        assert Model.made == 0 and not app.state.airvibe["engine"].started


@pytest.mark.parametrize("how", ["talk", "dictate", "always-on"])
def test_what_is_said_while_the_model_loads_again_is_recognised(tmp_path, monkeypatch, how):
    """The key is held on a resting model: recording starts at once, the overlay says the model loads, and the
    words are there when it is."""
    from airvibe import dictation

    gate, recording, spoken = threading.Event(), threading.Event(), threading.Event()
    gate.set()
    order, heard = [], []

    def load():
        gate.wait(30)
        order.append("loaded")
        return Model()

    def record(self):
        if spoken.is_set():  # the always-on mic listens again: nothing more is said
            time.sleep(0.05)
            return np.zeros(0, dtype=np.float32)
        self.active = True
        recording.set()
        if self.on_speech:  # a mic that waits: the first words wake the model
            self.on_speech()
        assert spoken.wait(30)
        self.active = False
        order.append("recorded")
        return np.full(16000, 0.1, dtype=np.float32)

    async def dictated(self, text, *a, **kw):
        heard.append(text)

    async def command(self, text, *a, **kw):
        heard.append(text)

    monkeypatch.setattr(vibemod.PushToTalk, "record", record)
    monkeypatch.setattr("airvibe.vibe_hub.VibeHub.command", command)
    monkeypatch.setattr(dictation.Dictation, "_dictate", dictated)  # nothing is typed into a real window
    cfg = Config(data_dir=tmp_path, stt_rest_after_min=1e-9,
                 vibe={"wake_words": [], "dictate_context": False, "dictate_stream_every_s": 0.05})
    app = create_app(cfg, engine_factory=load)
    with TestClient(app) as c:
        eng = app.state.airvibe["engine"]
        eng.get()
        time.sleep(0.05)  # more than one tick of the clock
        assert eng.rest_if_idle()
        order.clear()
        gate.clear()
        tok = (tmp_path / "api-token").read_text().strip()
        with c.websocket_connect(f"/ws?token={tok}") as ws:
            if how == "talk":
                c.post("/vibe/listen", headers={"x-airvibe-token": tok})
            elif how == "dictate":
                c.portal.call(app.state.begin_dictate, True)
            else:
                c.post("/vibe/continuous", headers={"x-airvibe-token": tok}, json={"on": True})
            assert recording.wait(30)
            while (ev := ws.receive_json())["type"] != "stt_loading":
                pass
            assert ev["on"] and not eng.ready
            if how != "always-on":  # the key is held: it is not let go under the user's hands
                assert app.state.airvibe["engine"]._busy()
            spoken.set()
            while not (ev["type"] == "vibe_state" and ev["state"] == "transcribing"):
                ev = ws.receive_json()
            gate.set()
            while not (ev["type"] == "stt_loading" and not ev["on"]):
                ev = ws.receive_json()
            for _ in range(600):
                if heard:
                    break
                time.sleep(0.05)
        app.state.vibe["continuous"] = False
    assert order[:2] == ["recorded", "loaded"] and heard[:1] == ["hello there"]


def test_the_setting_takes_its_own_choices_and_works_at_once(tmp_path):
    assert stt_rest_after_s(Config(data_dir=tmp_path)) == 1800
    for odd in ("soon", None, True, -1, float("nan")):
        assert stt_rest_after_s(Config(data_dir=tmp_path, stt_rest_after_min=odd)) == 1800
    with pytest.raises(ValueError):
        settings.save(tmp_path, {"stt_rest_after_min": 45})
    app = create_app(load_config(tmp_path), engine_factory=Model)
    with TestClient(app) as c:
        h = {"x-airvibe-token": (tmp_path / "api-token").read_text().strip()}
        eng = app.state.airvibe["engine"]
        for minutes, seconds in ((10, 600), (120, 7200), (0, 0)):
            r = c.put("/settings", headers=h, json={"values": {"stt_rest_after_min": minutes}})
            assert r.status_code == 200 and r.json()["restart"] == []
            assert eng._rest_after() == seconds


