"""macOS: the app holds the keys (uiohook under the Accessibility permission) and forwards them to the engine
(POST /keys); the engine's hold rule (airvibe.keys) decides what a hold means, as with its own hook on Windows.
Typed text goes back to the app (an event it pastes with Cmd+V). No key of this PC is pressed or watched."""

import time

import pytest
from fastapi.testclient import TestClient

from airvibe import keys
from airvibe.api.server import create_app
from airvibe.config import Config


@pytest.fixture
def app_keys(monkeypatch):
    monkeypatch.setenv("AIRVIBE_APP_KEYS", "1")
    keys.APP_HOOKS.clear()
    yield
    keys.APP_HOOKS.clear()


def test_a_hook_started_on_a_mac_waits_for_the_apps_keys(app_keys):
    calls = []
    hold = keys.HoldKey(lambda: calls.append("start"), lambda discard: calls.append(("stop", discard)), key="alt_r",
                        hold_s=0.05)
    assert hold.start() and keys.APP_HOOKS == [hold] and hold._listener is None  # no hook of the engine's own
    keys.app_event("alt_r", True)
    time.sleep(0.15)
    keys.app_event("alt_r", False)
    assert calls == ["start", ("stop", False)]
    # Option held for a shortcut (Option+E): the app sends "other", nothing is recorded
    keys.app_event("alt_r", True)
    keys.app_event("other", True)
    time.sleep(0.15)
    keys.app_event("alt_r", False)
    assert calls == ["start", ("stop", False)]
    hold.stop()
    assert keys.APP_HOOKS == []


def test_the_screenshot_key_and_escape_work_from_the_app_too(app_keys):
    taps = []
    tap = keys.TapKey(lambda: taps.append(1), key="f13")
    assert tap.start()
    for down in (True, True, False):  # auto-repeat while held: one tap
        keys.app_event("f13", down)
    keys.app_event("f12", True)
    assert taps == [1]
    tap.stop()


def test_the_keys_route_needs_the_token_and_reaches_the_hooks(app_keys, tmp_path):
    seen = []
    hold = keys.HoldKey(lambda: seen.append("start"), lambda d: seen.append("stop"), key="f14", hold_s=0)
    hold.start()
    with TestClient(create_app(Config(data_dir=tmp_path))) as c:
        token = (tmp_path / "api-token").read_text().strip()
        assert c.post("/keys", json={"name": "f14", "down": True}).status_code == 401
        assert c.post("/keys", json={"name": "f14", "down": True}, headers={"x-airvibe-token": token}).json()["ok"]
        time.sleep(0.05)
        c.post("/keys", json={"name": "f14", "down": False}, headers={"x-airvibe-token": token})
    assert seen == ["start", "stop"]
    hold.stop()


def test_mac_key_choices_and_clashes():
    from airvibe import keyadvice

    env = keyadvice.KeyEnv(mac=True)
    assert keyadvice.recommend(env) == "keyboard"
    assert keyadvice.choices(env)["keyboard"][:2] == ("alt_r", "cmd_r")
    assert keyadvice.name("alt_r", True) == "Right Option" and keyadvice.name("alt_r", False) == "Right Alt"
    assert "media key" in keyadvice.clashes("f5", env)[0][0]
    assert "input source" in keyadvice.clashes("caps_lock", env)[0][0]
    assert keyadvice.clashes("alt_r", env) == []  # Option alone: nothing on a Mac (unlike Alt on Windows)
    chinese = keyadvice.KeyEnv(["00000804"], mac=True)
    assert keyadvice.clashes("shift_r", chinese) and keyadvice.recommend(chinese) == "keyboard"
    out = "\n".join(keyadvice.choice_lines(env))
    assert "Right Option talks" in out and "Pause" not in out
    sources = keyadvice.mac_input_sources(run=lambda *a, **k: type("R", (), {"stdout": '"KeyboardLayout Name" = ABC;\n'
                                                                             '"Input Mode" = "com.apple.inputmethod.SCIM.ITABC";'})())
    assert sources == ["00000804"]


def test_devices_lists_the_inputs_off_windows(monkeypatch, capsys):
    """`airvibe devices` asked Windows' audio package on every system and ended in a traceback on a Mac."""
    import sys
    import types

    from airvibe import cli

    found = [{"name": "iMac Speakers", "default_samplerate": 48000.0, "max_input_channels": 0},
             {"name": "iMac Microphone", "default_samplerate": 48000.0, "max_input_channels": 1}]
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(query_devices=lambda: found))
    cli.cmd_devices(None)
    assert capsys.readouterr().out.split("\n") == ["[mic]", "    1  iMac Microphone  (48000 Hz, 1 ch)", ""]
