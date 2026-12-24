"""The installed app: the data folder the Windows installer chose, and the app's engine runtime steps
(app/src/setup/runtime.js, under node with a fake process runner)."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from airvibe import config


@pytest.fixture
def appdata(tmp_path, monkeypatch):
    monkeypatch.delenv("AIRVIBE_DATA", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setattr(sys, "platform", "win32")
    folder = tmp_path / "Roaming" / config.APP_DIR
    folder.mkdir(parents=True)
    return folder / "data-dir"


def test_without_a_pointer_the_default_folder(appdata, tmp_path):
    assert config.default_data_dir() == tmp_path / "Local" / config.APP_DIR


def test_the_installers_pointer_utf16_with_a_bom(appdata):
    appdata.write_bytes(b"\xff\xfe" + "D:\\测试 データ\\AirVibe\r\n".encode("utf-16-le"))
    assert config.default_data_dir() == Path("D:\\测试 データ\\AirVibe")


def test_a_pointer_in_utf8_and_airvibe_data_still_wins(appdata, monkeypatch, tmp_path):
    appdata.write_text("\ufeffE:\\AirVibe\n", encoding="utf-8")
    assert config.default_data_dir() == Path("E:\\AirVibe")
    monkeypatch.setenv("AIRVIBE_DATA", str(tmp_path / "given"))
    assert config.default_data_dir() == tmp_path / "given"


def test_an_empty_pointer_is_ignored(appdata, tmp_path):
    appdata.write_text("  \n", encoding="utf-8")
    assert config.default_data_dir() == tmp_path / "Local" / config.APP_DIR


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_runtime_steps_under_node():
    script = Path(__file__).parent / "js" / "setup_runtime.test.cjs"
    p = subprocess.run([shutil.which("node"), "--test", str(script)], capture_output=True, text=True, encoding="utf-8",
                       timeout=120, check=False)
    assert p.returncode == 0, p.stdout + p.stderr


def test_setup_plan_needs_only_the_standard_library():
    """The setup window asks it with a bare Python before any package is installed (-S: no site-packages)."""
    import json

    engine = Path(__file__).resolve().parents[1]
    p = subprocess.run([sys.executable, "-S", "-m", "airvibe.setup_plan", "--languages", "zh,en", "--lang", "ja"], cwd=engine,
                       capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
    assert p.returncode == 0, p.stderr
    plan = json.loads(p.stdout.strip().splitlines()[-1])
    assert plan["ui_lang"] == "ja" and plan["languages"] == ["zh", "en"]
    assert [e["engine"] for e in plan["engines"]] == ["qwen3_asr_gpu", "funasr_nano_gpu", "whisper", "funasr_nano", "sense_voice"]
    assert sum(e["status"] == "recommended" for e in plan["engines"]) == (1 if plan["supported"] else 0)
    assert all(e["model_gb"] > 0 and e["packages_gb"] > 0 for e in plan["engines"])
    assert {k["id"] for k in plan["keys"]} >= {"keyboard", "one"} and plan["keys_recommended"] in {k["id"] for k in plan["keys"]}
    assert plan["reason"] and isinstance(plan["agents"], list)


def test_the_uninstall_deletes_its_own_files_by_name_only():
    """``*.log`` and ``vibe_*.json`` took the user's own files from a data folder that held some."""
    root = Path(__file__).resolve().parents[2]
    text = (root / "app" / "build" / "installer.nsh").read_text(encoding="utf-8-sig")
    macro = text.split("!macro kvDeleteOwn", 1)[1].split("!macroend", 1)[0]
    deleted = re.findall(r'^\s*(?:Delete|RMDir /r) "\$kvDataDir\\(.+)"', macro, re.MULTILINE)
    assert "config.toml" in deleted and not [name for name in deleted if re.search(r"[*?]", name)]
    # ... and none of the logs and vibe files the app writes there is forgotten
    code = "\n".join(p.read_text(encoding="utf-8") for d, kind in ((root / "engine" / "airvibe", "*.py"), (root / "app" / "src", "*.js"))
                     for p in d.rglob(kind) if "node_modules" not in p.parts)
    written = set(re.findall(r"\b(?:vibe_[a-z]+\.(?:json|log(?:\.1)?)|(?:engine|setup)\.log(?:\.1)?)(?![\w.])", code))
    assert {"vibe_state.json", "vibe_asks.log.1", "engine.log"} <= written and not written - set(deleted)
