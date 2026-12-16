"""Learning the user's words from their corrections of dictated text (airvibe.vocab, airvibe.dictation)."""

import asyncio
import json

import pytest

from airvibe.dictation import CorrectionWatcher
from airvibe.focus_context import FieldText, FocusContext
from airvibe.vibe import VibeStt
from airvibe.vocab import Vocabulary, corrections_between, locate_edit, tokens, with_learned


def test_tokens_keep_latin_words_and_split_cjk():
    assert tokens("跑一下 pytest -q，然后 commit") == ["跑", "一", "下", "pytest", "-", "q", "，", "然", "后", "commit"]


@pytest.mark.parametrize("typed,edited,want", [
    ("打开新的绘画，然后跑测试", "打开新的会话，然后跑测试", [("绘画", "会话")]),
    ("打开新的绘话", "打开新的会话", [("绘话", "会话")]),  # one character: taken with its neighbour
    ("Open the Agent falls out console.", "Open the Agentforce console.", [("Agent falls out", "Agentforce")]),
    ("ask airvibe to type it", "ask AirVibe to type it", [("airvibe", "AirVibe")]),
    # not vocabulary: punctuation, numbers, a single letter, a rewrite, only an addition, a deletion
    ("明天开会。", "明天开会！", []),
    ("meet at 3 pm", "meet at 4 pm", []),
    ("plan a first", "plan b first", []),
    ("今天先到这里吧", "Let us stop here for today, thanks everyone", []),
    ("run the tests", "run the tests and push", []),
    ("run the tests now", "run the tests", []),
])
def test_corrections_between(typed, edited, want):
    assert corrections_between(typed, edited) == want


def test_locate_edit_finds_the_typed_stretch_between_the_anchors():
    before, after = "大家好，今天我们讨论", "。下周再见"
    field = "大家好，今天我们讨论新的会话设计。下周再见"
    assert locate_edit(field, before, after, "新的绘画设计") == "新的会话设计"
    # an empty field: everything is the dictation
    assert locate_edit("hello AirVibe", "", "", "hello airvibe") == "hello AirVibe"
    # the text around it is gone (message sent, field cleared): nothing to learn
    assert locate_edit("", before, after, "x") is None
    assert locate_edit("something else entirely", before, after, "新的绘画设计") is None


def test_a_pair_is_kept_after_it_repeats_and_survives_a_restart(tmp_path):
    path = tmp_path / "vocabulary.json"
    v = Vocabulary(path, repeat=2)
    p = v.propose("绘画", "会话", heard=True, app="Code")
    assert p.count == 1 and not v.learned and v.hotwords() == []
    v.propose("绘画", "会话", heard=True, app="Code")
    assert v.hotwords() == ["会话"] and v.corrections() == {"绘画": "会话"}
    assert v.propose("绘画", "会话") is None  # already known
    again = Vocabulary(path)
    assert again.corrections() == {"绘画": "会话"} and not again.candidates
    assert "会话" in json.loads(path.read_text(encoding="utf-8"))["learned"][0]["right"]


def test_one_click_keeps_or_dismisses(tmp_path):
    v = Vocabulary(tmp_path / "v.json", repeat=3)
    a = v.propose("Agent falls out", "Agentforce", heard=False)
    b = v.propose("airvibe", "AirVibe", heard=True)
    assert v.keep(a.key) and v.learned[a.key].how == "click"
    assert v.hotwords() == ["Agentforce"] and v.corrections() == {}  # not heard: a term for the polish only
    assert v.dismiss(b.key) and v.propose("airvibe", "AirVibe") is None  # never proposed again
    assert v.dismiss(a.key) and not v.learned  # forget a learned one
    assert not v.keep("nope") and not v.dismiss("nope")


def test_learned_words_join_the_configured_ones(tmp_path):
    v = Vocabulary(tmp_path / "v.json", repeat=1)
    v.propose("airvibe", "AirVibe", heard=True)
    v.propose("绘画", "会话", heard=True)
    stt = VibeStt(hotwords=["Orca"], corrections={"绘画": "绘画本"})
    merged = with_learned(stt, v)
    assert merged.hotwords == ["Orca", "AirVibe", "会话"]
    assert merged.corrections == {"airvibe": "AirVibe", "绘画": "绘画本"}  # the config wins
    assert stt.hotwords == ["Orca"]  # the configured settings are not changed
    assert with_learned(stt, None) is stt


async def test_the_watcher_reads_the_field_again_and_proposes(tmp_path):
    events = []
    reads = []
    loop_thread = []

    def emit(ev):
        loop_thread.append(asyncio.get_running_loop() is not None)
        events.append(ev)

    def read_field():
        reads.append(1)
        return FieldText(app="Code", window="notes.md", text="大家好，今天我们讨论新的会话设计。下周再见")

    v = Vocabulary(tmp_path / "v.json", repeat=2)
    w = CorrectionWatcher(v, emit, read_field=read_field, delay_s=0.05)
    ctx = FocusContext(app="Code", window="notes.md", before="大家好，今天我们讨论", after="。下周再见")
    w.watch("新的绘画设计", "新的绘画设计", ctx)
    await asyncio.sleep(0.2)
    assert reads == [1] and events[-1]["type"] == "vocab_proposed"
    assert events[-1]["wrong"] == "绘画" and events[-1]["right"] == "会话" and not events[-1]["learned"]
    assert all(loop_thread)
    # the second time it is learned; a new dictation checks the pending one at once
    w.watch("新的绘画设计", "新的绘画设计", ctx)
    w.flush()
    await asyncio.sleep(0.05)
    assert events[-1]["learned"] and v.corrections() == {"绘画": "会话"}


async def test_the_watcher_ignores_another_app_and_unreadable_fields(tmp_path):
    v = Vocabulary(tmp_path / "v.json")
    ctx = FocusContext(app="Code", before="a ", after="")
    w = CorrectionWatcher(v, lambda ev: None, read_field=lambda: FieldText(app="chrome", text="an AirVibe"))
    assert await w.check("airvibe", "airvibe", ctx) == []
    w = CorrectionWatcher(v, lambda ev: None, read_field=lambda: FieldText(app="Code", text=""))
    assert await w.check("airvibe", "airvibe", ctx) == []
    assert not (tmp_path / "v.json").exists()


@pytest.mark.parametrize("typed,field,garbled", [
    # what Notepad showed with Microsoft Pinyin in 中 mode
    ("Please add a unit test for the login page.", "Please ssst ..................", True),
    ("帮我把 Remi 里的 Install 部分改成用 U 盘安装。", "帮我把 IIIIInstall 。。。。。。。。。。。。", True),
    ("Translate it to English", "Translate E....glish", True),
    ("The weather is nice today, see you all", "zzq xv kk lmn ppa rrt", True),
    # real corrections stay learnable
    ("Open the Agent falls out console.", "Open the Agentforce console.", False),
    ("打开新的绘话", "打开新的会话", False),
    ("call 10000 people", "call 100000 people", False),
    ("ok", "okay", False),
])
def test_looks_garbled(typed, field, garbled):
    from airvibe.vocab import looks_garbled

    assert looks_garbled(typed, field) is garbled


async def test_the_watcher_learns_nothing_from_garbled_text(tmp_path):
    v = Vocabulary(tmp_path / "v.json", repeat=1)
    seen = []
    ctx = FocusContext(app="Notepad", control="edit", before="Note: ", after="")
    field = FieldText(app="Notepad", text="Note: Please translate E....glish now and keep the tone")
    w = CorrectionWatcher(v, seen.append, read_field=lambda: field)
    typed = "Please translate it to English now and keep the tone"
    assert await w.check(typed, typed, ctx) == []
    assert seen == [] and v.corrections() == {}


def test_vocab_api_lists_keeps_and_dismisses(tmp_path):
    from fastapi.testclient import TestClient

    from airvibe.api.server import create_app
    from airvibe.config import Config

    path = tmp_path / "words.json"
    v = Vocabulary(path, repeat=5)
    a = v.propose("airvibe", "AirVibe", heard=True)
    b = v.propose("绘画", "会话", heard=True)
    app = create_app(Config(data_dir=tmp_path, vibe={"vocab_file": str(path), "dictate_learn_repeat": 5}))
    with TestClient(app) as c:
        h = {"x-airvibe-token": (tmp_path / "api-token").read_text().strip()}
        assert c.get("/vibe/vocab").status_code == 401
        snap = c.get("/vibe/vocab", headers=h).json()
        assert {p["key"] for p in snap["candidates"]} == {a.key, b.key} and snap["repeat"] == 5
        assert c.post("/vibe/vocab", headers=h, json={"action": "keep", "key": a.key}).json() == {"ok": True}
        assert c.post("/vibe/vocab", headers=h, json={"action": "dismiss", "key": b.key}).status_code == 200
        assert c.post("/vibe/vocab", headers=h, json={"action": "keep", "key": b.key}).status_code == 404
        assert c.post("/vibe/vocab", headers=h, json={"action": "eat", "key": a.key}).status_code == 400
        assert app.state.airvibe["history"][-1]["type"] == "vocab_changed"
    again = Vocabulary(path)
    assert again.hotwords() == ["AirVibe"] and not again.candidates
