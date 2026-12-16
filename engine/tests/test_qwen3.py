"""Qwen3-ASR backend: everything but the model itself (it needs a GPU and the qwen-asr package)."""

import sys
import types
from typing import ClassVar

import numpy as np

from airvibe.stt import qwen3
from airvibe.stt.base import SttResult
from airvibe.stt.utterance import transcribe_utterance
from airvibe.stt.vad import SR


def test_iso_lang():
    assert qwen3.iso_lang("Chinese") == "zh"
    assert qwen3.iso_lang("Japanese,English") == "ja"
    assert qwen3.iso_lang("English") == "en"
    assert qwen3.iso_lang("") == ""
    assert qwen3.iso_lang("Klingon") == ""
    # several named: the script of the text decides (Japanese with English terms stays Japanese)
    assert qwen3.iso_lang("English,Japanese", "このポジションは AWSと GCPの") == "ja"
    assert qwen3.iso_lang("English,Chinese", "Can you check the logs?") == "en"
    assert qwen3.iso_lang("English", "このポジションは AWSと GCPのハイブリッド環境で") == "ja"
    assert qwen3.iso_lang("English", "帮我跑一下 pytest") == "zh"
    assert qwen3.iso_lang("Japanese", "現職ですね") == "ja"  # kanji only: the model's word stands
    assert qwen3.iso_lang("Chinese", "Kubernetes") == "zh"


def test_context_has_hotwords_then_the_end_of_the_recent_text():
    ctx = qwen3.build_context(["AirVibe", "AirVibe", " Terraform "], "あ" * 500)
    words, recent = ctx.split("\n")
    assert words == "AirVibe Terraform"
    assert recent == "あ" * qwen3.CONTEXT_CHARS
    assert qwen3.build_context(None, "你好") == "你好"
    assert qwen3.build_context([], None) == ""
    from airvibe.stt.utterance import DEFAULT_PROMPTS

    assert qwen3.build_context(["AirVibe"], DEFAULT_PROMPTS["ja"]) == "AirVibe"  # a Whisper style prompt is no context


class _FakeModel:
    """Like Qwen3ASRModel: the language is the sample value of the audio (0.2 en, 0.3 zh, 0.4 ja)."""

    NAMES: ClassVar = {0.2: "English", 0.3: "Chinese", 0.4: "Japanese"}
    TEXT: ClassVar = {"English": "Check the logs.", "Chinese": "然后告诉我。", "Japanese": "お願いします。"}

    def __init__(self):
        self.max_new_tokens = 256
        self.calls = []

    def transcribe(self, audio, context="", language=None):
        wav, sr = audio
        loud = wav[np.abs(wav) > 0.05]
        name = self.NAMES[round(float(np.median(loud)), 1)] if loud.size else "English"
        self.calls.append({"sec": round(wav.size / sr, 2), "context": context, "language": language,
                           "max_new_tokens": self.max_new_tokens})
        text = self.TEXT[name][:2] if self.max_new_tokens < 10 else self.TEXT[name]
        return [types.SimpleNamespace(text=f" {text} ", language=name)]


def _engine(monkeypatch):
    fake, loaded = _FakeModel(), {}

    class Qwen3ASRModel:
        @staticmethod
        def from_pretrained(name, **kw):
            loaded.update(name=name, **kw)
            return fake

    monkeypatch.setitem(sys.modules, "qwen_asr", types.SimpleNamespace(Qwen3ASRModel=Qwen3ASRModel))
    torch = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False),
                                  bfloat16="bf16", float32="f32")
    monkeypatch.setitem(sys.modules, "torch", torch)  # CI has no PyTorch
    return qwen3.Qwen3AsrEngine("Qwen/Qwen3-ASR-0.6B"), fake, loaded


def test_engine_loads_on_cpu_without_cuda_and_passes_context(monkeypatch):
    eng, fake, loaded = _engine(monkeypatch)
    assert loaded["name"] == "Qwen/Qwen3-ASR-0.6B" and loaded["max_inference_batch_size"] == 1
    assert (loaded["device_map"], loaded["dtype"]) == ("cpu", "f32")
    assert eng.name == "qwen3-asr-0.6b-cpu"
    r = eng.transcribe(np.full(SR, 0.3, dtype=np.float32), lang_hint="zh", hotwords=["pytest"],
                       context={"zh": "刚才说的", "ja": "さっき"})
    assert (r.text, r.lang) == ("然后告诉我。", "zh")
    assert fake.calls[0]["context"] == "pytest\n刚才说的" and fake.calls[0]["language"] is None


def test_the_model_loads_without_the_allocator_warm_up_and_puts_it_back(monkeypatch):
    """2026-12-08: with a game holding most of the card, transformers' warm-up made every load of the model
    crash the process (0xC0000005 in torch_cpu.dll); without it the same load took 6 s."""
    seen = []

    def warmup(*a, **k):
        seen.append("warm-up")

    mu = types.SimpleNamespace(caching_allocator_warmup=warmup)
    monkeypatch.setitem(sys.modules, "transformers", types.SimpleNamespace(modeling_utils=mu))
    monkeypatch.setitem(sys.modules, "transformers.modeling_utils", mu)
    fake = _FakeModel()

    class Qwen3ASRModel:
        @staticmethod
        def from_pretrained(name, **kw):
            sys.modules["transformers.modeling_utils"].caching_allocator_warmup("model", {}, None)
            return fake

    monkeypatch.setitem(sys.modules, "qwen_asr", types.SimpleNamespace(Qwen3ASRModel=Qwen3ASRModel))
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace(
        cuda=types.SimpleNamespace(is_available=lambda: True), bfloat16="bf16", float32="f32"))
    eng = qwen3.Qwen3AsrEngine()
    assert eng.model is fake and eng.name == "qwen3-asr-1.7b-cuda"
    assert seen == []  # not warmed up during the load
    assert mu.caching_allocator_warmup is warmup  # and left as it was for everything else
    with qwen3.no_allocator_warmup():
        pass
    monkeypatch.delitem(sys.modules, "transformers.modeling_utils")
    monkeypatch.setitem(sys.modules, "transformers", None)  # not installed: nothing to do
    with qwen3.no_allocator_warmup():
        pass


def test_language_check_is_short_and_restores_the_token_limit(monkeypatch):
    eng, fake, _ = _engine(monkeypatch)
    assert eng.language_probs(np.full(SR, 0.4, dtype=np.float32)) == {"ja": 1.0}
    assert fake.calls[-1]["max_new_tokens"] == qwen3.LID_TOKENS
    assert fake.max_new_tokens == 256
    n = len(fake.calls)
    assert eng.pick_language(np.full(SR, 0.2, dtype=np.float32), prior="zh") == "zh"  # decode detects it
    assert len(fake.calls) == n


def test_command_with_a_language_switch_is_decoded_per_language(monkeypatch):
    """A whole command given at once may come back with the English sentence translated or dropped."""

    class EnergyVad:
        def reset(self):
            pass

        def __call__(self, frame):
            return 0.9 if float(np.abs(frame).mean()) > 0.05 else 0.0

    eng, fake, _ = _engine(monkeypatch)
    a = np.concatenate([np.full(int(s * SR), v, dtype=np.float32)
                        for s, v in [(0.2, 0), (1.5, 0.2), (0.5, 0), (1.5, 0.3), (0.3, 0)]])
    r = transcribe_utterance(eng, a, hotwords=["AirVibe"], vad=EnergyVad())
    assert r.text == "Check the logs. 然后告诉我。"
    full = [c for c in fake.calls if c["max_new_tokens"] == 256]
    assert len(full) == 2 and all(c["context"] == "AirVibe" for c in full)  # no Whisper style prompt


def test_decode_reports_the_detected_language(monkeypatch):
    eng, _, _ = _engine(monkeypatch)
    r = eng.decode(np.full(SR, 0.4, dtype=np.float32), "zh", ["AirVibe"], prompt="はい。")
    assert r == SttResult(text="お願いします。", lang="ja")
