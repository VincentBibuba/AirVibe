"""Local API: token checks, the WebSocket and the vibe endpoints."""

import pytest
from fastapi.testclient import TestClient

from airvibe.api.server import create_app
from airvibe.config import Config
from airvibe.stt.base import SttResult


class FakeEngine:
    name = "fake"

    def transcribe(self, audio, lang_hint=None, hotwords=None, context=None):
        return SttResult(text="How would you design it?", lang="en")


@pytest.fixture
def client(tmp_path):
    app = create_app(Config(data_dir=tmp_path), engine_factory=FakeEngine)
    with TestClient(app) as c:
        c.token = (tmp_path / "api-token").read_text().strip()
        yield c


def test_token_required(client):
    assert client.post("/vibe/send", json={}).status_code == 401
    assert client.get("/vibe/settings", headers={"x-airvibe-token": "wrong"}).status_code == 401




@pytest.mark.parametrize("wake, expect_sent", [([], True), (None, False)])
def test_always_on_mic_sends_each_utterance(tmp_path, monkeypatch, wake, expect_sent):
    vibe_cfg = {} if wake is None else {"wake_words": wake}  # None = default wake words ("Claude", ...)
    app = create_app(Config(data_dir=tmp_path, vibe=vibe_cfg), engine_factory=FakeEngine)
    with TestClient(app) as client:
        client.token = (tmp_path / "api-token").read_text().strip()
        import time

        import numpy as np

        from airvibe import vibe as vibemod

        utterances = [np.full(16000, 0.1, dtype=np.float32), np.zeros(0, dtype=np.float32)]  # one command, then silence

        def fake_record(self):
            time.sleep(0.05)
            return utterances.pop(0) if utterances else np.zeros(0, dtype=np.float32)

        sent = []

        async def fake_send(self, text, images=None):
            sent.append(text)

        monkeypatch.setattr(vibemod.PushToTalk, "record", fake_record)
        monkeypatch.setattr(vibemod.VibeAgent, "send", fake_send)
        h = {"x-airvibe-token": client.token}
        assert client.post("/vibe/continuous", headers=h, json={"on": True}).json() == {"on": True}
        for _ in range(100):
            if sent:
                break
            time.sleep(0.05)
        assert client.post("/vibe/continuous", headers=h, json={"on": False}).json() == {"on": False}
        # FakeEngine hears "How would you design it?": a command only when no wake word is required
        assert sent == (["How would you design it?"] if expect_sent else [])




def test_settings_api_round_trip(client):
    h = {"x-airvibe-token": client.token}
    got = client.get("/settings", headers=h).json()
    assert any(i["key"] == "ui_lang" for i in got["schema"]) and got["values"]["ui_lang"] == "zh"
    r = client.put("/settings", headers=h, json={"values": {"ui_lang": "ja", "preload_stt": False}})
    assert r.status_code == 200 and r.json()["restart"] == ["preload_stt"]
    assert client.get("/settings", headers=h).json()["values"]["ui_lang"] == "ja"
    assert client.put("/settings", headers=h, json={"values": {"ui_lang": "x"}}).status_code == 400


def test_bare_wake_word_wakes_the_listener_for_the_next_utterance(tmp_path, monkeypatch):
    import time

    import numpy as np

    from airvibe import vibe as vibemod

    said = ["Claude", "跑一下测试"]
    audio = [np.full(16000, 0.1, dtype=np.float32) for _ in said]

    def fake_record(self):
        time.sleep(0.05)
        return audio.pop(0) if audio else np.zeros(0, dtype=np.float32)

    def fake_transcribe(engine, a, stt=None, data_dir=None):
        return SttResult(text=said.pop(0) if said else "", lang="zh")

    sent, states = [], []

    async def fake_send(self, text, images=None):
        sent.append(text)

    monkeypatch.setattr(vibemod.PushToTalk, "record", fake_record)
    monkeypatch.setattr(vibemod, "transcribe_command", fake_transcribe)
    monkeypatch.setattr(vibemod.VibeAgent, "send", fake_send)
    app = create_app(Config(data_dir=tmp_path), engine_factory=FakeEngine)  # default wake words
    with TestClient(app) as client:
        tok = (tmp_path / "api-token").read_text().strip()
        with client.websocket_connect(f"/ws?token={tok}") as ws:
            client.post("/vibe/continuous", headers={"x-airvibe-token": tok}, json={"on": True})
            for _ in range(200):
                ev = ws.receive_json()
                if ev["type"] == "vibe_state":
                    states.append(ev["state"])
                if sent:
                    break
            client.post("/vibe/continuous", headers={"x-airvibe-token": tok}, json={"on": False})
    assert sent == ["跑一下测试"]  # no wake word needed right after "Claude"
    assert "awake" in states


def test_woken_listener_falls_back_when_nothing_follows(tmp_path, monkeypatch):
    import time

    import numpy as np

    from airvibe import vibe as vibemod

    said = ["Claude"]
    audio = [np.full(16000, 0.1, dtype=np.float32)]

    def fake_record(self):
        time.sleep(0.05)
        return audio.pop(0) if audio else np.zeros(0, dtype=np.float32)

    def fake_transcribe(engine, a, stt=None, data_dir=None):
        return SttResult(text=said.pop(0) if said else "", lang="zh")

    sent, states = [], []

    async def fake_send(self, text, images=None):
        sent.append(text)

    monkeypatch.setattr(vibemod.PushToTalk, "record", fake_record)
    monkeypatch.setattr(vibemod, "transcribe_command", fake_transcribe)
    monkeypatch.setattr(vibemod.VibeAgent, "send", fake_send)
    app = create_app(Config(data_dir=tmp_path, vibe={"wake_window_s": 0.3}), engine_factory=FakeEngine)
    with TestClient(app) as client:
        tok = (tmp_path / "api-token").read_text().strip()
        with client.websocket_connect(f"/ws?token={tok}") as ws:
            client.post("/vibe/continuous", headers={"x-airvibe-token": tok}, json={"on": True})
            t0 = time.monotonic()
            while time.monotonic() - t0 < 30:  # far longer than it takes; a busy machine needed more than 1.5 s
                ev = ws.receive_json()
                if ev["type"] == "vibe_state":
                    states.append(ev["state"])
                if "awake" in states and states[-1] == "listening":
                    break
            client.post("/vibe/continuous", headers={"x-airvibe-token": tok}, json={"on": False})
    i = states.index("awake")
    assert "listening" in states[i:]  # back to waiting for the wake word
    assert sent == []




def test_event_history_stays_bounded_and_skips_streaming_states(client):
    st, broadcast = client.app.state.airvibe, client.app.state.broadcast
    for i in range(2600):
        broadcast({"type": "vibe_text", "text": "x" * i})  # streaming deltas: not kept
        broadcast({"type": "segment", "id": i})
    assert all(e["type"] == "segment" for e in st["history"])
    assert 1500 <= len(st["history"]) <= 2000 and st["history"][-1]["id"] == 2599




def test_the_camera_button_and_the_screenshot_key_say_how_it_went(client, monkeypatch):
    """Vibe: the screenshot waits for the next command, and every one is answered (shot_taken: which one, or why
    not); the notice is of the moment, not replayed to an overlay that reconnects."""
    from airvibe import screen

    monkeypatch.setattr(screen, "grab_active_screen", lambda: b"\xff\xd8shot")
    h = {"x-airvibe-token": client.token}

    def heard(ws):
        while True:
            ev = ws.receive_json()
            if ev.get("type") == "shot_taken":
                return ev

    with client.websocket_connect(f"/ws?token={client.token}&replay=0") as ws:
        assert client.post("/screen/shot", headers=h, json={"target": "vibe"}).json() == {
            "type": "shot_taken", "ok": True, "target": "vibe", "n": 1}
        assert heard(ws)["n"] == 1
        assert client.post("/vibe/shot", headers=h).json() == {"count": 2}  # what the key does
        assert heard(ws)["n"] == 2
        monkeypatch.setattr(screen, "grab_active_screen", lambda: None)
        assert client.post("/screen/shot", headers=h).json()["ok"] is False
        assert (heard(ws)["ok"], len(client.app.state.vibe["hub"].shots)) == (False, 2)
    assert not [e for e in client.app.state.airvibe["history"] if e.get("type") == "shot_taken"]


def test_orca_send_with_the_overlay_connected(tmp_path, monkeypatch):
    """Regression: with Orca as the driver and the overlay on the WebSocket, the first command to a bot answered
    500 and was never sent: the chat's vibe_session was emitted from the worker thread that runs the orca CLI,
    and broadcasting to a connected client needs the event loop."""
    from test_orca_driver import FakeOrca

    from airvibe import orca_driver

    fake = FakeOrca(bots=("调度 Hub", "家务 Home"))
    init = orca_driver.OrcaCli.__init__
    monkeypatch.setattr(orca_driver.OrcaCli, "__init__", lambda self, exe="", runner=None: init(self, "orca", fake))
    cfg = Config(data_dir=tmp_path, vibe={"driver": "orca", "orca_hub": "调度 Hub"})
    app = create_app(cfg, engine_factory=FakeEngine)
    with TestClient(app) as c:
        tok = (tmp_path / "api-token").read_text().strip()
        h = {"x-airvibe-token": tok}
        with c.websocket_connect(f"/ws?token={tok}&replay=0") as ws:
            r = c.post("/vibe/send", headers=h, json={"text": "hello"})
            assert r.status_code == 200 and r.json() == {"ok": True, "agent": 0}
            r = c.post("/vibe/send", headers=h, json={"text": "家务，在吗"})
            assert r.status_code == 200 and r.json()["agent"] == 1
            seen = []
            while not ({"调度 Hub", "家务 Home"} <= {e.get("target") for e in seen if e["type"] == "vibe_session"}):
                seen.append(ws.receive_json())
    assert fake.sent == {"bot-调度": ["hello"], "bot-家务": ["在吗"]}


def test_orca_decisions_and_status_by_voice_with_the_overlay_connected(tmp_path, monkeypatch):
    """With Orca: connecting the overlay starts the watch; "有什么要我决定的", a pick and "现在都在干嘛" sent like
    voice commands answer over the WebSocket (events from the loop, not from the CLI's thread)."""
    from test_orca_driver import FakeOrca
    from test_orca_voice import _item

    from airvibe import orca_driver

    fake = FakeOrca(bots=("调度 Hub", "家务 Home"))
    fake.chats = [{"orcaSessionId": "l", "kind": "chat", "state": "done", "title": "家务 Home", "workspace": "家务 Home"}]
    fake.items = {"家务 Home": [_item()]}
    init = orca_driver.OrcaCli.__init__
    monkeypatch.setattr(orca_driver.OrcaCli, "__init__", lambda self, exe="", runner=None: init(self, "orca", fake))
    cfg = Config(data_dir=tmp_path, vibe={"driver": "orca", "orca_hub": "调度 Hub", "orca_poll_s": 30})
    app = create_app(cfg, engine_factory=FakeEngine)

    def until(ws, kind):
        while True:
            ev = ws.receive_json()
            if ev["type"] == kind:
                return ev

    with TestClient(app) as c:
        tok = (tmp_path / "api-token").read_text().strip()
        h = {"x-airvibe-token": tok}
        with c.websocket_connect(f"/ws?token={tok}&replay=0") as ws:
            assert until(ws, "vibe_ask")["kind"] == "summary"  # the watch's first round: one item waits
            r = c.post("/vibe/send", headers=h, json={"text": "有什么要我决定的"})
            assert r.status_code == 200 and r.json() == {"ok": True, "agent": None}
            listed = until(ws, "vibe_decisions")
            assert listed["items"][0]["options"] == ["A店", "B店"] and listed["items"][0]["recommended"] == 1
            r = c.post("/vibe/send", headers=h, json={"text": "选推荐的"})
            assert r.status_code == 200
            answered = until(ws, "vibe_answered")
            assert answered["sent"] and answered["answer"] == "B店"
            r = c.post("/vibe/send", headers=h, json={"text": "现在都在干嘛"})
            assert r.status_code == 200 and until(ws, "vibe_status")["text"] == "其余 1 个空闲。"
    assert fake.sent == {"bot-家务": ["[语音回答 #7「周末采购」] 周六去哪家店？ → B店"]}


def test_verbatim_switch_is_shared_kept_in_settings_json_and_survives_a_restart(tmp_path):
    """"原样输入": one state for the overlay, the console, the tray and the settings window."""
    import json

    app = create_app(Config(data_dir=tmp_path), engine_factory=FakeEngine)
    with TestClient(app) as c:
        h = {"x-airvibe-token": (tmp_path / "api-token").read_text().strip()}
        assert c.get("/vibe/verbatim").status_code == 401
        assert c.get("/vibe/verbatim", headers=h).json() == {"on": False}  # default off
        with c.websocket_connect(f"/ws?token={h['x-airvibe-token']}&replay=0") as ws:
            assert c.post("/vibe/verbatim", headers=h, json={"on": True}).json() == {"on": True}
            assert _next(ws, "dictate_verbatim") == {"type": "dictate_verbatim", "on": True}
            assert c.get("/settings", headers=h).json()["values"]["vibe.dictate_verbatim"] is True
            # the settings window switching it off tells the overlay and the tray too; no restart needed
            r = c.put("/settings", headers=h, json={"values": {"vibe.dictate_verbatim": False}})
            assert r.json()["restart"] == []
            assert _next(ws, "dictate_verbatim") == {"type": "dictate_verbatim", "on": False}
        assert c.post("/vibe/verbatim", headers=h, json={"on": "yes"}).status_code == 400
        c.post("/vibe/verbatim", headers=h, json={"on": True})
    assert json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))["vibe.dictate_verbatim"] is True
    from airvibe.config import load_config

    app = create_app(load_config(tmp_path), engine_factory=FakeEngine)  # AirVibe restarted
    with TestClient(app) as c:
        assert c.get("/vibe/verbatim", headers=h).json() == {"on": True}


def _next(ws, kind):
    """The next event of this type (others may come first)."""
    while True:
        ev = ws.receive_json()
        if ev.get("type") == kind:
            return ev


def test_verbatim_switch_makes_the_dictation_key_type_what_was_heard(tmp_path, monkeypatch):
    import airvibe.dictation
    from airvibe import vibe as vibemod

    started = []

    class FakeDictation:
        def __init__(self, **kw):
            started.append(kw["raw"])

        async def run(self):
            return None

    class FakePtt:
        active = False

        def __init__(self, *a, **kw):
            pass

    monkeypatch.setattr(airvibe.dictation, "Dictation", FakeDictation)
    monkeypatch.setattr(vibemod, "PushToTalk", FakePtt)
    app = create_app(Config(data_dir=tmp_path), engine_factory=FakeEngine)
    with TestClient(app) as c:
        h = {"x-airvibe-token": (tmp_path / "api-token").read_text().strip()}
        c.portal.call(app.state.begin_dictate)
        c.post("/vibe/verbatim", headers=h, json={"on": True})
        c.portal.call(app.state.begin_dictate)
        c.post("/vibe/verbatim", headers=h, json={"on": False})
        c.portal.call(app.state.begin_dictate)
        c.portal.call(app.state.begin_dictate, True)  # the raw key (dictate_raw_key) still types raw
    assert started == [False, True, False, True]


def test_a_failed_recording_says_why_in_the_ui_language_and_goes_back_to_idle(tmp_path, monkeypatch):
    """No microphone (or a speech model that will not load): one error with the fix, never "listening" forever."""
    from airvibe import vibe as vibemod

    def broken_record(self):
        raise OSError("no default input device")

    monkeypatch.setattr(vibemod.PushToTalk, "record", broken_record)
    app = create_app(Config(data_dir=tmp_path, ui_lang="en"), engine_factory=FakeEngine)
    with TestClient(app) as client:
        tok = (tmp_path / "api-token").read_text().strip()
        with client.websocket_connect(f"/ws?token={tok}") as ws:
            client.post("/vibe/listen", headers={"x-airvibe-token": tok})
            seen = []
            for _ in range(50):
                ev = ws.receive_json()
                seen.append(ev)
                if ev["type"] == "vibe_state" and ev["state"] == "idle" and any(e["type"] == "vibe_error" for e in seen):
                    break
    err = next(e for e in seen if e["type"] == "vibe_error")
    assert err["code"] == "voice_failed" and "no default input device" in err["error"] and "airvibe doctor" in err["error"]
    assert seen[-1] == {"type": "vibe_state", "state": "idle", "ts": seen[-1]["ts"]}


def test_the_overlay_hears_while_the_speech_model_loads(tmp_path, monkeypatch):
    import threading

    from airvibe import preflight

    monkeypatch.setenv("AIRVIBE_NO_PREFLIGHT", "0")
    monkeypatch.setattr(preflight, "run", lambda cfg, engine: [])
    (tmp_path / "engine-advice-shown").write_text("", encoding="utf-8")
    go = threading.Event()

    def slow_engine():
        go.wait(10)
        return FakeEngine()

    app = create_app(Config(data_dir=tmp_path), engine_factory=slow_engine)
    with TestClient(app) as client:
        tok = (tmp_path / "api-token").read_text().strip()
        with client.websocket_connect(f"/ws?token={tok}") as ws:
            got = []
            for _ in range(50):
                ev = ws.receive_json()
                if ev["type"] == "stt_loading":
                    got.append(ev["on"])
                    go.set()
                    if not ev["on"]:
                        break
    assert got == [True, False]


def test_a_body_that_is_not_utf8_json_is_a_400_not_a_500(tmp_path, monkeypatch):
    """POST /vibe/send with bytes that are not UTF-8 answered 500."""
    import json

    from airvibe import vibe_hub

    app = create_app(Config(data_dir=tmp_path), engine_factory=FakeEngine)
    with TestClient(app, raise_server_exceptions=False) as c:
        h = {"x-airvibe-token": (tmp_path / "api-token").read_text().strip(), "content-type": "application/json"}
        for body in (b'{"text": "\xff\xfe"}'.replace(b"\xff\xfe", bytes([0xFF, 0xFE])), b"{not json", b""):
            r = c.post("/vibe/send", headers=h, content=body)
            assert r.status_code == 400 and "not JSON in UTF-8" in r.json()["detail"], (body, r.text)
            assert c.get("/health").json()["ok"]

        async def broken(self, text):  # a fault inside the engine stays a 500
            raise json.JSONDecodeError("Expecting value", "a file of the engine", 0)

        monkeypatch.setattr(vibe_hub.VibeHub, "command", broken)
        assert c.post("/vibe/send", headers=h, json={"text": "hi"}).status_code == 500
