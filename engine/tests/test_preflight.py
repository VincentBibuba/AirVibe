from collections import namedtuple

from airvibe import preflight
from airvibe.config import Config, TargetConfig


def test_low_disk_is_reported(monkeypatch, tmp_path):
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(preflight.shutil, "disk_usage", lambda p: Usage(100e9, 99e9, 1.2e9))
    assert preflight.check_disk(tmp_path) == [{"code": "low_disk", "free_gb": 1.2}]


def test_missing_key_and_missing_claude(monkeypatch, tmp_path):
    from airvibe.llm import providers

    cfg = Config(data_dir=tmp_path)
    cfg.roles = {"fast": [TargetConfig("claude_code", "haiku")], "smart": [TargetConfig("anthropic", "claude-opus-5-5")]}
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(providers, "_find_claude_exe", lambda: None)
    monkeypatch.setattr(preflight.shutil, "which", lambda name: None)
    codes = preflight.check_models(cfg)
    assert {"code": "no_claude"} in codes and {"code": "no_key", "env": "ANTHROPIC_API_KEY"} in codes


def test_speech_model_failure_is_reported():
    class Broken:
        def get(self, timeout=None):
            raise RuntimeError("speech model failed to load: no CUDA")

    assert preflight.check_stt(Broken())[0]["code"] == "stt_failed"
    assert preflight.check_stt(None) == []
