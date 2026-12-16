"""The overlay's Vibe board lists every working or waiting row and only the newest finished ones
([vibe] overlay_done_max): the limit's engine side, and the overlay's pure helper under node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from airvibe import settings
from airvibe.api.server import create_app
from airvibe.config import Config, load_config
from airvibe.stt.base import SttResult
from airvibe.vibe import OVERLAY_DONE_MAX, overlay_done_max


class FakeEngine:
    name = "fake"

    def transcribe(self, audio, lang_hint=None, hotwords=None, context=None):
        return SttResult(text="", lang="en")


def _next(ws, kind):
    """The next event of this type (others may come first)."""
    while True:
        ev = ws.receive_json()
        if ev.get("type") == kind:
            return ev


@pytest.mark.parametrize(("value", "want"), [
    (None, 3), (5, 5), (0, 0), ("2", 2), (2.9, 2), (-1, 3), ("many", 3), (True, 3), (float("inf"), 3),
])
def test_overlay_done_max_defaults_to_three_and_ignores_bad_values(value, want):
    section = {} if value is None else {"overlay_done_max": value}
    assert OVERLAY_DONE_MAX == 3
    assert overlay_done_max(section) == want


def test_overlay_done_max_in_the_settings_window(tmp_path):
    assert settings.values(Config(data_dir=tmp_path))["vibe.overlay_done_max"] == 3
    assert settings.save(tmp_path, {"vibe.overlay_done_max": "5"}) == []  # applies at once, no restart
    assert settings.values(load_config(tmp_path))["vibe.overlay_done_max"] == 5
    for bad in (-1, 1.5, "x", None):
        with pytest.raises(ValueError):
            settings.save(tmp_path, {"vibe.overlay_done_max": bad})
    assert json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))["vibe.overlay_done_max"] == 5


def test_overlay_reads_the_limit_and_follows_the_settings_window(tmp_path):
    (tmp_path / "config.toml").write_text("[vibe]\noverlay_done_max = 4\n", encoding="utf-8")
    app = create_app(load_config(tmp_path), engine_factory=FakeEngine)
    with TestClient(app) as c:
        h = {"x-airvibe-token": (tmp_path / "api-token").read_text().strip()}
        assert c.get("/vibe/overlay").status_code == 401
        assert c.get("/vibe/overlay", headers=h).json() == {"done_max": 4}
        with c.websocket_connect(f"/ws?token={h['x-airvibe-token']}&replay=0") as ws:
            r = c.put("/settings", headers=h, json={"values": {"vibe.overlay_done_max": 0}})
            assert r.json()["restart"] == []
            ev = _next(ws, "vibe_overlay")
            assert ev["done_max"] == 0
        assert c.get("/vibe/overlay", headers=h).json() == {"done_max": 0}


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_board_helper_under_node():
    script = Path(__file__).parent / "js" / "overlay_board.test.cjs"
    p = subprocess.run([shutil.which("node"), str(script)], check=False, capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_fold_helper_under_node():
    """The fold's anchor math (app/src/overlay/fold.js): the pill keeps the side nearest the screen edge, the bar stays."""
    script = Path(__file__).parent / "js" / "overlay_fold.test.cjs"
    p = subprocess.run([shutil.which("node"), str(script)], check=False, capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
