"""Qwen3-ASR on the GPU (PyTorch + transformers through the ``qwen-asr`` package); AirVibe's default engine.

On real recorded speech and voice commands it made about a third of the errors large-v3-turbo made on
Mandarin, Japanese and mixed speech, and fewer on the clean synthetic clips too
(bench/RESULTS.md), at about 1 s per phrase instead of 0.3 s. ``[stt] engine = "qwen3_asr_gpu"``;
``model`` is a Hugging Face id or a local folder (default Qwen/Qwen3-ASR-1.7B; Qwen/Qwen3-ASR-0.6B is
lighter and a little worse).

Hotwords and the speaker's recent text go into the model's context, which biases recognition toward
those spellings. Whisper's style prompts are left out: they only set punctuation and script for Whisper,
and as context they pull in their own words (a prompt mentioning GitHub turned "Claude Code" into
"GitHub"). The model detects the language itself, but given a whole command in which one sentence is in
another language it may translate or drop that sentence. So the engine offers what
:func:`airvibe.stt.utterance.transcribe_utterance` needs to follow language switches: a cheap language check
per phrase (the model's answer starts with "language X", so a few tokens suffice) and ``decode`` for a
run of same-language phrases.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext

import numpy as np

from .base import SAMPLE_RATE, SUPPORTED_LANGS, SttResult, guess_lang

DEFAULT_MODEL = "Qwen/Qwen3-ASR-1.7B"

# the model's language names (qwen_asr SUPPORTED_LANGUAGES) -> ISO 639-1 (Cantonese: yue, Filipino: fil)
_LANG = {"chinese": "zh", "mandarin": "zh", "japanese": "ja", "english": "en", "cantonese": "yue", "korean": "ko",
         "arabic": "ar", "german": "de", "french": "fr", "spanish": "es", "portuguese": "pt", "indonesian": "id",
         "italian": "it", "russian": "ru", "thai": "th", "vietnamese": "vi", "turkish": "tr", "hindi": "hi",
         "malay": "ms", "dutch": "nl", "swedish": "sv", "danish": "da", "finnish": "fi", "polish": "pl", "czech": "cs",
         "filipino": "fil", "persian": "fa", "greek": "el", "romanian": "ro", "hungarian": "hu", "macedonian": "mk"}
_NAME = {iso: name.capitalize() for name, iso in _LANG.items() if name != "mandarin"}  # "ja" -> "Japanese"
CONTEXT_CHARS = 300  # the context is read before every decode; keep it short
LID_TOKENS = 5  # "language Chinese<asr_text>" and a token of text


def iso_lang(name: str, text: str = "") -> str:
    """'Japanese' -> 'ja', checked against the script of the text: kana only occur in Japanese, and CJK
    text is not English (Japanese full of English terms gets labelled English). When the model names
    several ('English,Japanese') the script decides among them; '' when unknown."""
    names = [_LANG.get(n.strip().lower(), "") for n in (name or "").split(",")]
    names = [n for n in names if n]
    script = guess_lang(text)
    if script == "ja" or (script == "zh" and (not names or names[0] == "en")):
        return script
    if len(names) > 1 and script in names:
        return script
    return names[0] if names else script


def _style_prompt(text: str) -> bool:
    from .utterance import DEFAULT_PROMPTS

    return text in DEFAULT_PROMPTS.values()


def build_context(hotwords: list[str] | None, recent: str | None) -> str:
    """Hotwords, then the end of the speaker's recent text (never a Whisper style prompt)."""
    parts = []
    if hotwords:
        parts.append(" ".join(dict.fromkeys(h.strip() for h in hotwords if h and h.strip())))
    if recent and not _style_prompt(recent):
        parts.append(recent[-CONTEXT_CHARS:])
    return "\n".join(p for p in parts if p)


@contextmanager
def no_allocator_warmup() -> Iterator[None]:
    """Load without transformers' allocator warm-up (one GPU block the size of the model, reserved before the
    weights are copied). On 2026-12-08, with a game holding 9 GB of the 16 GB card, every load of the 1.7B model
    ended the process in torch_cpu.dll (0xC0000005, no traceback) at the first weight of the first shard; the
    same load without the warm-up took 6 s, and the same weights copied to the GPU by hand were fine. The
    warm-up only makes the load a little faster."""
    try:
        import transformers.modeling_utils as mu
    except Exception:  # noqa: BLE001 - a transformers that does not import cannot load the model either; it says why
        yield
        return
    saved = getattr(mu, "caching_allocator_warmup", None)
    if saved is None:
        yield
        return
    mu.caching_allocator_warmup = lambda *a, **k: None
    try:
        yield
    finally:
        mu.caching_allocator_warmup = saved


class Qwen3AsrEngine:
    uses_context = True

    def __init__(self, model: str = DEFAULT_MODEL, device: str = "cuda:0", max_new_tokens: int = 256,
                 languages: tuple[str, ...] = SUPPORTED_LANGS) -> None:
        import torch
        from qwen_asr import Qwen3ASRModel

        if device.startswith("cuda") and not torch.cuda.is_available():
            device = "cpu"
        dtype = torch.bfloat16 if device.startswith("cuda") else torch.float32
        with no_allocator_warmup() if device.startswith("cuda") else nullcontext():
            self.model = Qwen3ASRModel.from_pretrained(model, dtype=dtype, device_map=device,
                                                       max_inference_batch_size=1, max_new_tokens=max_new_tokens)
        self.languages = languages
        size = model.rstrip("/").split("/")[-1].lower().removeprefix("qwen3-asr-")
        self.name = f"qwen3-asr-{size}-" + ("cuda" if device.startswith("cuda") else "cpu")

    def _run(self, audio: np.ndarray, context: str, max_new_tokens: int | None = None,
             force: str | None = None) -> tuple[str, str]:
        """(text, iso language) for one piece of audio; ``force``: recognise it as this language."""
        saved = self.model.max_new_tokens
        if max_new_tokens:
            self.model.max_new_tokens = max_new_tokens
        try:
            out = self.model.transcribe(audio=(audio.astype(np.float32), SAMPLE_RATE), context=context,
                                        language=_NAME.get(force) if force else None)
        finally:
            self.model.max_new_tokens = saved
        if not out:
            return "", ""
        text = (out[0].text or "").strip()
        return text, (force or iso_lang(out[0].language, text))

    def _limited(self, audio: np.ndarray, context: str, hint: str | None = None) -> tuple[str, str]:
        """One run kept to the chosen languages: with one, forced into it; with several the model picks (so
        a switch between them still works), and an answer in another language is done again, forced into the
        speaker's previous language when it is a chosen one, else the first chosen."""
        langs = tuple(self.languages or ())
        if len(langs) == 1:
            return self._run(audio, context, force=langs[0])
        text, lang = self._run(audio, context)
        if langs and lang and lang not in langs:
            text, lang = self._run(audio, context, force=hint if hint in langs else langs[0])
        return text, lang

    def language_probs(self, audio: np.ndarray) -> dict[str, float]:
        """The language the model names for this audio, if it is one of the configured ones."""
        _, lang = self._run(audio, "", LID_TOKENS)
        return {lang: 1.0} if lang in self.languages else {}

    def pick_language(self, audio: np.ndarray, prior: str | None = None) -> str | None:
        """Only called for a single phrase, which ``decode`` recognises in any language: no model call."""
        return prior

    def decode(self, audio: np.ndarray, lang: str | None, hotwords: list[str] | None = None,
               prompt: str | None = None, beam_size: int | None = None) -> SttResult:
        """Transcribe a run of phrases in one language. The model is not forced into ``lang`` (forcing
        the wrong one makes it translate); ``prompt`` (a Whisper style prompt) and ``beam_size`` are
        ignored."""
        text, detected = self._limited(audio, build_context(hotwords, None), hint=lang)
        return SttResult(text=text, lang=detected or (lang or ""))

    def transcribe(self, audio: np.ndarray, lang_hint: str | None = None, hotwords: list[str] | None = None,
                   context: dict[str, str] | None = None) -> SttResult:
        text, lang = self._limited(audio, build_context(hotwords, (context or {}).get(lang_hint or "")), hint=lang_hint)
        return SttResult(text=text, lang=lang)

    def stream_open(self, hotwords: list[str] | None = None):
        """A streaming decoder for partial dictation text (airvibe.stt.streaming), or None: ``qwen-asr``
        streams only on its vLLM backend, and AirVibe loads the model with transformers."""
        if getattr(self.model, "backend", "") != "vllm":
            return None
        return QwenStream(self.model, build_context(hotwords, None))


class QwenStream:
    """``qwen-asr``'s own streaming decoder (vLLM backend): feed audio, read the text so far."""

    def __init__(self, model, context: str, chunk_s: float = 1.0) -> None:
        self.model = model
        self.state = model.init_streaming_state(context=context, chunk_size_sec=chunk_s)

    def feed(self, audio: np.ndarray) -> str:
        self.model.streaming_transcribe(audio.astype(np.float32), self.state)
        return (self.state.text or "").strip()
