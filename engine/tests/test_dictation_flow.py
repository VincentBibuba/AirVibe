"""One dictation end to end with fakes for the mic, the speech model, UI Automation and the fast model:
partial text, polish, selected text + voice = rewrite, Escape, learning (airvibe.dictation)."""

import asyncio
import threading
import time

import numpy as np
import pytest

from airvibe.dictation import CorrectionWatcher, Dictation
from airvibe.focus_context import FieldText, FocusContext
from airvibe.llm.providers import ScriptedProvider
from airvibe.llm.router import CostMeter, Router, Target
from airvibe.rewrite import build_prompt, reason_not_to_rewrite, rewrite
from airvibe.stt.base import SttResult
from airvibe.stt.streaming import CachingEngine, PartialTranscriber
from airvibe.stt.utterance import transcribe_utterance
from airvibe.vibe import VibeStt
from airvibe.vocab import Vocabulary

SR = 16000


class EnergyVad:
    def reset(self):
        pass

    def __call__(self, frame):
        return 0.9 if float(np.abs(frame).mean()) > 0.05 else 0.0


async def until(cond, limit_s=30.0):
    """Wait until ``cond()`` holds; at the limit the assert that follows says what is missing."""
    end = time.monotonic() + limit_s
    while not cond() and time.monotonic() < end:
        await asyncio.sleep(0.01)


def _audio(pattern):
    return np.concatenate([np.full(int(s * SR), v, dtype=np.float32) for s, v in pattern])


class FakeEngine:
    """Language of a stretch = its sample value; each decode takes ``delay`` seconds (a GPU)."""

    LANGS = {0.2: "en", 0.3: "zh"}  # noqa: RUF012
    TEXT = {"en": "Check the logs.", "zh": "然后告诉我。"}  # noqa: RUF012

    def __init__(self, delay=0.0):
        self.delay = delay
        self.lp_calls = 0
        self.decodes = 0
        self.lock = threading.Lock()
        self.overlap = False

    def _lang(self, audio):
        loud = audio[np.abs(audio) > 0.05]
        return self.LANGS.get(round(float(np.median(loud)), 1)) if loud.size else None

    def _busy(self):
        if not self.lock.acquire(blocking=False):
            self.overlap = True  # two decodes at once on one model
            self.lock.acquire()
        try:
            time.sleep(self.delay)
        finally:
            self.lock.release()

    def language_probs(self, audio):
        self.lp_calls += 1
        self._busy()
        lang = self._lang(audio)
        return {lang: 0.9} if lang else {}

    def pick_language(self, audio, prior=None):
        return self._lang(audio) or prior

    def decode(self, audio, lang, hotwords=None, prompt=None, beam_size=None):
        self.decodes += 1
        self._busy()
        langs = []
        for v in (0.2, 0.3):
            if np.any(np.isclose(audio, v)):
                langs.append(self.LANGS[v])
        return SttResult(text=" ".join(self.TEXT[x] for x in langs), lang=lang or "", confidence=-0.2,
                         no_speech_prob=0.01)

    def transcribe(self, audio, lang_hint=None, hotwords=None, context=None):
        return self.decode(audio, self._lang(audio), hotwords)


class FakePtt:
    """Plays ``audio`` in 0.1 s chunks in real time / ``speed``, like the mic while the key is held."""

    def __init__(self, audio, speed=4.0, discard=False):
        self.audio = audio
        self.speed = speed
        self.discarded = discard
        self.on_audio = None
        self.active = False
        self.released = False

    def record(self):
        self.active = True
        step = SR // 10
        for i in range(0, self.audio.size, step):
            if self.on_audio:
                self.on_audio(self.audio[i:i + step])
            time.sleep(0.1 / self.speed)
        self.active = False
        self.released = True
        return self.audio

    def stop(self):
        pass


def router(*replies, delay=0.0):
    prov = ScriptedProvider(list(replies), first_token_delay=delay)
    return Router({"fast": [Target(prov, "f")]}, CostMeter()), prov


def final(eng, audio):
    return transcribe_utterance(eng, audio, vad=EnergyVad()).text


class Rig:
    """``escape``: when Escape is pressed: "hear" (the speech model works), "model" (the fast model has the request and
    would answer a minute later), "typed" (the text is in), another word where a test presses it itself, None: not watched."""

    def __init__(self, audio, ctx=None, replies=(), stt=None, engine=None, raw=False, after=None, escape=None,
                 watcher=None, speed=4.0):
        self.events, self.threads, self.typed = [], [], []
        self.engine = engine or FakeEngine()
        self.ctx = ctx or FocusContext(app="Code", window="a.md", control="edit")
        self.after = after  # what capture() reads after the model answered (the selection may have changed)
        self.captures = 0
        r, self.prov = router(*replies, delay=60.0 if escape == "model" else 0.0)
        self.escape = escape
        self.watching = None  # what Escape calls while it is watched
        self.armed: list[bool] = []  # each time Escape began to be watched: had the key been released?
        answer = self.prov.stream

        def stream(*a):
            self.press("model")
            return answer(*a)

        self.prov.stream = stream

        def hear(eng, a):
            self.press("hear")
            return final(eng, a)

        self.d = Dictation(stt=stt or VibeStt(dictate_stream=False, dictate_learn=False), ptt=FakePtt(audio, speed=speed),
                           emit=self.emit, get_engine=lambda: self.engine, transcribe=hear, router_get=lambda: r,
                           raw=raw, typer=self.type, capture=self.capture, watcher=watcher,
                           arm_cancel=self.arm if escape is not None else None)

    def emit(self, ev):
        self.threads.append(threading.current_thread() is threading.main_thread())
        self.events.append(ev)

    def type(self, text):
        self.typed.append(text)
        self.press("typed")
        return True

    def capture(self):
        self.captures += 1
        return self.ctx if self.captures == 1 or self.after is None else self.after

    def arm(self, callback):
        self.armed.append(self.d.ptt.released)
        self.watching = callback

        def disarm():
            self.watching = None

        return disarm

    def press(self, when):
        """Escape, if this is the moment for it; lost when nothing watches it."""
        if when == self.escape and self.watching:
            self.watching()

    def of(self, kind):
        return [e for e in self.events if e["type"] == kind]


SPEECH = _audio([(0.2, 0), (1.5, 0.3), (0.2, 0)])


async def test_dictation_is_polished_and_typed_and_every_event_is_on_the_loop():
    rig = Rig(SPEECH, replies=["然后告诉我"])
    await rig.d.run()
    assert rig.typed == ["然后告诉我"]
    done = rig.of("vibe_dictated")[0]
    assert done["raw"] == "然后告诉我。" and done["polished"] and done["ok"]
    assert all(rig.threads)
    assert "<transcript>\n然后告诉我。" in rig.prov.requests[0].messages[0]["content"]


async def test_selected_text_and_voice_is_a_rewrite_that_replaces_the_selection():
    ctx = FocusContext(app="Feishu", window="项目群", control="edit", selected="明天开会", before="大家：")
    rig = Rig(SPEECH, ctx=ctx, replies=["明天上午十点在三楼开会，请大家准时参加。"])
    await rig.d.run()
    assert rig.typed == ["明天上午十点在三楼开会，请大家准时参加。"]
    ev = rig.of("vibe_dictated")[0]
    assert ev["rewrite"] and ev["ok"] and ev["raw"] == "然后告诉我。"
    prompt = rig.prov.requests[0].messages[0]["content"]
    assert "<selected>\n明天开会\n</selected>" in prompt and "<instruction>\n然后告诉我。" in prompt
    assert any(e.get("rewrite") for e in rig.of("vibe_state"))


async def test_a_failed_rewrite_or_a_changed_selection_types_nothing():
    ctx = FocusContext(app="Code", control="edit", selected="old text")
    rig = Rig(SPEECH, ctx=ctx, replies=["x" * 5000])  # far longer than the selection: an answer, not an edit
    await rig.d.run()
    assert rig.typed == [] and rig.of("vibe_dictated")[0]["reason"] == "rewrite failed"
    rig = Rig(SPEECH, ctx=ctx, replies=["new text"], after=FocusContext(app="Code", selected="other"))
    await rig.d.run()
    assert rig.typed == [] and rig.of("vibe_dictated")[0]["reason"] == "selection changed"
    assert rig.of("vibe_dictated")[0]["text"] == "new text"  # shown, so it is not lost


async def test_no_rewrite_from_the_raw_key_in_a_terminal_or_read_only_field():
    sel = {"control": "edit", "selected": "ls -la"}
    assert reason_not_to_rewrite(FocusContext(app="WindowsTerminal", **sel)) == "terminal"
    assert reason_not_to_rewrite(FocusContext(app="chrome", read_only=True, **sel)) == "read-only field"
    assert reason_not_to_rewrite(FocusContext(app="Code", selected_cut=True, **sel)) == "selection too long"
    assert reason_not_to_rewrite(FocusContext(app="Code", control="edit")) == "no selection"
    assert reason_not_to_rewrite(FocusContext(app="Code", **sel)) == ""
    rig = Rig(SPEECH, ctx=FocusContext(app="Code", **sel), raw=True)
    await rig.d.run()
    assert rig.typed == ["然后告诉我。"] and not rig.prov.requests  # the raw key types what was heard
    rig = Rig(SPEECH, ctx=FocusContext(app="Code", **sel), replies=["然后告诉我"],
              stt=VibeStt(dictate_rewrite=False, dictate_stream=False, dictate_learn=False))
    await rig.d.run()
    assert rig.typed == ["然后告诉我"] and "<instruction>" not in rig.prov.requests[0].messages[0]["content"]


async def test_escape_cancels_before_anything_is_typed():
    rig = Rig(SPEECH, replies=["然后告诉我"], escape="model")
    await rig.d.run()
    assert rig.typed == [] and rig.of("vibe_dictated")[0]["cancelled"]
    ctx = FocusContext(app="Code", control="edit", selected="hello")
    rig = Rig(SPEECH, ctx=ctx, replies=["Hello!"], escape="model")
    await rig.d.run()
    assert rig.typed == [] and rig.of("vibe_dictated")[0] == {
        "type": "vibe_dictated", "text": "然后告诉我。", "raw": "然后告诉我。", "ok": False, "cancelled": True, "rewrite": True}
    # Escape that comes after typing changes nothing
    rig = Rig(SPEECH, replies=["然后告诉我"], escape="typed")
    await rig.d.run()
    assert rig.typed == ["然后告诉我"] and rig.of("vibe_dictated")[0]["ok"]


async def test_escape_while_the_selection_is_read_again_before_a_rewrite_is_typed_cancels():
    """The model has answered and the field is read once more (up to 0.8 s); Escape in that time was ignored."""
    rig = Rig(SPEECH, ctx=FocusContext(app="Code", control="edit", selected="hello"), replies=["Hello!"],
              escape="read")
    read = rig.d.capture

    def capture():  # in its own thread, as the key hook is
        if rig.captures == 1:  # the second reading: pressed before it is done
            rig.press("read")
        return read()

    rig.d.capture = capture
    await rig.d.run()
    assert rig.captures == 2 and rig.typed == []
    assert rig.of("vibe_dictated") == [{"type": "vibe_dictated", "text": "然后告诉我。", "raw": "然后告诉我。",
                                        "ok": False, "cancelled": True, "rewrite": True}]


async def test_escape_while_the_speech_model_works_cancels_when_the_text_is_there():
    # Escape 0.5 s after the release, still transcribing, was ignored and the text was typed
    rig = Rig(SPEECH, replies=["然后告诉我"], escape="hear")
    await rig.d.run()
    assert rig.typed == [] and not rig.prov.requests  # no clean-up was even asked for
    assert rig.of("vibe_dictated") == [{"type": "vibe_dictated", "text": "然后告诉我。", "raw": "然后告诉我。",
                                        "ok": False, "cancelled": True}]
    assert len(rig.armed) == 1 and rig.events[-1] == {"type": "vibe_state", "state": "idle"}
    # verbatim (no clean-up at all) and a rewrite of a selection are cancelled the same way
    rig = Rig(SPEECH, raw=True, escape="hear")
    await rig.d.run()
    assert rig.typed == [] and rig.of("vibe_dictated")[0]["cancelled"]
    rig = Rig(SPEECH, ctx=FocusContext(app="Code", control="edit", selected="hello"), replies=["Hello!"],
              escape="hear")
    await rig.d.run()
    assert rig.typed == [] and not rig.prov.requests and rig.of("vibe_dictated")[0]["rewrite"] is True
    # Escape is watched only after the release, not while the key is held
    rig = Rig(SPEECH, replies=["然后告诉我"], escape="never")
    await rig.d.run()
    assert rig.typed == ["然后告诉我"] and rig.armed == [True]


async def test_a_too_short_or_discarded_recording_types_nothing():
    rig = Rig(_audio([(0.2, 0.3)]))
    await rig.d.run()
    assert rig.typed == [] and rig.events[-1]["type"] == "vibe_state"


async def test_partial_text_while_talking_and_the_same_final_text(monkeypatch):
    from airvibe.stt import vad

    monkeypatch.setattr(vad, "SileroVad", EnergyVad)
    audio = _audio([(0.2, 0), (1.5, 0.2), (0.5, 0), (1.5, 0.3), (0.5, 0), (1.5, 0.2), (0.3, 0)])
    eng = FakeEngine(delay=0.02)
    stt = VibeStt(dictate_stream=True, dictate_stream_every_s=0.1, dictate_learn=False, dictate_polish=False,
                  dictate_rewrite=False)
    rig = Rig(audio, stt=stt, engine=eng)
    await rig.d.run()
    partials = [e["text"] for e in rig.of("vibe_partial")]
    assert partials and partials[0] != partials[-1]  # it grew while the user talked
    assert "Check the logs." in partials[0]
    assert rig.typed == ["Check the logs. 然后告诉我。 Check the logs."]  # what the whole recording says
    assert all(rig.threads)  # partials came back through the event loop
    assert not eng.overlap  # the final never ran while a partial decode was running
    assert rig.d.timings["partial_wait_ms"] < 500


def test_partial_transcriber_decodes_finished_phrases_once_and_the_final_reuses_its_language_checks():
    audio = _audio([(0.2, 0), (1.5, 0.2), (0.5, 0), (1.5, 0.3), (0.5, 0), (1.5, 0.2), (0.5, 0), (1.5, 0.3)])
    eng = FakeEngine()
    posted = []
    pt = PartialTranscriber(lambda: eng, posted.append, every_s=10, vad=EnergyVad())
    pt.engine = CachingEngine(eng)
    step = SR // 2
    for i in range(step, audio.size + step, step):  # the worker's rounds, by hand
        pt._step(audio[:i])
    assert len(pt._phrases) == 3  # three phrases ended; the last is still "being spoken"
    lp_before = eng.lp_calls
    r = transcribe_utterance(pt.engine, audio, vad=EnergyVad())
    assert r.text == "Check the logs. 然后告诉我。 Check the logs. 然后告诉我。"
    assert pt.engine.hits >= 1 and eng.lp_calls - lp_before < 4  # checks done while talking were reused


async def test_partial_transcriber_uses_a_native_stream_when_the_engine_has_one():
    class Stream:
        def __init__(self):
            self.fed = 0

        def feed(self, audio):
            self.fed += audio.size
            return f"{self.fed // SR} s"

    class Native(FakeEngine):
        def stream_open(self, hotwords):
            self.hot = hotwords
            return Stream()

    eng = Native()
    posted = []
    pt = PartialTranscriber(lambda: eng, posted.append, hotwords=["AirVibe"], every_s=0.02)
    pt.start()
    for n in (1, 2):
        pt.feed(np.zeros(SR, dtype=np.float32))
        await until(lambda n=n: len(posted) >= n)
    pt.stop()
    assert posted == ["1 s", "2 s"] and eng.hot == ["AirVibe"] and eng.decodes == 0


async def test_after_typing_the_field_is_read_again_and_the_correction_is_proposed(tmp_path):
    vocab = Vocabulary(tmp_path / "vocabulary.json", repeat=1)
    seen = []
    w = CorrectionWatcher(vocab, seen.append, delay_s=0.05,
                          read_field=lambda: FieldText(app="Code", text="Todo: Check the Logz. Thanks"))
    stt = VibeStt(dictate_stream=False, dictate_polish=False, dictate_rewrite=False, dictate_learn=True)
    ctx = FocusContext(app="Code", control="edit", before="Todo: ", after=" Thanks")
    rig = Rig(_audio([(0.2, 0), (1.5, 0.2), (0.2, 0)]), ctx=ctx, stt=stt, watcher=w)
    await rig.d.run()
    await until(lambda: seen)
    assert rig.typed == ["Check the logs."]
    assert seen and (seen[0]["wrong"], seen[0]["right"], seen[0]["learned"]) == ("logs", "Logz", True)
    assert vocab.corrections() == {"logs": "Logz"}  # it was in what the model heard
    assert all(rig.threads)


async def test_verbatim_types_what_was_heard_with_corrections_and_still_learns(tmp_path):
    """"原样输入" (raw): no polish and no rewrite even with polish and rewrite on; corrections apply (they
    are part of recognition); the field is still read again to learn the words the speech model got wrong."""
    vocab = Vocabulary(tmp_path / "vocabulary.json", repeat=1)
    seen = []
    w = CorrectionWatcher(vocab, seen.append, delay_s=0.05,
                          read_field=lambda: FieldText(app="Code", text="Todo: Check the Logz. Thanks"))
    stt = VibeStt(dictate_stream=False, dictate_polish=True, dictate_rewrite=True, dictate_learn=True)
    ctx = FocusContext(app="Code", control="edit", before="Todo: ", after=" Thanks", selected="old")
    rig = Rig(_audio([(0.2, 0), (1.5, 0.2), (0.2, 0)]), ctx=ctx, stt=stt, watcher=w, raw=True,
              replies=["polished"])
    await rig.d.run()
    await until(lambda: seen)
    assert rig.typed == ["Check the logs."] and not rig.prov.requests
    assert any(e.get("verbatim") for e in rig.of("vibe_state") if e.get("state") == "transcribing")
    done = rig.of("vibe_dictated")[0]
    assert done["text"] == done["raw"] == "Check the logs." and not done["polished"] and not done.get("rewrite")
    assert seen and (seen[0]["wrong"], seen[0]["right"]) == ("logs", "Logz")
    assert all(rig.threads)
    # corrections still apply (the server's transcribe applies them; here the fake does the same)
    from airvibe.vibe import apply_corrections

    rig = Rig(SPEECH, raw=True, stt=VibeStt(dictate_stream=False, dictate_learn=False))
    rig.d.transcribe = lambda eng, audio: apply_corrections(final(eng, audio), {"告诉": "通知"})
    await rig.d.run()
    assert rig.typed == ["然后通知我。"] and not rig.prov.requests


async def test_rewrite_prompt_and_fences():
    ctx = FocusContext(app="Code", selected="def f(): pass", before="x" * 1000)
    p = build_prompt("加个类型注解", ctx, ["AirVibe"])
    assert len(p) < 1200 and "<terms>\nAirVibe" in p
    r, _ = router("```python\ndef f() -> None: pass\n```")
    assert await rewrite(r, "加个类型注解", ctx) == "def f() -> None: pass"
    assert await rewrite(None, "x", ctx) is None
    r, _ = router("late", delay=0.5)
    assert await rewrite(r, "x", ctx, timeout_s=0.1) is None


@pytest.mark.parametrize("heard,typed,sent", [
    ("修一下登录页，发送。", "修一下登录页", True),
    ("README を直して送信して", "README を直して", True),
    ("Fix the login page, send it.", "Fix the login page", True),
    ("Write a function to send mail.", "Write a function to send mail.", False),
    ("发送", "发送", False),  # only the word: nothing to send, typed as said
])
def test_a_spoken_send_at_the_end_is_split_off(heard, typed, sent):
    from airvibe.vibe import split_send

    assert split_send(heard) == (typed, sent)


async def test_dictate_send_said_presses_enter_after_the_text():
    stt = VibeStt(dictate_stream=False, dictate_learn=False, dictate_polish=False, dictate_send="said")
    rig = Rig(SPEECH, stt=stt)
    await rig.d._dictate("跑一下测试，发送。", None, polish_on=False)
    assert rig.typed == ["跑一下测试", "\n"] and rig.of("vibe_dictated")[0]["sent"]
    rig2 = Rig(SPEECH, stt=VibeStt(dictate_stream=False, dictate_learn=False, dictate_send="off"))
    await rig2.d._dictate("跑一下测试，发送。", None, polish_on=False)
    assert rig2.typed == ["跑一下测试，发送。"] and "sent" not in rig2.of("vibe_dictated")[0]


async def test_escape_right_after_the_release_is_not_missed_while_the_partial_text_finishes(monkeypatch):
    """Escape was watched only once the partial transcriber had stopped, so one pressed 0.1 s after
    the release (while it finished its last decode) was lost and the text was typed."""
    from airvibe import dictation

    monkeypatch.setattr(dictation.PartialTranscriber, "start", lambda self: None)
    stt = VibeStt(dictate_stream=True, dictate_learn=False)
    rig = Rig(SPEECH, replies=["然后告诉我"], stt=stt, escape="partial")
    # pressed while it finishes its last decode; lost when nothing watches it yet
    monkeypatch.setattr(dictation.PartialTranscriber, "stop", lambda self: (rig.press("partial"), 400.0)[1])
    await rig.d.run()
    assert rig.typed == [] and rig.of("vibe_dictated")[0]["cancelled"]
