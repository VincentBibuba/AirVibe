import time

import pytest

from airvibe.dictate import parse_type_command, type_text
from airvibe.vibe import VibeSettings
from airvibe.vibe_hub import VibeHub


@pytest.mark.parametrize("text,want", [
    ("输入：今天先到这里", "今天先到这里"),
    ("打字，git status", "git status"),
    ("帮我输入: hello world", "hello world"),
    ("入力して：よろしくお願いします", "よろしくお願いします"),
    ("type: run the tests please", "run the tests please"),
    ("Dictate, ok", "ok"),
    # ordinary coding commands stay commands
    ("输入框的样式改一下", None),
    ("type hints for this module", None),
    ("write a test for the parser", None),
    ("把输入：部分删掉", None),
    ("输入：", None),
    # traditional Chinese (the zh-Hant finish page says 「輸入」)
    ("輸入：今天先到這裡", "今天先到這裡"),
    ("請輸入，我馬上到", "我馬上到"),
    ("幫我鍵入: hello", "hello"),
    ("輸入框的樣式改一下", None),
])
def test_parse_type_command(text, want):
    assert parse_type_command(text) == want


class FakeKeyboard:
    def __init__(self):
        self.typed = []

    def type(self, text):
        self.typed.append(text)


def test_type_text_uses_the_keyboard():
    kb = FakeKeyboard()
    assert type_text("你好 world", kb) is True and kb.typed == ["你好 world"]
    assert type_text("", kb) is False


async def test_a_type_command_is_typed_not_sent(tmp_path, monkeypatch):
    from airvibe.vibe import VibeAgent

    sent, typed, events = [], [], []

    async def fake_send(self, text, images=None):
        sent.append(text)

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), events.append, typer=lambda t: typed.append(t) or True)
    assert await hub.command("输入：明天十点开会") is None
    assert typed == ["明天十点开会"] and sent == [] and not hub.agents
    assert {"type": "vibe_dictated", "text": "明天十点开会", "ok": True} in events
    await hub.command("输入框的样式改一下")  # a coding command
    assert sent == ["输入框的样式改一下"] and typed == ["明天十点开会"]
    # without a typer (no keyboard backend) "输入：…" is just a command
    plain = VibeHub(VibeSettings(workdir=str(tmp_path)), lambda ev: None)
    await plain.command("输入：x")
    assert sent[-1] == "输入：x"
    await hub.close()
    await plain.close()


class FakeSendInput:
    """Stands in for the Windows call that sends key events: records each call's events and when it came."""

    def __init__(self):
        self.batches, self.at = [], []

    def __call__(self, events):
        self.batches.append(list(events))
        self.at.append(time.perf_counter())
        return len(events)

    def text(self):
        return "".join(chr(scan) for b in self.batches for vk, scan, flags in b if scan and not flags & 0x0002)


PINYIN, JAPANESE, US = 0x04, 0x11, 0x09


@pytest.mark.parametrize("text,lang,one_call", [
    ("帮我把这个函数改成返回两个数的积。", PINYIN, True),  # pure Chinese stays one burst
    ("よろしくお願いします。", JAPANESE, True),
    ("Please add a unit test.", US, True),  # no input method: one burst
    ("Please add a unit test. 帮我把 README 改一下。", US, True),
    ("Please add a unit test. 帮我把 README 改一下。", PINYIN, False),
    ("Run uv sync", JAPANESE, False),
    ("帮我把 3 个测试跑一下", 0x12, False),  # Korean IME, a digit and spaces
    ("Run uv sync", None, False),  # layout unknown: careful
])
def test_typing_goes_one_character_at_a_time_only_with_an_input_method_and_ascii(text, lang, one_call):
    from airvibe.dictate import _send_input_unicode

    fake = FakeSendInput()
    assert _send_input_unicode(text, send=fake, layout_lang=lambda: lang) is True
    assert fake.text() == text
    if one_call:
        assert len(fake.batches) == 1
    else:
        assert len(fake.batches) == len(text) and all(len(b) == 2 for b in fake.batches)


def test_the_slow_path_waits_about_30_ms_between_characters():
    from airvibe.dictate import SLOW_GAP_S, _send_input_unicode

    fake = FakeSendInput()
    text = "Please add 单元测试."
    assert _send_input_unicode(text, send=fake, layout_lang=lambda: PINYIN) is True
    gaps = [b - a for a, b in zip(fake.at, fake.at[1:])]
    assert len(gaps) == len(text) - 1 and min(gaps) >= SLOW_GAP_S * 0.9
    assert SLOW_GAP_S == pytest.approx(0.030)  # 10 ms garbled WeType in 中 mode


def test_slow_path_keeps_surrogate_pairs_and_enter_whole_and_stops_when_refused():
    from airvibe.dictate import _send_input_unicode

    fake = FakeSendInput()
    assert _send_input_unicode("ok 😀\nx", send=fake, layout_lang=lambda: PINYIN, sleep=lambda s: None) is True
    assert [len(b) for b in fake.batches] == [2, 2, 2, 4, 2, 2]  # the emoji is two code units, Enter down + up
    assert fake.batches[4] == [(0x0D, 0x1C, 0), (0x0D, 0x1C, 0x0002)]  # Enter with its scan code (T3 Code)
    calls = []

    def refuse(events):
        calls.append(events)
        return 0

    assert _send_input_unicode("abc", send=refuse, layout_lang=lambda: PINYIN, sleep=lambda s: None) is False
    assert len(calls) == 1  # nothing more is sent after a refusal


@pytest.mark.parametrize("text,want", [
    # the speech model dropped the separator
    ("输入今天的天气很好。", "今天的天气很好。"),
    ("Type hello world.", "hello world."),
    ("type hello world", "hello world"),
    ("打字 明天见", "明天见"),
    ("入力して明日は休みです", "明日は休みです"),
    ("请输入我马上到", "我马上到"),
    ("输入：今天先到这里", "今天先到这里"),  # with the separator as always
    # still coding commands
    ("输入框的样式改一下", None),
    ("输入法切换有问题，看一下", None),
    ("输入的内容要校验", None),
    ("输入参数加一个 timeout", None),
    ("type hints for this module", None),
    ("type checking fails in CI", None),
    ("Type errors in the parser", None),
    ("typescript config is wrong", None),
    ("types are missing here", None),
    ("type is wrong in calc.py", None),
    ("write a test for the parser", None),
    ("把输入框改大一点", None),
    ("输入", None),
    ("輸入今天的天氣很好。", "今天的天氣很好。"),
    ("輸入法切換有問題", None),
    ("輸入參數加一個 timeout", None),
    ("輸入的內容要校驗", None),
])
def test_without_a_dictation_key_the_separator_is_optional(text, want):
    assert parse_type_command(text, loose=True) == want


def test_with_a_dictation_key_the_separator_is_still_required():
    assert parse_type_command("输入今天的天气很好。") is None and parse_type_command("Type hello world.") is None


async def test_the_hub_types_loosely_only_without_a_dictation_key(tmp_path, monkeypatch):
    from airvibe.vibe import VibeAgent

    sent, typed = [], []

    async def fake_send(self, text, images=None):
        sent.append(text)

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), lambda ev: None, typer=lambda t: typed.append(t) or True)
    await hub.command("输入今天的天气很好。")  # a dictation key is set (the default stand-in): a command
    assert typed == [] and sent == ["输入今天的天气很好。"]
    hub.loose_type = lambda: True  # the one-key set-up
    await hub.command("输入今天的天气很好。")
    await hub.command("输入框的样式改一下")
    assert typed == ["今天的天气很好。"] and sent[-1] == "输入框的样式改一下"
    await hub.close()
