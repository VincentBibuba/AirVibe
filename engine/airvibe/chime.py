"""The ask sound: a short sound, not speech, when a chat, bot or session starts waiting on the user while
"播报" is off.

With "播报" on, the question itself is read aloud, so no sound. Off, the overlay's ❓ notice used to be the only
sign. :class:`airvibe.talk.Talk` plays the sound on its one voice queue (never over a line being read) at most once
per burst (``GAP_S``), not while ``Talk.in_call()``; this module makes the samples: a file (``[vibe] ask_sound``, .wav,
.mp3, .flac or .ogg, anything libsndfile reads) or the built-in two-note sound generated here (no third-party
audio in the repository). Its volume is not in the samples: the voice applies it while it plays
(:class:`airvibe.talk.Volumes`).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

GAP_S = 10.0  # asks that come within this long of the last sound are one burst: no second sound
MAX_S = 4.0  # a longer file is cut (with a short fade), so a wrong file never plays a whole song


def builtin(rate: int) -> np.ndarray:
    """Two soft notes going up (A5, D6), 0.36 s, peak 0.5: neutral, short, unlike any voice."""
    out = []
    for f, dur in ((880.0, 0.15), (1174.66, 0.21)):
        t = np.arange(int(rate * dur)) / rate
        env = np.minimum(1.0, t / 0.006) * np.exp(-t / 0.075)  # 6 ms attack, bell-like decay
        tone = np.sin(2 * np.pi * f * t) + 0.18 * np.sin(2 * np.pi * 2 * f * t)
        out.append(env * tone)
    x = np.concatenate(out)
    return (0.5 * x / np.max(np.abs(x))).astype(np.float32)


def load(path: str | os.PathLike, rate: int) -> np.ndarray:
    """A sound file as float32 mono at ``rate``, at most ``MAX_S`` long. ValueError (readable) when it cannot be
    used: missing, not audio, empty."""
    p = Path(str(path).strip().strip('"'))
    if not p.is_file():
        raise ValueError(f"no such file: {p}")
    import soundfile as sf

    try:
        x, sr = sf.read(str(p), dtype="float32", always_2d=True)
    except Exception as exc:  # noqa: BLE001 - libsndfile's errors are many; say which file
        raise ValueError(f"cannot read {p.name}: {exc}") from None
    x = x.mean(axis=1)
    if not x.size or sr <= 0:
        raise ValueError(f"{p.name} has no sound")
    if sr != rate:
        import soxr

        x = soxr.resample(x, sr, rate)
    if x.size > rate * MAX_S:
        x = x[: int(rate * MAX_S)].copy()
        fade = int(rate * 0.05)
        x[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
    return np.asarray(x, dtype=np.float32)


def samples(path: str, rate: int) -> np.ndarray:
    """What is played: the file, or the built-in sound for "". ValueError when the file cannot be used."""
    return load(path, rate) if str(path or "").strip() else builtin(rate)


class AskSound:
    """The configured sound, read when asked for (the settings window changes it at once), decoded once per
    (path, file time). A file that cannot be used falls back to the built-in sound (logged once)."""

    def __init__(self, setting: Callable[[], str], rate: int) -> None:
        self.setting = setting  # -> ask_sound as configured now
        self.rate = rate
        self._key: tuple | None = None
        self._x = np.zeros(0, dtype=np.float32)

    def __call__(self) -> np.ndarray:
        path = str(self.setting() or "").strip()
        try:
            mtime = os.path.getmtime(path.strip('"')) if path else 0.0
        except OSError:
            mtime = -1.0
        key = (path, mtime)
        if key != self._key:
            try:
                self._x = samples(path, self.rate)
            except ValueError as exc:
                log.warning("ask sound %s: %s; the built-in sound plays instead", path, exc)
                self._x = samples("", self.rate)
            self._key = key
        return self._x
