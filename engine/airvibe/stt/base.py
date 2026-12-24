"""Speech-to-text engine interface shared by local and cloud engines."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

import numpy as np

SAMPLE_RATE = 16000
SUPPORTED_LANGS = ("zh", "ja", "en")

_KANA = re.compile(r"[\u3040-\u30ff]")
_CJK = re.compile(r"[\u3400-\u9fff]")
_LATIN = re.compile(r"[A-Za-z]")


def guess_lang(text: str) -> str:
    """The language of a transcript by its script: any kana -> ja, other CJK -> zh, Latin -> en."""
    if _KANA.search(text):
        return "ja"
    if _CJK.search(text):
        return "zh"
    return "en" if _LATIN.search(text) else ""


@dataclass
class SttResult:
    text: str
    lang: str = ""  # ISO 639-1 when the engine reports it
    confidence: float | None = None  # engine-specific, higher is better
    no_speech_prob: float | None = None


class SttEngine(Protocol):
    name: str

    def transcribe(self, audio: np.ndarray, lang_hint: str | None = None, hotwords: list[str] | None = None,
                   context: dict[str, str] | None = None) -> SttResult:
        """Transcribe one speech segment (mono float32, 16 kHz).

        ``lang_hint`` is the speaker's previous language (a prior, not an order); ``context`` maps a
        language to the speaker's recent text in it, for engines that accept a prompt. Only text in the
        language chosen for this chunk is used: a prompt in another language pulls the output into it. An
        engine that uses it says so with ``uses_context = True``: it may read that text back.
        """
        ...
