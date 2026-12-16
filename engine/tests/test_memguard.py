"""Memory: the engine for this computer's RAM and GPU memory, the switch to a smaller engine at start and
while transcribing (simulated readings, fake engines: nothing is loaded), the notices, the settings window's advice."""

import pytest

from airvibe import engines, memguard, models
from airvibe.config import Config, SttConfig
from airvibe.memguard import GuardedEngine, Memory, plan_start
from airvibe.stt.base import SttResult


class Oom(RuntimeError):
    pass


class Fake:
    def __init__(self, name, fail_first=0, exc=None):
        self.name, self.fail, self.exc, self.calls = name, fail_first, exc, 0

    def transcribe(self, audio, lang_hint=None, hotwords=None, context=None):
        self.calls += 1
        if self.fail:
            self.fail -= 1
            raise self.exc or RuntimeError("CUDA out of memory. Tried to allocate 20.00 MiB")
        return SttResult(f"text from {self.name}", "en")


class WithDecode(Fake):
    def decode(self, audio, lang, hotwords=None, prompt=None, beam_size=None):
        return SttResult(f"decoded by {self.name}", lang or "")


# ---- start -------------------------------------------------------------------------------------------
def test_the_configured_engine_loads_when_it_fits():
    p = plan_start("qwen3_asr_gpu", models.QWEN_BIG, [("sense_voice", "")], Memory(32, 12, 16, 10))
    assert (p.engine, p.notice_code) == ("qwen3_asr_gpu", "")


def test_short_gpu_memory_at_start_takes_the_first_smaller_engine_that_fits():
    chain = [("qwen3_asr_gpu", models.QWEN_SMALL), ("sense_voice", "")]
    p = plan_start("qwen3_asr_gpu", models.QWEN_BIG, chain, Memory(32, 12, 16, 3.0))  # another program holds the GPU
    assert (p.engine, p.model, p.notice_code) == ("qwen3_asr_gpu", models.QWEN_SMALL, "start_short")
    p = plan_start("qwen3_asr_gpu", models.QWEN_BIG, chain, Memory(32, 12, 16, 0.5))
    assert p.engine == "sense_voice" and "GB" in p.params["have"]


def test_short_ram_at_start_and_nothing_smaller_keeps_the_engine_and_says_so():
    p = plan_start("funasr_nano", "", [], Memory(8, 0.4))
    assert (p.engine, p.notice_code) == ("funasr_nano", "start_short_kept")
    assert plan_start("funasr_nano", "", [("sense_voice", "")], Memory(8, 1.2)).engine == "sense_voice"


def test_build_guarded_switches_at_start_and_announces_it_once(monkeypatch):
    said = []
    monkeypatch.setattr(memguard, "_listeners", [lambda code, params: said.append((code, params))])
    built = []
    cfg = Config(stt=SttConfig(engine="qwen3_asr_gpu", model=models.QWEN_BIG), languages=["zh", "ja", "en"])
    monkeypatch.setattr(engines, "resolved", lambda cfg: ("qwen3_asr_gpu", models.QWEN_BIG))
    eng = engines.build_guarded(cfg, mem=Memory(16, 9, 8, 1.0), available=lambda e, m: e == "sense_voice",
                                build=lambda e, m: built.append(e) or Fake(e))
    assert built == ["sense_voice"] and eng.name == "sense_voice" and eng.chain == []
    assert [c for c, _ in said] == ["start_short"]
    assert said[0][1]["fallback"] == "SenseVoice-Small (CPU)" and said[0][1]["engine"] == "Qwen3-ASR-1.7B (GPU)"


def test_smaller_engines_are_on_disk_know_the_languages_and_never_go_from_cpu_to_gpu():
    cfg = Config(languages=["zh", "ja"])
    every = lambda e, m: True
    big = [e for e, _, _ in engines.smaller_engines(cfg, "qwen3_asr_gpu", models.QWEN_BIG, every)]
    assert big == ["qwen3_asr_gpu", "funasr_nano", "sense_voice", "whisper"]
    assert [e for e, _, _ in engines.smaller_engines(cfg, "funasr_nano", "", every)] == ["sense_voice", "whisper"]
    assert engines.smaller_engines(cfg, "sense_voice", "", every) == []
    spanish = Config(languages=["es", "en"])  # SenseVoice and Fun-ASR-Nano do not know Spanish
    assert [e for e, _, _ in engines.smaller_engines(spanish, "qwen3_asr_gpu", models.QWEN_BIG, every)] == \
        ["qwen3_asr_gpu", "whisper"]
    assert engines.smaller_engines(cfg, "qwen3_asr_gpu", models.QWEN_BIG, lambda e, m: False) == []


# ---- while transcribing -----------------------------------------------------------------------------
def test_cuda_oom_mid_call_drops_to_the_smaller_engine_and_redoes_the_phrase():
    said = []
    big = Fake("big", fail_first=1)
    eng = GuardedEngine(big, "Big", [("sense_voice", "", "Small")], lambda e, m: Fake("small"),
                        notify=lambda code, p: said.append((code, p)), ram_free=lambda: 10.0)
    r = eng.transcribe(None)
    assert r.text == "text from small" and eng.name == "small" and eng.inner is not big
    assert [c for c, _ in said] == ["gpu_oom"] and said[0][1]["fallback"] == "Small"
    for _ in range(5):  # the phrases after it: the smaller engine, no further notice
        assert eng.transcribe(None).text == "text from small"
    assert len(said) == 1


def test_torch_out_of_memory_error_type_counts_too():
    OutOfMemoryError = type("OutOfMemoryError", (RuntimeError,), {})
    assert memguard.is_oom(OutOfMemoryError("")) and memguard.is_oom(MemoryError())
    assert memguard.is_oom(RuntimeError("CUDA failed with error out of memory"))  # CTranslate2
    assert not memguard.is_oom(RuntimeError("shape mismatch"))


def test_low_ram_mid_call_switches_before_the_next_phrase_reading_at_most_every_two_seconds():
    said, now, reads = [], [100.0], []
    free = [4.0]
    eng = GuardedEngine(Fake("big"), "Big", [("sense_voice", "", "Small")], lambda e, m: Fake("small"),
                        notify=lambda code, p: said.append(code), clock=lambda: now[0],
                        ram_free=lambda: reads.append(1) or free[0])
    assert eng.transcribe(None).text == "text from big"
    free[0] = 0.3
    now[0] += 0.5
    assert eng.transcribe(None).text == "text from big" and len(reads) == 1  # not read again yet
    now[0] += 2.0
    assert eng.transcribe(None).text == "text from small" and said == ["low_ram"]


def test_no_smaller_engine_left_never_raises_and_the_next_phrase_goes_on():
    eng = GuardedEngine(Fake("only", fail_first=1), "Only", [], lambda e, m: Fake("x"), ram_free=lambda: 10.0)
    assert eng.transcribe(None).text == ""  # this phrase is lost, the next ones go on
    assert eng.transcribe(None).text == "text from only"


def test_a_smaller_engine_that_fails_to_load_is_skipped():
    def build(e, m):
        if e == "a":
            raise OSError("model not found")
        return Fake(e)

    eng = GuardedEngine(Fake("big", fail_first=1), "Big", [("a", "", "A"), ("b", "", "B")], build, ram_free=lambda: 9)
    assert eng.transcribe(None).text == "text from b"


def test_other_errors_are_not_swallowed():
    eng = GuardedEngine(Fake("big", fail_first=1, exc=ValueError("bad audio")), "Big", [("b", "", "B")],
                        lambda e, m: Fake(e), ram_free=lambda: 9)
    with pytest.raises(ValueError):
        eng.transcribe(None)


def test_the_guard_has_only_the_helpers_of_the_engine_in_use():
    eng = GuardedEngine(WithDecode("big"), "Big", [("b", "", "B")], lambda e, m: Fake(e), ram_free=lambda: 9)
    assert hasattr(eng, "decode") and eng.decode(None, "ja").text == "decoded by big"
    plain = GuardedEngine(Fake("cpu"), "Cpu", [], lambda e, m: Fake(e), ram_free=lambda: 9)
    assert not hasattr(plain, "decode")  # transcribe_utterance then uses transcribe


def test_notices_are_in_the_ui_language_and_kept_until_someone_listens(monkeypatch):
    monkeypatch.setattr(memguard, "_listeners", [])
    monkeypatch.setattr(memguard, "_pending", [])
    memguard.announce("gpu_oom", {"fallback": "SenseVoice-Small (CPU)"})
    got = []
    memguard.listen(lambda code, p: got.append(memguard.notice(code, "zh", **p)))
    assert got == ["显卡内存用完了：本次剩下的时间改用 SenseVoice-Small (CPU)，语音没有丢。"]
    for lang in ("en", "zh", "zh-Hant", "ja"):
        for code in memguard.NOTICES:
            assert memguard.notice(code, lang, engine="E", fallback="F", have="1.0 GB", need="2.0 GB", size="0.2 GB",
                                   pct=40, n=2, of=3, s=5)


def test_the_engine_sends_the_notice_to_the_overlay(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from airvibe.api.server import create_app

    monkeypatch.setattr(memguard, "_listeners", [])
    monkeypatch.setattr(memguard, "_pending", [("start_short", {"engine": "A", "fallback": "B", "have": "1 GB",
                                                                "need": "5 GB"})])
    app = create_app(Config(data_dir=tmp_path, ui_lang="ja"))
    with TestClient(app):
        ev = [h for h in app.state.airvibe["history"] if h.get("code") == "memory_start_short"]
    assert ev and ev[0]["type"] == "vibe_talk_notice" and "B を使います" in ev[0]["text"]


def test_the_settings_window_gets_the_advice(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from airvibe.api.server import create_app

    monkeypatch.setattr(models, "detect_gpu", lambda: None)
    monkeypatch.setattr(memguard, "ram", lambda: (7.7, 3.0))
    app = create_app(Config(data_dir=tmp_path, ui_lang="en", languages=["zh", "ja"],
                            stt=SttConfig(engine="qwen3_asr_gpu")))
    with TestClient(app) as c:
        token = (tmp_path / "api-token").read_text().strip()
        a = c.get("/settings/engine-advice", headers={"x-airvibe-token": token}).json()
        ja = c.get("/settings/engine-advice?lang=ja", headers={"x-airvibe-token": token}).json()  # the overlay's language
    assert a["tier"] == "cpu-8gb" and a["configured"] == "qwen3_asr_gpu"
    assert a["recommended"] in ("sense_voice", "funasr_nano") and "7.7 GB of RAM" in a["reason"]["text"]
    status = {e["engine"]: e["status"] for e in a["engines"]}
    assert status["qwen3_asr_gpu"] == "too_heavy" and status["funasr_nano_gpu"] == "too_heavy"
    assert a["notice"].startswith(a["reason"]["text"])
    assert ja["reason"]["text"] != a["reason"]["text"] and ja["notice"].startswith(ja["reason"]["text"])
    assert c.get("/settings/engine-advice").status_code == 401


def test_peak_rss_is_read():
    assert memguard.peak_rss_gb() > 0.01


def test_a_change_of_languages_reaches_the_engine_behind_the_guard():
    inner = Fake("qwen")
    inner.languages = ("zh", "ja")
    eng = GuardedEngine(inner, "Qwen", [], lambda e, m: Fake(e), ram_free=lambda: 9)
    assert hasattr(eng, "languages")
    eng.languages = ("en",)  # what PUT /settings does on the loaded engine
    assert inner.languages == ("en",) and "languages" not in eng.__dict__
    assert not hasattr(GuardedEngine(Fake("cpu"), "Cpu", [], lambda e, m: Fake(e)), "languages")


# ---- a GPU model is not loaded without room on the GPU (a segmentation fault, no message) ----------
def test_short_gpu_memory_loads_the_cpu_engine_on_disk_with_a_notice(monkeypatch, tmp_path):
    said, built = [], []
    monkeypatch.setattr(memguard, "_listeners", [lambda code, params: said.append((code, params))])
    monkeypatch.setattr(memguard, "gpu_memory", lambda: (16.0, 3.1))  # two other models hold the GPU
    monkeypatch.setattr(engines, "resolved", lambda cfg: (cfg.stt.engine, cfg.stt.model))  # qwen-asr not needed
    monkeypatch.setattr(engines, "smaller_engines", lambda cfg, e, m, available=None: [
        ("qwen3_asr_gpu", models.QWEN_SMALL, "Qwen3-ASR-0.6B (GPU)"), ("sense_voice", "", "SenseVoice-Small (CPU)")])
    from airvibe.stt import sherpa

    monkeypatch.setattr(sherpa, "SherpaEngine", lambda kind, model, **kw: built.append((kind, model)) or Fake(kind))
    cfg = Config(data_dir=tmp_path, stt=SttConfig(engine="qwen3_asr_gpu", model=models.QWEN_BIG),
                 languages=["zh", "ja", "en"])
    assert engines.build_engine(cfg).name == "sense_voice"  # never the 1.7B
    # from its folder under the data directory (model "" used to mean the current folder)
    assert built == [("sense_voice", str(models.local_dir("sense_voice", tmp_path)))]
    assert said == [("start_short", {"engine": "Qwen3-ASR-1.7B (GPU)", "fallback": "SenseVoice-Small (CPU)",
                                     "have": "3.1 GB", "need": "5.0 GB"})]


def test_short_gpu_memory_and_no_cpu_engine_says_why_instead_of_crashing(monkeypatch):
    said = []
    monkeypatch.setattr(memguard, "_listeners", [lambda code, params: said.append(code)])
    monkeypatch.setattr(memguard, "gpu_memory", lambda: (16.0, 3.1))
    monkeypatch.setattr(engines, "resolved", lambda cfg: ("qwen3_asr_gpu", models.QWEN_BIG))
    cfg = Config(stt=SttConfig(engine="qwen3_asr_gpu", model=models.QWEN_BIG), languages=["zh", "ja", "en"])
    with pytest.raises(memguard.GpuMemoryShort, match="3.1 GB free, 5.0 GB needed"):
        engines.gpu_room(cfg, available=lambda e, m: False)
    assert said == ["start_gpu_short"]
    # the start plan no longer says "kept, may be slow" for a GPU shortage: the load above says why
    assert plan_start("qwen3_asr_gpu", models.QWEN_BIG, [], Memory(32, 12, 16, 3.1)).notice_code == ""


def test_room_on_the_gpu_or_no_gpu_to_read_loads_as_configured(monkeypatch):
    cfg = Config(stt=SttConfig(engine="qwen3_asr_gpu", model=models.QWEN_BIG))
    monkeypatch.setattr(engines, "resolved", lambda cfg: ("qwen3_asr_gpu", models.QWEN_BIG))
    assert engines.gpu_room(cfg, gpu_memory=lambda: (16.0, 9.0)) is None
    assert engines.gpu_room(cfg, gpu_memory=lambda: (0.0, 0.0)) is None  # no nvidia-smi: the engine finds out
    monkeypatch.setattr(engines, "resolved", lambda cfg: ("sense_voice", ""))
    assert engines.gpu_room(cfg, gpu_memory=lambda: 1 / 0) is None  # a CPU engine: nothing read
