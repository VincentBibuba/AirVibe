"""faster-whisper engine (CUDA when available, CPU otherwise)."""

from __future__ import annotations

import glob
import os
import sys
from pathlib import Path

import numpy as np

from .base import SUPPORTED_LANGS, SttResult


def _add_cuda_dlls() -> None:
    """pip's nvidia-* wheels ship cuBLAS/cuDNN DLLs that ctranslate2 must find before it loads."""
    if sys.platform != "win32":
        return
    for base in {Path(p) / "nvidia" for p in sys.path if p and (Path(p) / "nvidia").is_dir()}:
        for d in glob.glob(str(base / "*" / "bin")):
            os.add_dll_directory(d)
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


class WhisperEngine:
    uses_context = True

    def __init__(self, model: str = "large-v3-turbo", device: str = "auto", compute_type: str = "auto",
                 languages: tuple[str, ...] = SUPPORTED_LANGS, beam_size: int = 1) -> None:
        _add_cuda_dlls()
        from faster_whisper import WhisperModel

        if device == "auto":
            import ctranslate2

            device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        if compute_type == "auto":
            compute_type = "float16" if device == "cuda" else "int8"
        self.name = f"whisper-{model}-{device}"
        self.languages = languages
        self.beam_size = beam_size
        self.model = WhisperModel(model, device=device, compute_type=compute_type)

    def language_probs(self, audio: np.ndarray) -> dict[str, float]:
        """Language probabilities for this audio, restricted to the configured languages (empty on failure)."""
        try:
            _, _, probs = self.model.detect_language(audio)
        except Exception:  # noqa: BLE001 - callers fall back to a prior
            return {}
        return {lang: p for lang, p in probs if lang in self.languages}

    def pick_language(self, audio: np.ndarray, prior: str | None = None) -> str | None:
        """Detect on this chunk, restricted to the configured languages.

        Speakers switch language between sentences, so a previous language is only a tie-breaker: it
        wins when detection on this (often short) chunk is unsure and still gives it some weight.
        Forcing a wrong language makes Whisper translate instead of transcribe. With one language chosen
        that one is used without asking.
        """
        if len(self.languages) == 1:
            return self.languages[0]
        allowed = self.language_probs(audio)
        if not allowed:
            return prior
        best, p_best = max(allowed.items(), key=lambda x: x[1])
        if prior and prior != best and p_best < 0.6 and allowed.get(prior, 0.0) >= 0.15:
            return prior
        return best

    def decode(self, audio: np.ndarray, lang: str | None, hotwords: list[str] | None = None,
               prompt: str | None = None, beam_size: int | None = None) -> SttResult:
        """Transcribe ``audio`` as ``lang`` (None lets Whisper choose)."""
        segments, info = self.model.transcribe(
            audio,
            language=lang,
            beam_size=beam_size or self.beam_size,
            vad_filter=False,  # AirVibe segments with its own VAD before calling the engine
            condition_on_previous_text=False,
            hotwords=" ".join(hotwords) if hotwords else None,
            initial_prompt=prompt or None,
            without_timestamps=True,
        )
        segs = list(segments)
        text = "".join(s.text for s in segs).strip()
        nsp = max((s.no_speech_prob for s in segs), default=None)
        lp = float(np.mean([s.avg_logprob for s in segs])) if segs else None
        return SttResult(text=text, lang=info.language, confidence=lp, no_speech_prob=nsp)

    def transcribe(self, audio: np.ndarray, lang_hint: str | None = None, hotwords: list[str] | None = None,
                   context: dict[str, str] | None = None) -> SttResult:
        lang = self.pick_language(audio, prior=lang_hint)
        # same speaker, same language: continuity, 简/繁
        return self.decode(audio, lang, hotwords, prompt=(context or {}).get(lang) or None)
