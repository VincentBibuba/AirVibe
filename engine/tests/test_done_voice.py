"""Saying how many finished items the overlay lists ("显示 10 条已完成", "已完成全部显示", "恢复默认"): the phrase
parser, and the hub handling it locally (shown, read out, never sent to a session, a chat or the hub)."""

import sys
from pathlib import Path

import pytest

from airvibe.done_voice import confirmation, parse_done_show
from airvibe.vibe import VibeSettings
from airvibe.vibe_hub import VibeHub

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]


@pytest.mark.parametrize(("text", "want"), [
    # a number, in digits or Chinese numerals, before or after 已完成
    ("显示 10 条已完成", 10),
    ("显示10条已完成。", 10),
    ("显示五条完成的", 5),
    ("显示两个已完成的", 2),
    ("显示十条已完成", 10),
    ("显示十二条已完成的任务", 12),
    ("显示二十条已完成", 20),
    ("显示三十五条完成的", 35),
    ("请显示３条已完成", 3),
    ("浮窗里显示 7 条已完成", 7),
    ("只显示一条完成的", 1),
    ("显示零条已完成", 0),
    ("已完成显示10条", 10),
    ("完成的显示两个吧", 2),
    ("已完成的最多显示 6 条", 6),
    # all
    ("已完成全部显示", "all"),
    ("完成的全部给我看", "all"),
    ("已完成的都显示出来", "all"),
    ("显示全部已完成", "all"),
    ("显示所有完成的", "all"),
    # back to the configured number
    ("恢复默认", "default"),
    ("恢复默认。", "default"),
    ("已完成恢复默认", "default"),
    ("完成的恢复默认吧", "default"),
    ("已完成显示恢复默认", "default"),
    # Japanese and English
    ("完了を10件表示", 10),
    ("完了を五件表示して", 5),
    ("完了を全部見せて", "all"),
    ("完了したものを全部表示して", "all"),
    ("デフォルトに戻して", "default"),
    ("show 10 finished", 10),
    ("show me all finished items", "all"),
    ("reset finished", "default"),
])
def test_phrases(text, want):
    assert parse_done_show(text) == want


@pytest.mark.parametrize("text", [
    "显示完成后告诉我",
    "完成了，显示一下结果",
    "把测试完成",
    "已完成的任务有10个吗",
    "显示10条日志",
    "看一下完成的",
    "跑完测试显示10条结果",
    "帮我把这10条完成的任务显示出来并总结",
    "恢复默认设置",
    "把配置恢复默认然后重跑测试",
    "显示一二三条已完成",
    "已完成",
    "全部完成了吗",
    "show me the finished report",
    "",
])
def test_ordinary_sentences_that_mention_finished_are_not_the_command(text):
    assert parse_done_show(text) is None


def test_confirmation_says_what_it_goes_back_to():
    assert confirmation(10, 3, "zh") == "已完成显示 10 条，收起浮窗后恢复 3 条"
    assert confirmation("all", 3, "zh") == "已完成全部显示，收起浮窗后恢复 3 条"
    assert confirmation("default", 4, "zh") == "已完成恢复默认 4 条"
    assert "10" in confirmation(10, 3, "ja") and "3" in confirmation(10, 3, "en")


async def test_the_hub_handles_it_itself(tmp_path):
    events, spoken = [], []
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, lang="zh", exe=FAKE,
                  speak_fn=lambda text, lang: spoken.append(text))
    hub.talk.announce = True
    hub.done_default = lambda: 4  # overlay_done_max as the server has it
    assert await hub.command("显示 10 条已完成") is None
    assert await hub.command("恢复默认") is None
    await hub.close()
    assert not hub.agents  # nothing was sent to a session (or, with Orca, to a chat or the hub)
    ui = [e for e in events if e["type"] == "vibe_ui"]
    assert [(e["ui"], e["show"]) for e in ui] == [("done", 10), ("done", "default")]
    said = [e["text"] for e in events if e["type"] == "vibe_answered"]
    assert said == ["已完成显示 10 条，收起浮窗后恢复 4 条", "已完成恢复默认 4 条"]
    assert spoken == said
    assert not [e for e in events if e["type"] == "vibe_user"]
