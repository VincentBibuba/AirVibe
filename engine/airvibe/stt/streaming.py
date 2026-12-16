"""Partial text while the user is still dictating, for the overlay.

None of AirVibe's engines, as AirVibe loads them, has a streaming API: Qwen3-ASR streams only on its vLLM
backend (AirVibe runs it on transformers), and Fun-ASR-Nano and Whisper decode whole segments. An engine that
offers ``stream_open(hotwords)`` (an object whose ``feed(audio)`` returns the text so far) is fed directly;
every other one gets chunked re-decoding:

- Silero VAD runs on the audio as it arrives and cuts it into phrases exactly as
  :func:`airvibe.stt.utterance.split_phrases` will cut the whole recording (same frames from the start, same
  rule), so a phrase that has ended is decoded once and kept;
- the phrase being spoken (at most the last ``max_tail_s``) is decoded again every ``every_s``.

The final text is still made from the whole recording on release, the same way as before, so partials
never change what is typed. The final waits for at most one partial decode that is already running, and
gets back part of it: the language check of each finished phrase is done while the user talks and reused
(:class:`CachingEngine`), which is what the final pass would otherwise spend on it.

The worker runs in its own thread; it hands each new partial to ``post``, which must put it on the event
loop (``loop.call_soon_threadsafe``), never emit from the thread.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections.abc import Callable

import numpy as np

from .base import SAMPLE_RATE
from .hallucination import is_hallucination
from .utterance import _join, spans_from_speech
from .vad import FRAME

log = logging.getLogger(__name__)


def _key(audio: np.ndarray) -> bytes:
    return hashlib.blake2b(np.ascontiguousarray(audio, dtype=np.float32).tobytes(), digest_size=16).digest()


class CachingEngine:
    """An engine whose language check is remembered per piece of audio (the same samples give the same
    answer), so phrases checked during dictation are not checked again for the final text."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self._lp: dict[bytes, dict[str, float]] = {}
        self.hits = 0

    def language_probs(self, audio: np.ndarray) -> dict[str, float]:
        k = _key(audio)
        if k in self._lp:
            self.hits += 1
            return dict(self._lp[k])
        probs = self._inner.language_probs(audio)
        self._lp[k] = dict(probs)
        return probs

    def __getattr__(self, attr):  # decode, transcribe, pick_language, name, ...
        if attr.startswith("_"):
            raise AttributeError(attr)
        return getattr(self._inner, attr)


class PartialTranscriber:
    def __init__(self, get_engine: Callable[[], object], post: Callable[[str], None], hotwords: list[str] | None = None,
                 fix: Callable[[str], str] | None = None, every_s: float = 0.7, max_tail_s: float = 8.0,
                 vad=None) -> None:
        self._get_engine = get_engine  # may block while the model loads (called in the worker thread)
        self.post = post
        self.hotwords = list(hotwords or [])
        self.fix = fix or (lambda s: s)  # the user's corrections
        self.every_s = every_s
        self.max_tail_s = max_tail_s
        self._vad = vad
        self._chunks: list[np.ndarray] = []
        self._size = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._speech: list[bool] = []
        self._scanned = 0  # samples already given to the VAD
        self._phrases: dict[tuple[int, int], str] = {}  # finished phrase -> its text
        self._native = None
        self._fed = 0  # samples given to a native stream
        self.engine = None  # a CachingEngine once the worker has the model; the final pass reuses it
        self.text = ""
        self.decodes = 0
        self.busy_since: float | None = None

    # ---- recording thread -------------------------------------------------------------------
    def feed(self, chunk: np.ndarray) -> None:
        with self._lock:
            self._chunks.append(np.asarray(chunk, dtype=np.float32))
            self._size += chunk.size

    def _audio(self) -> np.ndarray:
        with self._lock:
            if len(self._chunks) > 1:
                self._chunks = [np.concatenate(self._chunks)]
            return self._chunks[0] if self._chunks else np.zeros(0, dtype=np.float32)

    # ---- control (event loop) -----------------------------------------------------------------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="dictate-partial", daemon=True)
        self._thread.start()

    def stop(self) -> float:
        """Stop and wait for a decode still running; the milliseconds waited (blocking: call in a thread)."""
        t = time.perf_counter()
        self._stop.set()
        if self._thread:
            self._thread.join()
        return (time.perf_counter() - t) * 1000

    # ---- worker thread ------------------------------------------------------------------------
    def _run(self) -> None:
        last = 0
        try:
            while not self._stop.wait(self.every_s):
                if self.engine is None:
                    self.engine = CachingEngine(self._get_engine())
                    opener = getattr(self.engine, "stream_open", None)
                    self._native = opener(self.hotwords) if callable(opener) else None
                audio = self._audio()
                if audio.size - last < SAMPLE_RATE // 4:  # under a quarter second new: nothing to redo
                    continue
                last = audio.size
                text = self._native_step(audio) if self._native is not None else self._step(audio)
                if text is not None and text != self.text and not self._stop.is_set():
                    self.text = text
                    self.post(text)
        except Exception:
            log.warning("partial dictation transcript stopped", exc_info=True)

    def _native_step(self, audio: np.ndarray) -> str | None:
        new, self._fed = audio[self._fed:], audio.size
        return self.fix(self._native.feed(new) or "")

    def _decode(self, audio: np.ndarray) -> str:
        self.busy_since = time.perf_counter()
        try:
            r = self.engine.transcribe(audio, hotwords=self.hotwords)
        finally:
            self.busy_since = None
            self.decodes += 1
        if not r.text.strip() or is_hallucination(r.text, r.no_speech_prob, r.confidence):
            return ""
        return self.fix(r.text)

    def _scan(self, audio: np.ndarray) -> None:
        if self._vad is None:
            from .vad import SileroVad

            self._vad = SileroVad()
            self._vad.reset()
        while self._scanned + FRAME <= audio.size:
            self._speech.append(self._vad(audio[self._scanned:self._scanned + FRAME]) >= 0.5)
            self._scanned += FRAME

    def _has_speech(self, a: int, b: int) -> bool:
        return any(self._speech[a // FRAME:max(a // FRAME + 1, b // FRAME)])

    def _step(self, audio: np.ndarray) -> str | None:
        self._scan(audio)
        if not any(self._speech):
            return None
        spans = spans_from_speech(self._speech, audio.size)
        done = spans[:-1]
        for a, b in done:  # a phrase that ended: once
            if (a, b) not in self._phrases:
                if self._stop.is_set():
                    return None
                self._phrases[(a, b)] = self._decode(audio[a:b]) if self._has_speech(a, b) else ""
        a = max(spans[-1][0], audio.size - int(self.max_tail_s * SAMPLE_RATE))
        if self._stop.is_set():
            return None
        tail = self._decode(audio[a:]) if self._has_speech(a, audio.size) else ""
        # the final pass checks the language of every phrase when there are several: do it now for the
        # phrases that can no longer change (all but the last two), one per round
        if len(spans) >= 3 and hasattr(self.engine, "decode"):
            for a, b in spans[:-2]:
                if self._stop.is_set():
                    break
                if _key(audio[a:b]) not in self.engine._lp:
                    self.engine.language_probs(audio[a:b])
                    break
        return _join([self._phrases[s] for s in done] + [tail])
