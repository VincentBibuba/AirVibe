"""Fun-ASR-Nano on the GPU (PyTorch through the ``funasr`` package).

As accurate as Qwen3-ASR-1.7B on the owner's real Mandarin and Japanese and a little faster, but it
drops or translates a whole sentence in a second language more often and has no language check to
split on (bench/RESULTS.md). ``[stt] engine = "funasr_nano_gpu"``; ``model`` is the
Hugging Face id or a local folder (default FunAudioLLM/Fun-ASR-Nano-2512). Hotwords go to the model's
hotword list; the language is read from the script of the text (kana: ja, other CJK: zh, Latin: en).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .base import SttResult, guess_lang

DEFAULT_MODEL = "FunAudioLLM/Fun-ASR-Nano-2512"


class FunAsrNanoEngine:
    def __init__(self, model: str = DEFAULT_MODEL, device: str = "cuda:0") -> None:
        import torch
        from funasr import AutoModel

        if device.startswith("cuda") and not torch.cuda.is_available():
            device = "cpu"
        where = {} if Path(model).exists() else {"hub": "hf"}  # a local folder, or a Hugging Face id
        self.model = AutoModel(model=model, device=device, disable_update=True, log_level="ERROR", **where)
        self.name = f"fun-asr-nano-{'cuda' if device.startswith('cuda') else 'cpu'}"

    def transcribe(self, audio: np.ndarray, lang_hint: str | None = None, hotwords: list[str] | None = None,
                   context: dict[str, str] | None = None) -> SttResult:
        import torch

        kw = {"hotwords": list(dict.fromkeys(h.strip() for h in hotwords if h.strip()))} if hotwords else {}
        res = self.model.generate(input=[torch.from_numpy(audio.astype(np.float32))], cache={}, batch_size=1,
                                  disable_pbar=True, **kw)
        text = (res[0].get("text", "") if res else "").strip()
        return SttResult(text=text, lang=guess_lang(text) or (lang_hint or ""))
