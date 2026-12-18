"""Conversation mode (airvibe.talk): what is read aloud, the voices' fallback and barge-in, and the turn
reply -> speak -> (barge-in | done -> listen -> send), alone and inside VibeHub and the API."""

import asyncio
import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from airvibe import talk as talkmod
from airvibe.api.server import create_app
from airvibe.config import load_config
from airvibe.stt.base import SttResult
from airvibe.talk import (
    ON_SCREEN,
    RATE,
    QuietHours,
    Speaker,
    Talk,
    TalkSettings,
    Volumes,
    doc_lang,
    parse_talk_command,
    quiet_window,
    segments,
    speakable,
)
from airvibe.vibe import VibeSettings
from airvibe.vibe_hub import VibeHub

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]


# ---- what is read ----------------------------------------------------------------------------------------
def test_speakable_skips_code_tables_urls_and_long_paths():
    reply = r"""## 结果
测试跑完了：**56 个通过**，2 个失败。
- 失败在 `engine/tests/test_talk.py` 和 D:\Projects\demo\engine\airvibe\vibe.py
- 日志 https://github.com/x/y/actions/runs/1

```python
def f():
    return 1
```
| file | result |
|---|---|
| a.py | ok |

→ **1号**：改登录页"""
    out = speakable(reply, 300, "zh")
    assert "def f" not in out and "return" not in out  # code block
    assert "a.py" not in out and "|" not in out  # table
    assert "http" not in out and "github" not in out  # URL
    assert "Projects" not in out and "engine/tests" not in out  # long paths: only the file name is read
    assert "test_talk.py" in out and "vibe.py" in out
    assert "**" not in out and "#" not in out and "→" not in out  # Markdown marks
    assert "56 个通过" in out and "1号：改登录页" in out
    assert out.endswith(ON_SCREEN["zh"])  # something was left out: the rest is on screen


def test_speakable_caps_at_a_sentence_end_and_says_the_rest_is_on_screen():
    reply = "第一句话说完了。" * 10 + "最后一句在很后面。"
    out = speakable(reply, 50, "zh")
    assert out.endswith(ON_SCREEN["zh"])
    body = out[: -len(ON_SCREEN["zh"])]
    assert len(body) <= 50 and body.endswith("。")
    assert speakable("All tests pass.", 300, "zh") == "All tests pass."  # short and plain: as it is, nothing added
    assert speakable("```\nonly code\n```", 300) == ""  # nothing left to say: not read at all


def test_speakable_reads_a_workers_question_without_its_markup():
    out = speakable("改好了。\n[ask] 要不要合并到 main | 合并 | 先不合并", 300, "zh")
    assert "[ask]" not in out and "|" not in out
    assert "要不要合并到 main，合并，先不合并" in out


def test_each_sentence_gets_the_voice_of_its_language():
    assert doc_lang("テストを回しました。三件失敗です。") == "ja"
    assert doc_lang("测试跑完了，引用一句「テスト」。") == "zh"  # a little kana in a Chinese reply
    assert doc_lang("All green.") == "en"
    parts = segments("测试跑完了，一共五十六个，全部通过。次はテストを回します。Then I will push the branch. 好的，我等你。", "zh")
    assert [lang for lang, _ in parts] == ["zh", "ja", "en", "zh"]
    # Japanese replies use kanji too: a sentence of kanji only is read as Japanese there
    assert segments("テストを回しました。確認済み。", "zh") == [("ja", "テストを回しました。確認済み。")]
    # neighbours in one language are joined (fewer, more natural pieces); the first piece stays short
    long = segments("第一句。" + "后面的句子。" * 40, "zh")
    assert len(long[0][1]) <= 60 and all(lang == "zh" for lang, _ in long) and len(long) > 2


@pytest.mark.parametrize(("text", "on", "want"), [
    ("对话模式", False, "on"),
    ("进入对话模式", False, "on"),
    ("开启对话模式吧", False, "on"),
    ("开始对话", False, "on"),
    ("会話モード", False, "on"),
    ("会話モードにして", False, "on"),
    ("conversation mode", False, "on"),
    ("Start conversation mode.", False, "on"),
    ("退出对话模式", False, "off"),
    ("关闭对话模式", True, "off"),
    ("会話モードを終了", True, "off"),
    ("会話を終わりにして", True, "off"),
    ("end conversation", True, "off"),
    ("conversation mode off", True, "off"),
    # bare "结束对话" closes a session as before, unless conversation mode is on
    ("结束对话", False, None),
    ("结束对话", True, "off"),
    # sentences that only mention it still go to the agent
    ("对话模式的代码写好了吗", True, None),
    ("结束当前对话", True, None),
    ("帮我写一个对话模式", False, None),
    ("", False, None),
])
def test_parse_talk_command(text, on, want):
    assert parse_talk_command(text, on) == want


def test_talk_settings_from_config():
    s = TalkSettings.from_config({"talk": True, "talk_tts": "nonsense", "talk_max_chars": "5", "talk_listen_s": -1,
                                  "talk_voices": {"ja": "ja-JP-KeitaNeural"}, "workdir": "ignored"})
    assert s.talk and s.talk_tts == "edge" and s.talk_max_chars == 40 and s.talk_listen_s == 0.0
    assert s.talk_voices == {"ja": "ja-JP-KeitaNeural"}
    d = TalkSettings.from_config(None)
    assert (d.talk, d.talk_tts, d.talk_barge_voice, d.talk_listen_s, d.talk_max_chars, d.talk_rate) == (
        False, "edge", False, 8.0, 300, 1.5)
    assert TalkSettings.from_config({"talk_rate": 9}).talk_rate == 3.0 and TalkSettings.from_config({"talk_rate": "x"}).talk_rate == 1.5


# ---- voices ----------------------------------------------------------------------------------------------
class FakeVoice:
    def __init__(self, name, langs, seconds=0.2, fail=False):
        self.name, self.langs, self.seconds, self.fail = name, set(langs), seconds, fail
        self.said = []

    def has(self, lang):
        return lang in self.langs

    def synth(self, text, lang):
        if self.fail:
            raise RuntimeError("offline")
        self.said.append((lang, text))
        return np.full(int(RATE * self.seconds), 0.1, dtype=np.float32)


class FakeSink:
    def __init__(self, log, delay=0.0):
        self.log, self.delay = log, delay

    def write(self, block):
        self.log.append(block.size)
        if self.delay:
            import time

            time.sleep(self.delay)

    def close(self, drop):
        self.log.append("drop" if drop else "end")


async def test_speaker_uses_the_local_voice_and_falls_back_per_language():
    local, cloud = FakeVoice("windows", {"zh", "en"}), FakeVoice("edge", {"zh", "ja", "en"})
    log = []
    sp = Speaker([local, cloud], sink_factory=lambda: FakeSink(log))
    assert await sp.speak([("zh", "测试跑完了。"), ("ja", "次はテストです。"), ("en", "Then push.")]) is True
    assert local.said == [("zh", "测试跑完了。"), ("en", "Then push.")]
    assert cloud.said == [("ja", "次はテストです。")]  # only what no local voice reads goes online
    assert log[-1] == "end" and sum(x for x in log if isinstance(x, int)) == 3 * int(RATE * 0.2)
    assert not sp.missing


async def test_speaker_skips_a_failing_voice_and_reports_a_language_nobody_reads():
    log = []
    sp = Speaker([FakeVoice("edge", {"zh", "ja"}, fail=True), FakeVoice("windows", {"zh"})],
                 sink_factory=lambda: FakeSink(log))
    assert await sp.speak([("zh", "好的。"), ("ja", "はい。")]) is True
    assert sp.missing == {"ja"}


async def test_speaker_stops_within_a_block():
    log = []
    sp = Speaker([FakeVoice("windows", {"zh"}, seconds=5.0)], sink_factory=lambda: FakeSink(log, delay=0.01))
    task = asyncio.ensure_future(sp.speak([("zh", "很长的一段话。")]))
    await asyncio.sleep(0.15)
    sp.stop()
    assert await asyncio.wait_for(task, 2) is False
    played = sum(x for x in log if isinstance(x, int))
    assert 0 < played < RATE * 1.0 and log[-1] == "drop"  # stopped early; the buffer is dropped, not played out


# ---- the turn --------------------------------------------------------------------------------------------
class FakeSpeaker:
    """Plays for ``seconds`` (or until stopped)."""

    def __init__(self, seconds=0.05):
        self.seconds = seconds
        self.spoken = []
        self.missing = set()
        self.playing = False
        self.last_played = 0.0
        self._stop = asyncio.Event()

    def stop(self):
        self._stop.set()

    def prefetch(self, parts):
        pass

    async def speak(self, parts):
        self._stop.clear()
        self.spoken.append(" ".join(t for _, t in parts))
        self.playing = True
        try:
            await asyncio.wait_for(self._stop.wait(), self.seconds)
            return False
        except TimeoutError:
            return True
        finally:
            self.playing = False


class FakeListener:
    """Hears ``answers`` in turn ("" = silence); ``speak_after``: with on_speech, the user starts talking then."""

    def __init__(self, answers=(), speak_after=None):
        self.answers = list(answers)
        self.calls = []
        self.cancelled = 0
        self.expired = []
        self.speak_after = speak_after
        self._cancel = asyncio.Event()

    async def hear(self, timeout_s, on_speech=None):
        self.calls.append((timeout_s, on_speech is not None))
        if self._cancel.is_set():  # cancelled before it started (the Listener contract)
            self._cancel.clear()
            return ""
        if on_speech is not None and self.speak_after is not None:
            await asyncio.sleep(self.speak_after)
            on_speech()
        try:
            await asyncio.wait_for(self._cancel.wait(), 0.02)
            self._cancel.clear()
            return ""
        except TimeoutError:
            return self.answers.pop(0) if self.answers else ""

    def expire_in(self, seconds):
        self.expired.append(seconds)

    def cancel(self):
        self.cancelled += 1
        self._cancel.set()


def make_talk(answers=(), seconds=0.05, in_call=lambda: False, announce=True, **settings):
    events, sent = [], []
    sp = FakeSpeaker(seconds)
    talk = Talk(TalkSettings(talk=True, **settings), events.append, speaker=sp, lang="zh", in_call=in_call,
                announce=announce)
    talk.listener = FakeListener(answers)

    async def send(text):
        sent.append(text)

    talk.send = send
    return talk, sp, events, sent


async def settle(talk, timeout=2.0):
    for _ in range(int(timeout / 0.01)):
        if not talk.active:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the turn did not end")


def states(events):
    return [e["state"] for e in events if e["type"] == "vibe_talk"]


async def test_reply_is_read_then_the_answer_goes_back_word_for_word():
    talk, sp, events, sent = make_talk(answers=["那就先合并吧，然后跑一下 lint"])
    talk.sent(2)
    assert talk.reply(2, "测试都过了。要不要合并？") is True
    await settle(talk)
    assert sp.spoken == ["测试都过了。要不要合并？"]
    assert sent == ["那就先合并吧，然后跑一下 lint"]  # no paraphrasing layer
    assert talk.listener.calls == [(8.0, False)]  # listened after reading, with the silence timeout
    assert states(events) == ["speaking", "listening", "idle"]
    assert talk.peer == 2


async def test_only_the_agent_spoken_to_is_read():
    talk, sp, _, _ = make_talk()
    talk.sent(1)
    assert talk.reply(2, "2号完成了。") is False  # someone else: the overlay and the digest as before
    assert talk.reply(1, "") is False and talk.reply(1, "```\ncode\n```") is False  # nothing to say
    talk.set(False)
    assert talk.reply(1, "好的。") is False
    assert sp.spoken == []


async def test_silence_closes_the_mic_quietly():
    talk, _sp, events, sent = make_talk(answers=[""])
    talk.sent(1)
    talk.reply(1, "好了。")
    await settle(talk)
    assert sent == [] and states(events)[-1] == "idle"
    assert not any(e["type"] == "vibe_talk_notice" for e in events)


async def test_key_barge_in_stops_the_voice_and_does_not_listen():
    talk, _sp, events, sent = make_talk(answers=["不该听到"], seconds=5.0)
    talk.sent(1)
    talk.reply(1, "这是一段很长的回复。")
    await asyncio.sleep(0.05)
    assert talk.state == "speaking"
    talk.stop("key")
    await settle(talk)
    assert talk.listener.calls == [] and sent == []  # the talk key records on its own
    assert states(events) == ["speaking", "idle"]


async def test_key_during_listening_cancels_the_recording():
    talk, _sp, _events, sent = make_talk(answers=["x"])
    talk.listener.hear = _slow_hear(talk.listener)
    talk.sent(1)
    talk.reply(1, "好了。")
    for _ in range(200):
        if talk.state == "listening":
            break
        await asyncio.sleep(0.01)
    talk.stop("key")
    await settle(talk)
    assert talk.listener.cancelled >= 1 and sent == []


def _slow_hear(listener):
    async def hear(timeout_s, on_speech=None):
        listener.calls.append((timeout_s, on_speech is not None))
        await listener._cancel.wait()  # until cancelled, also when cancel() came first
        listener._cancel.clear()
        return ""
    return hear


async def test_voice_barge_in_stops_the_voice_and_the_same_recording_is_the_answer():
    talk, _sp, _events, sent = make_talk(answers=["等一下，先别合并"], seconds=5.0, talk_barge_voice=True)
    talk.listener.speak_after = 0.05
    talk.sent(1)
    talk.reply(1, "这是一段很长的回复。")
    await settle(talk)
    assert talk.listener.calls == [(None, True)]  # listening from the start of the voice, no second recording
    assert talk.listener.expired == [8.0]  # the silence timeout starts when the voice ends
    assert sent == ["等一下，先别合并"]


async def test_nothing_is_read_during_a_call():
    call = {"on": True}
    talk, sp, _, _sent = make_talk(in_call=lambda: call["on"])
    talk.sent(1)
    assert talk.reply(1, "好了。") is False and sp.spoken == []
    call["on"] = False
    assert talk.reply(1, "好了。") is True
    await settle(talk)


async def test_a_reply_that_comes_while_busy_is_read_next():
    talk, sp, _, _sent = make_talk(answers=["", ""])
    talk.sent(0)
    talk.reply(0, "1号去改登录页。")
    talk.reply(0, "1号改好了。")  # the orchestrator reports again while the first is read
    await settle(talk)
    await asyncio.sleep(0.05)
    await settle(talk)
    assert sp.spoken == ["1号去改登录页。", "1号改好了。"]


async def test_say_reads_airvibes_own_lines_with_announce_and_answers_in_conversation_mode():
    talk, sp, _, sent = make_talk(answers=["选第一个"])
    assert talk.say("1号在问：要不要合并？", listen=True) is True  # 播报 on, conversation mode on: read, then listen
    await settle(talk)
    assert sp.spoken == ["1号在问：要不要合并？"] and sent == ["选第一个"]
    talk.set_announce(False)
    assert talk.say("2号完成了。") is False  # unsolicited: only with 播报 on
    assert talk.say("已回复：选第一个。", own=True) is True  # an answer to the user's command: conversation mode reads it
    await settle(talk)
    talk.set(False)
    assert talk.say("别的话。", own=True) is False and sp.spoken[-1] == "已回复：选第一个。"


async def test_a_missing_voice_is_told_once():
    talk, sp, events, _ = make_talk(answers=["", ""])
    sp.missing = {"ja"}
    talk.sent(1)
    talk.reply(1, "はい。")
    await settle(talk)
    talk.reply(1, "はい。")
    await settle(talk)
    notices = [e for e in events if e["type"] == "vibe_talk_notice"]
    assert len(notices) == 1 and "日语" in notices[0]["text"]


# ---- inside VibeHub --------------------------------------------------------------------------------------
async def _until(pred, timeout=6.0):
    for _ in range(int(timeout / 0.02)):
        if pred():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


async def test_hub_reads_the_reply_and_sends_the_answer_to_the_same_session(tmp_path):
    events = []
    sp = FakeSpeaker()
    talk = Talk(TalkSettings(talk=False), events.append, speaker=sp, lang="zh", announce=True)
    talk.listener = FakeListener(answers=["再跑一次", ""])
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, lang="zh", exe=FAKE, talk=talk)
    talk.send = hub.command
    try:
        assert await hub.command("对话模式") is None  # handled by AirVibe, never sent to a session
        assert talk.on and not hub.agents
        await _until(lambda: not talk.active)
        assert await hub.command("新开一个会话，跑一下测试") == 1
        assert await hub.command("新开一个会话，改一下文档") == 2  # the user now talks to 2
        await _until(lambda: sum(e["type"] == "vibe_done" for e in events) >= 3)
        await _until(lambda: not talk.active)
        users = [e for e in events if e["type"] == "vibe_user"]
        assert [(e["agent"], e["text"]) for e in users] == [(1, "跑一下测试"), (2, "改一下文档"), (2, "再跑一次")]
        assert sp.spoken[0].startswith("对话模式开了")  # the confirmation, in the same voice
        # the whole reply of the one spoken to; session 1 only gets its digest (播报 on), also in that voice
        assert sorted(sp.spoken[1:]) == sorted(["1号完成了。Done: 跑一下测试。", "Done: 改一下文档。", "Done: 再跑一次。"])
        assert sp.spoken.index("Done: 改一下文档。") < sp.spoken.index("Done: 再跑一次。")
        assert await hub.command("结束对话") is None  # ends conversation mode, does not close session 2
        assert not talk.on and 2 in hub.agents
    finally:
        await hub.close()


# ---- the API ---------------------------------------------------------------------------------------------
class FakeEngine:
    name = "fake"

    def transcribe(self, audio, lang_hint=None, hotwords=None, context=None):
        return SttResult(text="", lang="en")


def _next(ws, kind):
    while True:
        ev = ws.receive_json()
        if ev.get("type") == kind:
            return ev


def test_talk_endpoints(tmp_path):
    (tmp_path / "config.toml").write_text("[vibe]\ntalk = true\ntalk_barge_voice = true\n", encoding="utf-8")
    app = create_app(load_config(tmp_path), engine_factory=FakeEngine)
    with TestClient(app) as c:
        h = {"x-airvibe-token": (tmp_path / "api-token").read_text().strip()}
        assert c.get("/vibe/talk").status_code == 401
        got = c.get("/vibe/talk", headers=h).json()
        assert (got["on"], got["state"], got["barge_voice"]) == (True, "idle", True)
        with c.websocket_connect(f"/ws?token={h['x-airvibe-token']}&replay=0") as ws:
            assert c.post("/vibe/talk", headers=h, json={"on": False}).json()["on"] is False
            assert _next(ws, "vibe_talk")["state"] == "off"
        assert c.post("/vibe/talk/stop", headers=h).json()["state"] == "off"  # nothing playing: harmless
        assert c.post("/vibe/send", headers=h, json={"text": "对话模式"}).json()["agent"] is None
        assert c.get("/vibe/talk", headers=h).json()["on"] is True


def test_talk_settings_in_the_settings_window(tmp_path):
    from airvibe import settings
    from airvibe.config import Config

    v = settings.values(Config(data_dir=tmp_path))
    assert (v["vibe.talk"], v["vibe.talk_tts"], v["vibe.talk_barge_voice"], v["vibe.talk_max_chars"],
            v["vibe.talk_listen_s"]) == (False, "edge", False, 300, 8.0)
    restart = settings.save(tmp_path, {"vibe.talk_tts": "windows", "vibe.talk_barge_voice": True})
    assert sorted(restart) == ["vibe.talk_barge_voice", "vibe.talk_tts"]  # read once at start
    assert TalkSettings.from_config(load_config(tmp_path).vibe).talk_tts == "windows"
    with pytest.raises(ValueError):
        settings.save(tmp_path, {"vibe.talk_tts": "paid_cloud"})


async def test_a_barge_in_while_speaking_does_not_cancel_the_next_turns_listening():
    talk, sp, _, sent = make_talk(answers=["下一轮的回答"], seconds=5.0)
    talk.sent(1)
    talk.reply(1, "第一段回复。")
    await asyncio.sleep(0.05)
    talk.stop("key")  # nothing was listening yet: no cancel is left over
    await settle(talk)
    sp.seconds = 0.02
    talk.reply(1, "第二段回复。")
    await settle(talk)
    assert sent == ["下一轮的回答"] and talk.listener.cancelled == 0


async def test_answering_keeps_another_sessions_digest_queued_behind_the_reply():
    # the race behind a flaky CI run: session 1's digest came while session 2's reply was being read; answering
    # that reply used to drop everything queued, the digest too
    talk, sp, _, sent = make_talk(answers=["再跑一次", ""], seconds=0.1)
    talk.sent(2)
    talk.reply(2, "2号的回复。")
    await asyncio.sleep(0.02)
    assert talk.state == "speaking"
    talk.say("1号完成了。")  # a plain line: read next, after the answer is sent
    talk.say("1号在问：要合并吗？", listen=True)  # a question behind the reply: stale once the user answered
    await settle(talk)
    await asyncio.sleep(0.05)
    await settle(talk)
    assert sent == ["再跑一次"]
    assert sp.spoken == ["2号的回复。", "1号完成了。"]


# ---- quiet hours -----------------------------------------------------------------------------------
def at(hh, mm=0, day=12):
    return dt.datetime(2026, 12, day, hh, mm)


def test_the_quiet_window_inside_outside_and_across_midnight():
    t = dt.time
    assert quiet_window(at(3), t(0), t(9)) == (at(0), at(9))
    assert quiet_window(at(0), t(0), t(9)) == (at(0), at(9))  # the start is inside
    assert quiet_window(at(9), t(0), t(9)) is None  # the end is not
    assert quiet_window(at(23, 59), t(0), t(9)) is None
    assert quiet_window(at(23, 30), t(23), t(7)) == (at(23), at(7, day=13))  # crosses midnight: tonight's
    assert quiet_window(at(6, 59), t(23), t(7)) == (at(23, day=11), at(7))  # and last night's
    assert quiet_window(at(12), t(23), t(7)) is None
    assert quiet_window(at(12), t(8), t(8)) is None  # start = end: no window


def test_quiet_hours_follow_the_settings_and_default_to_night_in_this_build(monkeypatch):
    now, vibe = [at(3)], {}
    q = QuietHours(lambda: vibe, now=lambda: now[0])
    assert q.active() is False  # tests run with the default off (conftest)
    monkeypatch.setattr(talkmod, "QUIET_ON", True)
    assert q.active() is True and q.snapshot()["start"] == "00:00" and q.snapshot()["end"] == "09:00"
    now[0] = at(9)
    assert q.active() is False
    vibe.update(quiet_start="22:30", quiet_end="7:00")  # the settings window changes it at once
    now[0] = at(23)
    assert q.active() is True and q.snapshot()["end"] == "07:00"
    assert q.snapshot()["next"] == at(7, day=13).timestamp()  # when the tray looks again
    vibe["quiet_hours"] = False
    assert q.active() is False and q.snapshot()["next"] is None
    vibe.update(quiet_hours=True, quiet_start="nonsense")
    now[0] = at(1)
    assert q.snapshot()["start"] == "00:00" and q.active() is True  # a broken value: the default


def test_sound_on_for_now_lasts_until_the_window_ends(monkeypatch):
    monkeypatch.setattr(talkmod, "QUIET_ON", True)
    now = [at(12)]
    q = QuietHours(dict, now=lambda: now[0])
    assert q.override(True) is False and q.overridden is False  # no quiet window now: nothing to override
    now[0] = at(2)
    assert q.override(True) is True and q.active() is False
    assert q.snapshot()["until"] == at(9).timestamp()
    now[0] = at(8, 59)
    assert q.active() is False
    now[0] = at(9)
    assert q.overridden is False  # the window ended: it resets by itself
    now[0] = at(2, day=13)
    assert q.active() is True  # quiet again the next night
    q.override(True)
    assert q.override(False) is True and q.active() is True  # quiet again by hand


class _Sounds(FakeSpeaker):
    def __init__(self):
        super().__init__()
        self.played = []

    async def play(self, x):
        self.played.append(x.size)
        return True


async def test_quiet_hours_hold_back_every_line_and_sound_at_one_place():
    quiet = [True]
    sp, events = _Sounds(), []
    talk = Talk(TalkSettings(talk=True), events.append, speaker=sp, lang="zh", announce=True,
                chime=lambda: np.ones(10, np.float32), quiet=lambda: quiet[0])
    talk.listener = FakeListener(["不该听到"])
    talk.sent(1)
    assert talk.reply(1, "改好了。") is False  # conversation mode: not read, nothing listened for
    assert talk.say("2号完成了。") is False and talk.may_say(own=True) is False
    talk.set_announce(False)
    assert talk.ask_chime() is False  # the ask sound
    assert talk.preview("ask", np.ones(10, np.float32)) is True  # the settings window's 试听 still plays
    await settle(talk)
    assert sp.played == [10] and sp.spoken == [] and talk.listener.calls == []
    quiet[0] = False  # nothing skipped is played later
    await asyncio.sleep(0.02)
    assert sp.spoken == [] and sp.played == [10]
    talk.set_announce(True)
    assert talk.reply(1, "好了。") is True
    await settle(talk)
    assert sp.spoken == ["好了。"]


async def test_a_line_queued_before_quiet_hours_began_is_not_read():
    quiet = [False]
    sp = _Sounds()
    sp.seconds = 0.1
    talk = Talk(TalkSettings(talk=True), lambda e: None, speaker=sp, lang="zh", announce=True, quiet=lambda: quiet[0])
    talk.say("第一句。")
    talk.say("第二句。")
    await asyncio.sleep(0.02)
    quiet[0] = True  # 00:00 while the first line is read
    await settle(talk)
    await asyncio.sleep(0.02)
    await settle(talk)
    assert sp.spoken == ["第一句。"]


def test_quiet_hours_in_the_api_and_the_settings_window(tmp_path, monkeypatch):
    from airvibe import settings
    from airvibe.config import Config

    monkeypatch.setattr(talkmod, "QUIET_ON", True)
    v = settings.values(Config(data_dir=tmp_path))
    assert (v["vibe.quiet_hours"], v["vibe.quiet_start"], v["vibe.quiet_end"]) == (True, "00:00", "09:00")
    assert settings.save(tmp_path, {"vibe.quiet_start": "7:05", "vibe.quiet_end": "06:00"}) == []  # at once
    assert settings.read(tmp_path)["vibe.quiet_start"] == "07:05"
    for bad in ("24:00", "7", "noon"):
        with pytest.raises(ValueError, match="not a time"):
            settings.save(tmp_path, {"vibe.quiet_end": bad})
    (tmp_path / "config.toml").write_text('[vibe]\nquiet_start = "00:00"\nquiet_end = "23:59"\n', encoding="utf-8")
    (tmp_path / "settings.json").unlink()
    app = create_app(load_config(tmp_path), engine_factory=FakeEngine)
    with TestClient(app) as c:
        h = {"x-airvibe-token": (tmp_path / "api-token").read_text().strip()}
        assert c.get("/quiet").status_code == 401
        q = c.get("/quiet", headers=h).json()
        assert (q["on"], q["start"], q["end"]) == (True, "00:00", "23:59")
        if q["active"]:  # 23:59-24:00 is outside the window: only then is there nothing to override
            assert c.post("/quiet/override", headers=h, json={"on": True}).json()["override"] is True
            assert app.state.vibe["hub"].talk.quiet() is False
        assert c.post("/quiet/override", headers=h, json={"on": "yes"}).status_code == 400
        assert c.post("/quiet/override", headers=h, json={"on": False}).json()["override"] is False


# ---- volumes -----------------------------------------------------------------------------------------
class _Card:
    """The sound card: every block that reaches it; ``at(n)`` runs when block ``n`` has been written."""

    def __init__(self, at=None):
        self.blocks, self.at = [], at or {}

    def write(self, block):
        self.blocks.append(block.copy())
        self.at.get(len(self.blocks), lambda: None)()

    def close(self, drop):
        pass


class _Flat:
    """A voice of flat samples at 0.8, 10 blocks a piece."""

    name = "flat"

    def has(self, lang):
        return True

    def synth(self, text, lang):
        return np.full(Speaker.BLOCK * 10, 0.8, dtype=np.float32)


def _loud(vibe, at=None, **kw):
    """A Talk with the real Speaker on a fake sound card, at the volumes of ``vibe`` (changed by the test)."""
    card = _Card(at)
    talk = Talk(TalkSettings(talk=True), lambda e: None, speaker=Speaker([_Flat()], lambda: card), lang="zh",
                chime=lambda: np.full(Speaker.BLOCK * 10, 0.8, dtype=np.float32), volume=Volumes(lambda: vibe), **kw)
    talk.sent(1)
    return talk, card


async def _level(vibe, kind):
    """How loud ``kind`` reaches the sound card (its samples are 0.8); None when nothing does."""
    talk, card = _loud(vibe, announce=kind == "announce")
    started = {"announce": lambda: talk.say("1号完成了。"), "reply": lambda: talk.reply(1, "改好了。"),
               "ask": talk.ask_chime}[kind]()
    await settle(talk)
    assert started == bool(card.blocks)
    return round(float(np.max(np.concatenate(card.blocks))) / 0.8, 3) if card.blocks else None


async def test_each_kind_of_sound_follows_its_own_volume_and_the_master():
    kinds = ("announce", "reply", "ask")
    assert [await _level({}, k) for k in kinds] == [1.0, 1.0, 0.6]  # the defaults: as loud as before
    own = {"announce_volume": 0.5, "talk_volume": 0.25, "ask_volume": 0.75}
    assert [await _level(own, k) for k in kinds] == [0.5, 0.25, 0.75]
    assert [await _level({**own, "master_volume": 0.4}, k) for k in kinds] == [0.2, 0.1, 0.3]
    assert [await _level({**own, "mute_all": True}, k) for k in kinds] == [None] * 3
    assert [await _level({**own, "master_volume": 0}, k) for k in kinds] == [None] * 3
    assert [await _level({**own, "talk_volume": 0}, k) for k in kinds] == [0.5, None, 0.75]


def test_a_volume_that_is_no_number_is_the_default_and_the_reason_for_silence_is_known():
    vibe = {"announce_volume": "loud", "talk_volume": 3, "ask_volume": float("nan")}
    v = Volumes(lambda: vibe)
    assert (v("announce"), v("reply"), v("ask")) == (1.0, 1.0, 0.6)
    vibe.update(announce_volume=0)
    assert (v.silent("announce"), v.silent("reply")) == ("own", "")
    vibe.update(master_volume=0)
    assert v.silent("reply") == "master"
    vibe.update(mute_all=True)
    assert v.silent("reply") == "mute"


async def test_a_new_volume_reaches_what_is_already_playing_without_a_click():
    vibe = {}
    talk, card = _loud(vibe, {3: lambda: vibe.update(master_volume=0.5), 6: lambda: vibe.update(mute_all=True),
                              8: lambda: vibe.update(mute_all=False)})
    assert talk.reply(1, "改好了。")
    await settle(talk)
    ends = [round(float(b[-1]) / 0.8, 3) for b in card.blocks]
    assert ends == [1, 1, 1, 0.5, 0.5, 0.5, 0, 0, 0.5, 0.5]  # the next block; unmuted, it goes on
    x = np.concatenate(card.blocks)
    assert float(np.max(np.abs(np.diff(x)))) < 0.01  # a fade, never a jump


async def test_a_line_turned_down_while_it_waits_is_not_read_and_nothing_is_listened_for():
    vibe = {}
    talk, card = _loud(vibe, {1: lambda: vibe.update(talk_volume=0)}, announce=True)
    talk.listener = FakeListener(["不该听到"])
    talk.say("1号完成了。")
    assert talk.reply(1, "改好了。")  # queued behind it
    await settle(talk)
    await asyncio.sleep(0.02)
    await settle(talk)
    assert len(card.blocks) == 10 and talk.listener.calls == []


async def test_the_ask_sound_plays_when_the_question_is_read_at_volume_0():
    talk, _ = _loud({"announce_volume": 0}, announce=True)
    assert talk.say("2号在问：合并吗？") is False and talk.ask_chime() is True
    await settle(talk)


async def test_a_preview_waits_for_the_line_being_read_and_follows_its_own_volume():
    vibe = {"announce_volume": 0.5, "talk_volume": 0.25}
    talk, card = _loud(vibe, announce=True, quiet=lambda: bool(card.blocks))  # quiet hours begin after the first block
    events = []
    talk.emit = events.append
    assert talk.say("1号完成了。")  # the line being read
    assert talk.preview("reply") and talk.preview("reply") and talk.preview("ask", talk.chime())  # pressed twice: once
    talk.set_announce(False)  # what AirVibe says on its own is dropped; what the user asked to hear is not
    for _ in range(3):
        await settle(talk)
        await asyncio.sleep(0.02)
    levels = [round(float(b[-1]) / 0.8, 3) for b in card.blocks]
    assert levels[-20:] == [0.25] * 10 + [0.6] * 10 and set(levels[:-20]) <= {0.5}
    assert [e["state"] for e in events].count("speaking") == 1  # the line; a preview changes no state
