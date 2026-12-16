"""Transcribe one whole utterance in which the speaker may switch between Mandarin, Japanese and English.

Whisper decodes a whole recording in a single language. Given "Can you check the logs? 然后告诉我哪里出错了。" it picks
Chinese and drops the English sentence. So the utterance is cut at its pauses, each phrase's language is
detected, neighbouring phrases in the same language are decoded together (more context, fewer decodes), and
the pieces are joined. Words from another language inside one phrase ("帮我跑一下 pytest") are kept by
the prompt: a short sample in the target language that already mixes in Latin-script terms, which also
sets simplified Chinese and punctuation.

Used by vibe coding mode, where commands are 2-30 s and accuracy matters more than 100 ms.
"""

from __future__ import annotations

import re

import numpy as np

from .base import SAMPLE_RATE, SttResult
from .hallucination import normalize
from .vad import FRAME, SileroVad

# Style prompts: what a transcript in that language looks like. Keep them short; Whisper only uses the
# last ~220 tokens of the prompt and a long one slows every call.
DEFAULT_PROMPTS = {
    "zh": "好的。我用语音跟Claude Code说话，让它在新的会话里改代码、跑测试，然后commit，push到GitHub。",
    "ja": "はい。音声でClaude Codeに指示して、新しいセッションでコードを直して、テストを実行してもらいます。",
    "en": "Okay. I talk to Claude Code by voice: open a new session, fix the code, run the tests, then commit.",
}

PAUSE_S = 0.3  # a pause this long may separate two languages
MIN_PHRASE_S = 1.0  # shorter phrases are joined to a neighbour: language detection needs some speech
SWITCH_P = 0.5  # a phrase leaves the previous phrase's language only when detection is at least this sure

_LATIN_END = re.compile(r"[A-Za-z0-9.,!?;:)\]]$")
_LATIN_START = re.compile(r"^[A-Za-z0-9(\[]")


def split_phrases(audio: np.ndarray, vad: SileroVad | None = None, pause_s: float = PAUSE_S,
                  min_phrase_s: float = MIN_PHRASE_S) -> list[tuple[int, int]]:
    """Sample ranges of the phrases in ``audio``, cut in the middle of pauses (the ranges cover it all)."""
    n = audio.size // FRAME
    if n == 0:
        return [(0, audio.size)] if audio.size else []
    vad = vad or SileroVad()
    vad.reset()
    speech = [vad(audio[i * FRAME:(i + 1) * FRAME]) >= 0.5 for i in range(n)]
    return spans_from_speech(speech, audio.size, pause_s, min_phrase_s)


def spans_from_speech(speech: list[bool], size: int, pause_s: float = PAUSE_S,
                      min_phrase_s: float = MIN_PHRASE_S) -> list[tuple[int, int]]:
    """:func:`split_phrases` from the per-frame speech flags (Silero is run from the start of the audio, so
    flags gathered frame by frame while recording give the same phrases; airvibe.stt.streaming)."""
    if not speech:
        return [(0, size)] if size else []
    pause = max(1, int(pause_s * SAMPLE_RATE / FRAME))
    cuts, run, seen = [], 0, False
    for i, s in enumerate(speech):
        if s:
            if seen and run >= pause:
                cuts.append((i - run // 2) * FRAME)
            seen, run = True, 0
        else:
            run += 1
    bounds = [0, *cuts, size]
    spans = [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]
    # join short phrases to the next one (the last one to the previous)
    min_len = int(min_phrase_s * SAMPLE_RATE)
    merged: list[tuple[int, int]] = []
    for a, b in spans:
        if merged and merged[-1][1] - merged[-1][0] < min_len:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    if len(merged) > 1 and merged[-1][1] - merged[-1][0] < min_len:
        last = merged.pop()
        merged[-1] = (merged[-1][0], last[1])
    return merged


def _join(parts: list[str]) -> str:
    out = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if out and (_LATIN_END.search(out) or _LATIN_START.search(p)):
            out += " "
        out += p
    return out


def _echoes_prompt(text: str, prompt: str | None, hotwords: list[str] | None) -> bool:
    """On silence or noise Whisper can repeat its prompt or hotwords instead of transcribing."""
    t = normalize(text)
    if not t:
        return False
    if prompt and len(t) >= 6 and t in normalize(prompt):
        return True
    return bool(hotwords) and t in {normalize(h) for h in hotwords} | {normalize(" ".join(hotwords))}


def transcribe_utterance(engine, audio: np.ndarray, hotwords: list[str] | None = None,
                         prompts: dict[str, str] | None = None, lang_hint: str | None = None,
                         beam_size: int = 5, vad: SileroVad | None = None) -> SttResult:
    """Transcribe a whole utterance, following language switches at pauses.

    ``engine`` is a WhisperEngine or another engine with ``language_probs``, ``pick_language`` and
    ``decode`` (Qwen3AsrEngine: given a whole command it may translate or drop a sentence in a second
    language too). Engines without ``decode`` are called once on the whole audio. ``prompts`` overrides
    :data:`DEFAULT_PROMPTS` per language; ``lang_hint`` is the language to assume when the first phrase
    is unclear.
    """
    if not hasattr(engine, "decode"):
        return engine.transcribe(audio, lang_hint=lang_hint, hotwords=hotwords)
    prompts = {**DEFAULT_PROMPTS, **(prompts or {})}
    spans = split_phrases(audio, vad)
    if not spans:
        return SttResult(text="")
    # language per phrase; an unsure phrase keeps the previous phrase's language
    langs: list[str | None] = []
    prev = lang_hint
    for a, b in spans:
        probs = engine.language_probs(audio[a:b]) if len(spans) > 1 else {}
        if probs:
            best, p = max(probs.items(), key=lambda x: x[1])
            lang = best if (prev is None or p >= SWITCH_P or best == prev) else prev
        else:
            lang = prev
        langs.append(lang)
        prev = lang or prev
    if len(spans) == 1:
        langs = [engine.pick_language(audio, prior=lang_hint)]
    # neighbouring phrases in the same language are decoded together
    groups: list[tuple[str | None, int, int]] = []
    for (a, b), lang in zip(spans, langs, strict=True):
        if groups and groups[-1][0] == lang:
            groups[-1] = (lang, groups[-1][1], b)
        else:
            groups.append((lang, a, b))
    results = []
    for lang, a, b in groups:
        prompt = prompts.get(lang or "")
        r = engine.decode(audio[a:b], lang, hotwords, prompt=prompt, beam_size=beam_size)
        if _echoes_prompt(r.text, prompt, hotwords):
            r = SttResult(text="", lang=r.lang, confidence=r.confidence, no_speech_prob=r.no_speech_prob)
        results.append(r)
    main = max(zip(results, groups, strict=True), key=lambda x: x[1][2] - x[1][1])[0]
    nsp = [r.no_speech_prob for r in results if r.no_speech_prob is not None]
    lp = [r.confidence for r in results if r.confidence is not None]
    return SttResult(text=_join([r.text for r in results]), lang=main.lang,
                     confidence=float(np.mean(lp)) if lp else None,
                     no_speech_prob=min(nsp) if nsp else None)
