from types import SimpleNamespace as NS

import numpy as np
import pytest

from airvibe.stt.hallucination import is_hallucination
from airvibe.stt.sherpa import SherpaEngine, without_word_spaces
from airvibe.stt.vad import FRAME, SR, Chunker, ChunkerConfig

FPS = SR / FRAME


def _run(pattern, cfg=None):
    """pattern: list of (seconds, is_speech)."""
    ch = Chunker(cfg)
    out = []
    for secs, sp in pattern:
        for _ in range(int(secs * FPS)):
            out += ch.feed(np.full(FRAME, 0.1 if sp else 0.0, dtype=np.float32), 0.9 if sp else 0.05)
    return out + ch.flush()


def test_short_pause_cuts_chunk_long_pause_ends_turn():
    out = _run([(0.5, False), (2.0, True), (0.5, False), (1.5, True), (1.5, False)])
    speech = [c for c in out if not c.turn_end]
    turns = [c for c in out if c.turn_end]
    assert len(speech) == 2
    assert len(turns) == 1
    assert out[-1].turn_end
    assert abs(speech[0].t0 - 0.3) < 0.1  # 0.5 s silence minus 0.2 s pre-roll


def test_hesitation_inside_turn_does_not_end_turn():
    out = _run([(1.5, True), (0.6, False), (1.5, True), (0.6, False), (1.5, True), (1.2, False)])
    assert sum(c.turn_end for c in out) == 1


def test_long_monologue_is_split():
    out = _run([(20.0, True), (1.2, False)], ChunkerConfig(max_chunk_s=8.0))
    speech = [c for c in out if not c.turn_end]
    assert len(speech) == 3
    assert all(c.audio.size / SR <= 8.05 for c in speech)
    assert abs(sum(c.audio.size for c in speech) / SR - 20.2) < 0.2  # pre-roll included


def test_cough_is_dropped():
    out = _run([(1.0, False), (0.1, True), (1.5, False)])
    assert out == []


def test_hallucinations():
    assert is_hallucination("ご視聴ありがとうございました")
    assert is_hallucination("请不吝点赞 订阅 转发 打赏支持明镜与点点栏目")
    assert is_hallucination("Thank you.", no_speech_prob=0.7)
    assert not is_hallucination("Thank you.", no_speech_prob=0.05)
    assert not is_hallucination("ありがとうございます、では次の質問です")
    assert is_hallucination("はいはいはいはいはいはいはいはい")
    assert is_hallucination("   ...  ")


def test_lazy_engine_loads_in_background_and_callers_wait():
    import threading
    import time

    from airvibe.stt.lazy import LazyEngine

    gate = threading.Event()

    class Slow:
        name = "slow"
        calls = 0

        def transcribe(self, audio, **kw):
            Slow.calls += 1
            return f"t{Slow.calls}"

    def load():
        gate.wait(2)
        return Slow()

    t = time.perf_counter()
    eng = LazyEngine(load)
    # allow-wall-clock: constructing never blocks; load() holds 2 s on the gate, so a blocked one takes 2 s
    assert time.perf_counter() - t < 1.0
    assert eng.name == "loading" and not eng.ready
    gate.set()
    assert eng.transcribe(None) == "t2"  # t1 was the warm-up
    assert eng.ready and eng.name == "slow"


def test_lazy_engine_reports_load_failure():
    import pytest

    from airvibe.stt.lazy import LazyEngine

    def boom():
        raise OSError("no GPU")

    eng = LazyEngine(boom)
    with pytest.raises(RuntimeError, match="no GPU"):
        eng.transcribe(None)


def test_subtitle_credit_from_a_real_vibe_recording_is_dropped():
    from airvibe.stt.hallucination import is_hallucination

    assert is_hallucination("Closed Captions by Red Bee Media")  # what silence became on 2026-12-01
    assert not is_hallucination("帮我看一下最近有什么事情要做。")


@pytest.mark.parametrize("heard, written", [
    ("明日 の 作業 は 10 時 から 始め ます。", "明日の作業は10時から始めます。"),
    ("Claude Code の 設定 を AWS に 移す", "Claude Codeの設定をAWSに移す"),
    ("The build is green, please merge it.", "The build is green, please merge it."),
    ("帮我跑一下 pytest 然后看结果", "帮我跑一下 pytest 然后看结果"),
    ("오늘 회의는 네 시에 시작합니다", "오늘 회의는 네 시에 시작합니다"),
])
def test_japanese_from_sense_voice_has_no_spaces_between_words(heard, written):
    assert without_word_spaces(heard) == written


def test_the_engine_gives_japanese_without_those_spaces():
    engine = SherpaEngine.__new__(SherpaEngine)  # no model file
    engine.kind = "sense_voice"
    stream = NS(accept_waveform=lambda rate, audio: None, result=NS(text=" 明日 の 作業 ", lang="<|ja|>"))
    engine.rec = NS(create_stream=lambda: stream, decode_stream=lambda s: None)
    heard = engine.transcribe(np.zeros(160, np.float32))
    assert (heard.text, heard.lang) == ("明日の作業", "ja")
