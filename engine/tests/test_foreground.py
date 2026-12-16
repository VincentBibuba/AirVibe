"""Click-through for the user's programs: what ``GET /foreground`` answers about the window in front (a
fake one, never the real one), and the app's state logic under node."""

import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from airvibe import foreground, settings
from airvibe.api.server import create_app
from airvibe.config import load_config
from airvibe.foreground import Window, look

SCREEN = (0, 0, 2560, 1440)


def test_a_full_screen_window_alone_switches_nothing_on(tmp_path, monkeypatch):
    """This build guesses nothing about the window in front: only the user's programs switch click-through on."""
    monkeypatch.setattr(foreground, "probe", lambda: Window(exe="player.exe", rect=SCREEN, monitor=SCREEN))
    got = foreground.state(load_config(tmp_path))
    assert (got["known"], got["fullscreen"], got["auto"], got["listed"], got["game"]) == (True, True, False, False, False)
def test_programs_on_the_users_list_are_told_in_front_full_screen_or_not(tmp_path, monkeypatch):
    """``[overlay] click_through_apps`` (names without .exe; any case, a path or .exe given are cut) makes
    ``listed`` true while one of them is in front, windowed or full screen; the picker lists the programs with a
    window (a fake list here, never the PC's), one each; 穿透模式 is kept in settings.json."""
    front = {"window": Window(exe="Notion.exe", rect=(100, 100, 900, 700), monitor=SCREEN)}
    monkeypatch.setattr(foreground, "probe", lambda: front["window"])
    monkeypatch.setattr(foreground, "_visible", lambda: [("Notion.exe", "Notes - Notion"), ("notion.exe", "second window"),
                                                         ("MyGame.exe", "MY GAME"), ("explorer.exe", "Downloads"),
                                                         ("electron.exe", "AirVibe settings"), ("", "no name")])
    app = create_app(load_config(tmp_path), engine_factory=None)
    with TestClient(app) as c:
        h = {"x-airvibe-token": (tmp_path / "api-token").read_text().strip()}
        assert c.get("/foreground", headers=h).json()["listed"] is False  # an empty list
        r = c.put("/settings", headers=h, json={"values": {"overlay.click_through_apps": ["C:/Apps/Notion.EXE", "notion", " mpv "],
                                                          "overlay.click_through": True}})
        assert r.json()["values"]["overlay.click_through_apps"] == ["notion", "mpv"]
        got = c.get("/foreground", headers=h).json()
        assert (got["listed"], got["game"], got["fullscreen"]) == (True, False, False)  # windowed counts
        front["window"] = Window(exe="mpv.exe", rect=SCREEN, monitor=SCREEN)  # full screen too
        assert c.get("/foreground", headers=h).json()["listed"] is True
        front["window"] = Window(exe="code.exe", rect=SCREEN, monitor=SCREEN)
        assert c.get("/foreground", headers=h).json()["listed"] is False
        front["window"] = None  # nothing known: nothing listed either (the app keeps what it knew)
        assert c.get("/foreground", headers=h).json()["listed"] is False
        assert c.get("/foreground/windows").status_code == 401
        assert c.get("/foreground/windows", headers=h).json() == {"windows": [
            {"exe": "mygame", "title": "MY GAME"}, {"exe": "notion", "title": "Notes - Notion"}]}
    v = settings.values(load_config(tmp_path))
    assert v["overlay.click_through_apps"] == ["notion", "mpv"] and v["overlay.click_through"] is True
    assert settings.values(load_config(tmp_path / "fresh"))["overlay.click_through"] is False  # off until switched on


def test_the_real_probe_answers_or_knows_nothing():
    w = foreground.probe()  # reads the foreground window's rectangle and program name; sends nothing to it
    assert w is None or isinstance(look(w)["game"], bool)
    assert all(set(x) == {"exe", "title"} for x in foreground.windows())  # read only, as the picker gets them


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_click_through_state_under_node():
    script = Path(__file__).parent / "js" / "clickthrough.test.cjs"
    p = subprocess.run([shutil.which("node"), str(script)], check=False, capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
