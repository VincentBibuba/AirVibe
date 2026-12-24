"""sherpa-onnx engines: SenseVoice, Qwen3-ASR, Fun-ASR-Nano (CPU, no PyTorch)."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from .base import SAMPLE_RATE, SttResult

_SENSEVOICE_LANG = re.compile(r"<\|(zh|en|ja|ko|yue|nospeech)\|>")
_KANA = re.compile(r"[\u3040-\u30ff]")
_JA = r"[\u3000-\u30ff\u3400-\u9fff\uff00-\uffef]"
_JA_SPACE = re.compile(rf"(?<={_JA})\s+|\s+(?={_JA})")


def without_word_spaces(text: str) -> str:
    """SenseVoice writes Japanese with punctuation in words ("明日 の 作業 は 10 時 から"); nobody types it like that.
    Spaces between Latin words stay, and so does every text without kana."""
    return _JA_SPACE.sub("", text) if _KANA.search(text) else text


def _find(d: Path, *patterns: str) -> str:
    for pat in patterns:
        hits = sorted(d.glob(pat))
        if hits:
            return str(hits[0])
    raise FileNotFoundError(f"{' or '.join(patterns)} not found in {d}")  # words, not a Python tuple


class SherpaEngine:
    """``kind`` is one of ``sense_voice``, ``qwen3_asr``, ``funasr_nano``; ``model_dir`` the unpacked model."""

    def __init__(self, kind: str, model_dir: str | Path, num_threads: int = 4, language: str = "") -> None:
        """``language``: SenseVoice recognises only this one (zh, en, ja, ko, yue; "" = it detects)."""
        import sherpa_onnx as so

        d = Path(model_dir)
        self.kind = kind
        self.name = f"{kind}-cpu"
        if kind == "sense_voice":
            self.rec = so.OfflineRecognizer.from_sense_voice(
                model=_find(d, "model.int8.onnx", "model.onnx"), tokens=_find(d, "tokens.txt"),
                num_threads=num_threads, use_itn=True, language=language)
        elif kind == "qwen3_asr":
            self.rec = so.OfflineRecognizer.from_qwen3_asr(
                conv_frontend=_find(d, "conv_frontend*.onnx", "*frontend*.onnx"),
                encoder=_find(d, "encoder*.onnx"), decoder=_find(d, "decoder*.onnx"),
                tokenizer=str(d / "tokenizer") if (d / "tokenizer").is_dir() else str(d),
                num_threads=num_threads)
        elif kind == "funasr_nano":
            self.rec = so.OfflineRecognizer.from_funasr_nano(
                encoder_adaptor=_find(d, "encoder_adaptor*.onnx", "*adaptor*.onnx"),
                llm=_find(d, "llm*.onnx"), embedding=_find(d, "embedding*.onnx"),
                tokenizer=str(d / "Qwen3-0.6B") if (d / "Qwen3-0.6B").is_dir() else str(d),
                num_threads=num_threads)
        else:
            raise ValueError(f"unknown sherpa engine kind {kind!r}")

    def transcribe(self, audio: np.ndarray, lang_hint: str | None = None, hotwords: list[str] | None = None,
                   context: dict[str, str] | None = None) -> SttResult:
        stream = self.rec.create_stream()
        stream.accept_waveform(SAMPLE_RATE, audio.astype(np.float32))
        self.rec.decode_stream(stream)
        r = stream.result
        text = r.text.strip()
        if self.kind == "sense_voice":
            text = without_word_spaces(text)
        lang = ""
        raw_lang = getattr(r, "lang", "") or ""
        m = _SENSEVOICE_LANG.search(raw_lang)
        if m:
            lang = "" if m.group(1) == "nospeech" else m.group(1)
        return SttResult(text=text, lang=lang)
