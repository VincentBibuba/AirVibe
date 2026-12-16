"""Choosing the speech engine: three selectable engines, only one loaded, Whisper when PyTorch is missing."""

import sys
import types

import numpy as np
import pytest

from airvibe import engines, settings
from airvibe.config import Config, SttConfig, load_config
from airvibe.stt import funasr_nano, qwen3


@pytest.fixture
def made(monkeypatch):
    """Record which engine class build_engine constructs, and with which model, without loading any."""
    log = []
    monkeypatch.setattr(qwen3, "Qwen3AsrEngine", lambda model, **kw: log.append(("qwen3", model)) or "qwen3")
    monkeypatch.setattr(funasr_nano, "FunAsrNanoEngine", lambda model, **kw: log.append(("fun", model)) or "fun")
    from airvibe.stt import whisper

    monkeypatch.setattr(whisper, "WhisperEngine", lambda model, **kw: log.append(("whisper", model)) or "whisper")
    monkeypatch.setattr(engines, "torch_engine_missing", lambda package: "")
    monkeypatch.setattr(engines, "gpu_room", lambda cfg: None)  # not this PC's GPU memory
    return log


def test_qwen3_asr_is_the_default_engine():
    assert SttConfig().engine == "qwen3_asr_gpu"


def test_each_engine_gets_its_own_default_model(made):
    for engine in ("qwen3_asr_gpu", "funasr_nano_gpu", "whisper"):
        engines.build_engine(Config(stt=SttConfig(engine=engine)))
    assert made == [("qwen3", qwen3.DEFAULT_MODEL), ("fun", funasr_nano.DEFAULT_MODEL), ("whisper", "large-v3-turbo")]


def test_a_named_model_is_used_and_a_whisper_name_is_not_passed_to_another_engine(made):
    engines.build_engine(Config(stt=SttConfig(engine="qwen3_asr_gpu", model="Qwen/Qwen3-ASR-0.6B")))
    engines.build_engine(Config(stt=SttConfig(engine="funasr_nano_gpu", model="large-v3")))
    engines.build_engine(Config(stt=SttConfig(engine="whisper", model="large-v3")))
    assert made == [("qwen3", "Qwen/Qwen3-ASR-0.6B"), ("fun", funasr_nano.DEFAULT_MODEL), ("whisper", "large-v3")]


def test_without_pytorch_or_the_package_whisper_is_used(made, monkeypatch, caplog):
    monkeypatch.setattr(engines, "torch_engine_missing", lambda package: f"the {package} package is not installed")
    assert engines.build_engine(Config(stt=SttConfig(engine="qwen3_asr_gpu", model="Qwen/Qwen3-ASR-0.6B"))) == "whisper"
    assert engines.build_engine(Config(stt=SttConfig(engine="funasr_nano_gpu"))) == "whisper"
    assert made == [("whisper", "large-v3-turbo"), ("whisper", "large-v3-turbo")]
    assert "qwen_asr package is not installed" in caplog.text


def test_missing_package_is_reported():
    assert "not installed" in engines.torch_engine_missing("no_such_package_airvibe")


def test_engine_is_a_restart_setting_with_three_choices(tmp_path):
    item = next(i for i in settings.schema() if i["key"] == "stt.engine")
    assert item["choices"] == ["qwen3_asr_gpu", "funasr_nano_gpu", "whisper", "funasr_nano", "sense_voice"] and item["restart"]
    assert settings.save(tmp_path, {"stt.engine": "whisper"}) == ["stt.engine"]
    cfg = load_config(tmp_path)
    assert cfg.stt.engine == "whisper" and settings.values(cfg)["stt.engine"] == "whisper"
    with pytest.raises(ValueError, match="not one of"):
        settings.save(tmp_path, {"stt.engine": "deepgram"})


def test_guess_lang_by_script():
    assert funasr_nano.guess_lang("このPRを直して") == "ja"
    assert funasr_nano.guess_lang("帮我跑一下pytest") == "zh"
    assert funasr_nano.guess_lang("Open a new session.") == "en"
    assert funasr_nano.guess_lang("123。") == ""


def test_fun_asr_nano_passes_hotwords_and_reads_the_language(monkeypatch):
    calls = {}

    class AutoModel:
        def __init__(self, **kw):
            calls["init"] = kw

        def generate(self, input, **kw):
            calls["generate"] = kw
            return [{"text": " 帮我跑一下pytest的测试 "}]

    monkeypatch.setitem(sys.modules, "funasr", types.SimpleNamespace(AutoModel=AutoModel))
    torch = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False), from_numpy=lambda a: a)
    monkeypatch.setitem(sys.modules, "torch", torch)  # CI has no PyTorch
    eng = funasr_nano.FunAsrNanoEngine()
    assert calls["init"]["model"] == funasr_nano.DEFAULT_MODEL and calls["init"]["hub"] == "hf"
    assert calls["init"]["device"] == "cpu" and eng.name == "fun-asr-nano-cpu"
    r = eng.transcribe(np.zeros(16000, dtype=np.float32), lang_hint="ja", hotwords=["pytest", "pytest", " "])
    assert (r.text, r.lang) == ("帮我跑一下pytest的测试", "zh")
    assert calls["generate"]["hotwords"] == ["pytest"]


# ---- a model in the cache loads without the network ----------------------------------------------
class RefusingHub:
    """A Hugging Face endpoint on this machine that takes each connection and drops it, counting them."""

    def __init__(self):
        import socket
        import threading

        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        self.connections = 0
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            self.connections += 1
            conn.close()


@pytest.fixture
def offline_hub(monkeypatch, tmp_path):
    """A cache holding one model's config.json, and a Hub that refuses: (hub, cache folder, repo)."""
    from huggingface_hub import constants

    hub = RefusingHub()  # given as ``endpoint``: hf_hub_download builds its URLs from the import-time ENDPOINT
    monkeypatch.setattr(constants, "HF_HUB_OFFLINE", False)
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.delenv("TRANSFORMERS_OFFLINE", raising=False)
    repo, rev = "Org/Model", "0123456789abcdef0123456789abcdef01234567"
    d = tmp_path / "hub" / "models--Org--Model"
    (d / "refs").mkdir(parents=True)
    (d / "refs" / "main").write_text(rev)
    (d / "snapshots" / rev).mkdir(parents=True)
    (d / "snapshots" / rev / "config.json").write_text("{}")
    monkeypatch.setattr(engines.memguard, "_listeners", [])
    monkeypatch.setattr(engines.memguard, "_pending", [])
    yield hub, tmp_path / "hub", repo
    hub.sock.close()


def test_a_cached_model_loads_without_asking_the_hub(offline_hub, monkeypatch):
    import contextlib
    import time

    from huggingface_hub import hf_hub_download

    hub, cache, repo = offline_hub
    load = lambda: hf_hub_download(repo, "config.json", cache_dir=str(cache), endpoint=hub.url)
    assert engines.load_local_first(load, repo).endswith("config.json")
    assert hub.connections == 0
    # the same load without the change asks the Hub first: huggingface_hub 0.36 six tries per file with 23 s of
    # waits in between (skipped here), the 4 to 6 minutes for a whole model; 2.x fails on the dropped
    # connection instead of using the cached file
    monkeypatch.setattr(time, "sleep", lambda s: None)
    with contextlib.suppress(Exception):  # either way it went to the network
        load()
    assert hub.connections > 0


def test_offline_is_only_for_the_load(offline_hub):
    from huggingface_hub import constants

    seen = []
    engines.load_local_first(lambda: seen.append((constants.HF_HUB_OFFLINE, engines.os.environ.get("HF_HUB_OFFLINE"))))
    assert seen == [(True, "1")]
    assert constants.HF_HUB_OFFLINE is False and "HF_HUB_OFFLINE" not in engines.os.environ
    th = sys.modules.get("transformers.utils.hub")
    assert th is None or th._is_offline_mode is False


def test_missing_files_are_fetched_online_with_one_notice_when_the_hub_does_not_answer(offline_hub, monkeypatch):
    import time

    from huggingface_hub import constants, hf_hub_download

    hub, cache, repo = offline_hub
    calls, notices = [], []
    engines.memguard.listen(lambda code, p: notices.append(engines.memguard.notice(code, "zh", **p)))

    def load():
        calls.append("offline" if constants.HF_HUB_OFFLINE else "online")
        if calls[-1] == "online":
            time.sleep(0.3)  # waiting on the network
            return "engine"
        return hf_hub_download(repo, "chat_template.json", cache_dir=str(cache), endpoint=hub.url)  # not cached

    assert engines.load_local_first(load, repo, wait_s=0.05, reachable=lambda: False) == "engine"
    assert calls == ["offline", "online"] and len(notices) == 1 and "网络不通" in notices[0] and repo in notices[0]
    calls.clear()
    engines.load_local_first(load, repo, wait_s=0.05, reachable=lambda: True)  # a slow download, network fine
    assert calls == ["offline", "online"] and len(notices) == 1
    monkeypatch.setattr(constants, "ENDPOINT", hub.url)
    assert not engines.hub_reachable(timeout=2)  # the refusing Hub counts as unreachable


def test_out_of_memory_and_the_users_offline_setting_are_not_retried_online(offline_hub, monkeypatch):
    calls = []

    def oom():
        calls.append(1)
        raise RuntimeError("CUDA out of memory")

    with pytest.raises(RuntimeError):
        engines.load_local_first(oom)
    assert calls == [1]
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    with pytest.raises(FileNotFoundError):
        engines.load_local_first(lambda: calls.append(2) or (_ for _ in ()).throw(FileNotFoundError("x")))
    assert calls == [1, 2]


def test_every_hub_engine_is_loaded_local_first(made, monkeypatch):
    seen = []
    monkeypatch.setattr(engines, "load_local_first", lambda load, what="": seen.append(what) or load())
    for engine in ("qwen3_asr_gpu", "funasr_nano_gpu", "whisper"):
        engines.build_engine(Config(stt=SttConfig(engine=engine)))
    assert seen == [qwen3.DEFAULT_MODEL, funasr_nano.DEFAULT_MODEL, "large-v3-turbo"]


def test_downloads_do_not_tell_the_user_to_turn_on_developer_mode(tmp_path, monkeypatch, recwarn):
    """without the symlink privilege huggingface_hub warned "activate Developer Mode" during the
    install; AirVibe's download works without symlinks, so the warning is off."""
    import os

    import huggingface_hub
    from huggingface_hub import constants, file_download

    from airvibe import models

    monkeypatch.setattr(constants, "HF_HUB_DISABLE_SYMLINKS_WARNING", False)
    monkeypatch.delenv("HF_HUB_DISABLE_SYMLINKS_WARNING", raising=False)
    monkeypatch.setattr(file_download, "_are_symlinks_supported_in_dir", {})

    def no_symlinks(*a, **kw):
        raise OSError(1314, "A required privilege is not held by the client")

    monkeypatch.setattr(os, "symlink", no_symlinks)
    monkeypatch.setattr(huggingface_hub, "snapshot_download", lambda repo, **kw: str(tmp_path / "snap"))
    assert models.hub_download("Org/Model", cache_dir=str(tmp_path / "hub")) == str(tmp_path / "snap")
    assert not [w for w in recwarn if "Developer Mode" in str(w.message)]
    assert constants.HF_HUB_DISABLE_SYMLINKS_WARNING is True and os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] == "1"
