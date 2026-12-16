from typing import ClassVar

import numpy as np

from airvibe.stt.base import SttResult
from airvibe.stt.utterance import split_phrases, transcribe_utterance
from airvibe.stt.vad import SR
from airvibe.vibe import VibeStt, apply_corrections


class EnergyVad:
    """Stand-in for Silero: loud frames are speech."""

    def reset(self):
        pass

    def __call__(self, frame):
        return 0.9 if float(np.abs(frame).mean()) > 0.05 else 0.0


def _audio(pattern):
    """pattern: list of (seconds, value); value 0 is silence. Values tag the 'language' of a stretch."""
    return np.concatenate([np.full(int(s * SR), v, dtype=np.float32) for s, v in pattern])


class FakeEngine:
    """Language of a stretch = its sample value (0.2 en, 0.3 zh, 0.4 ja); decode returns the language."""

    LANGS: ClassVar = {0.2: "en", 0.3: "zh", 0.4: "ja"}
    TEXT: ClassVar = {"en": "Check the logs.", "zh": "然后告诉我。", "ja": "お願いします。"}

    def __init__(self, echo=None):
        self.calls = []
        self.echo = echo

    def _lang(self, audio):
        loud = audio[np.abs(audio) > 0.05]
        return self.LANGS[round(float(np.median(loud)), 1)] if loud.size else None

    def language_probs(self, audio):
        lang = self._lang(audio)
        return {lang: 0.9} if lang else {}

    def pick_language(self, audio, prior=None):
        return self._lang(audio) or prior

    def decode(self, audio, lang, hotwords=None, prompt=None, beam_size=None):
        self.calls.append((lang, round(audio.size / SR, 2), prompt))
        return SttResult(text=self.echo if self.echo is not None else self.TEXT[lang], lang=lang,
                         confidence=-0.2, no_speech_prob=0.01)


def test_split_cuts_in_pauses_and_covers_everything():
    a = _audio([(0.2, 0), (1.5, 0.3), (0.5, 0), (1.5, 0.2), (0.3, 0)])
    spans = split_phrases(a, EnergyVad())
    assert len(spans) == 2
    assert spans[0][0] == 0 and spans[-1][1] == a.size
    assert abs(spans[0][1] / SR - 1.95) < 0.1  # middle of the 0.5 s pause


def test_short_phrase_joins_neighbour():
    a = _audio([(1.5, 0.3), (0.5, 0), (0.4, 0.3), (0.5, 0), (1.5, 0.3)])
    assert len(split_phrases(a, EnergyVad())) == 2


def test_language_switch_is_decoded_per_language():
    eng = FakeEngine()
    a = _audio([(1.5, 0.2), (0.5, 0), (2.0, 0.3)])
    r = transcribe_utterance(eng, a, vad=EnergyVad())
    assert [c[0] for c in eng.calls] == ["en", "zh"]
    assert r.text == "Check the logs. 然后告诉我。"
    assert r.lang == "zh"  # the longer part
    assert eng.calls[0][2] and "Claude Code" in eng.calls[0][2]  # default style prompt in that language


def test_same_language_phrases_are_decoded_together():
    eng = FakeEngine()
    a = _audio([(1.5, 0.3), (0.5, 0), (1.5, 0.3), (0.5, 0), (1.5, 0.4)])
    transcribe_utterance(eng, a, vad=EnergyVad())
    assert [c[0] for c in eng.calls] == ["zh", "ja"]


def test_prompt_echo_is_dropped():
    eng = FakeEngine(echo="好的。我用语音跟Claude Code说话")
    r = transcribe_utterance(eng, _audio([(2.0, 0.3)]), vad=EnergyVad())
    assert r.text == ""


def test_engine_without_decode_is_called_once():
    class Plain:
        def transcribe(self, audio, lang_hint=None, hotwords=None, context=None):
            return SttResult(text="ok", lang="zh")

    assert transcribe_utterance(Plain(), _audio([(1.0, 0.3)])).text == "ok"


def test_corrections():
    c = {"绘画": "会话", "camp": "AirVibe", "外扣定": "vibe coding"}
    assert apply_corrections("我在用Camp的外扣定模式开一个新的绘画", c) == "我在用AirVibe的vibe coding模式开一个新的会话"
    assert apply_corrections("campaign", c) == "campaign"  # whole words only for Latin keys


def test_vibe_stt_from_config_ignores_unknown_keys():
    s = VibeStt.from_config({"hotwords": ["AirVibe"], "workdir": "C:/x", "keep_audio": True})
    assert s.hotwords == ["AirVibe"] and s.keep_audio and s.beam_size == 5
