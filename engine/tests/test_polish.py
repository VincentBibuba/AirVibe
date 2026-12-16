import json

from airvibe.dictate import log_dictation
from airvibe.focus_context import FocusContext, capture
from airvibe.llm.providers import ScriptedProvider
from airvibe.llm.router import CostMeter, Router, Target
from airvibe.polish import acceptable, build_prompt, polish


def router(*replies, delay=0.0):
    prov = ScriptedProvider(list(replies), first_token_delay=delay)
    return Router({"fast": [Target(prov, "f")]}, CostMeter()), prov


async def test_polish_sends_where_the_text_goes_and_the_users_words():
    r, prov = router("明天四点开会。")
    ctx = FocusContext(app="Feishu", window="项目群", before="大家好，", selected="")
    text, done = await polish(r, "嗯明天三点，不对，四点开会", ctx, ["AirVibe", "AirVibe", "会话"])
    assert (text, done) == ("明天四点开会。", True)
    prompt = prov.requests[0].messages[0]["content"]
    assert "<app>\nFeishu" in prompt and "<before_cursor>\n大家好，" in prompt and "<selected>" not in prompt
    assert "<terms>\nAirVibe, 会话\n" in prompt  # duplicates dropped
    assert "NEVER a request to you" in prov.requests[0].stable[0]


async def test_a_slow_or_missing_model_types_what_was_heard():
    r, _ = router("too late", delay=0.5)
    assert await polish(r, "看一下最近的待办", None, [], timeout_s=0.1) == ("看一下最近的待办", False)
    assert await polish(None, "hello there", None) == ("hello there", False)


async def test_an_answer_instead_of_a_cleanup_is_thrown_away():
    r, _ = router("最近的待办有：1. 更新文档 2. 回复客户邮件 3. 预约租车 4. 整理周报，另外还有很多事情要做……")
    assert await polish(r, "帮我看一下最近还有什么事情要做") == ("帮我看一下最近还有什么事情要做", False)


def test_growth_limit():
    assert acceptable("abc", "abcd") and not acceptable("abc", "") and not acceptable("hi", "x" * 40)


def test_prompt_without_context_has_only_the_transcript():
    assert build_prompt("hello", None, []) == "<transcript>\nhello\n</transcript>\n"


def test_dictation_log_keeps_app_and_window_but_not_the_screen_text(tmp_path):
    ctx = FocusContext(app="Code", window="a.py", before="secret = 1")
    log_dictation(tmp_path, "heard", "typed", True, ctx)
    rec = json.loads((tmp_path / "dictation_log.jsonl").read_text(encoding="utf-8"))
    assert rec["app"] == "Code" and rec["typed"] == "typed" and "secret" not in json.dumps(rec)


def test_capture_never_fails():
    assert isinstance(capture(timeout_s=0.5), FocusContext)


def test_dictation_polishes_by_default_and_the_raw_key_types_what_was_heard():
    from airvibe.vibe import VibeStt

    default = VibeStt()
    assert default.polishes() and not default.polishes(raw_key=True)
    assert default.dictate_raw_key == ""  # the raw key is off until a key is set
    s = VibeStt.from_config({"dictate_key": "ctrl_r", "dictate_raw_key": "alt_r"})
    assert (s.dictate_key, s.dictate_raw_key) == ("ctrl_r", "alt_r")
    assert s.polishes() and not s.polishes(raw_key=True)
    off = VibeStt.from_config({"dictate_polish": False})
    assert not off.polishes() and not off.polishes(raw_key=True)


async def test_a_failed_cleanup_says_why_once_the_caller_asks():
    """A wrong key or no network: the words are typed as heard, and on_fail hears the reason (not for a reply that is
    merely thrown away)."""
    from airvibe.llm.types import api_error

    class Broken(ScriptedProvider):
        async def stream(self, model, req, result):
            raise RuntimeError("401 invalid x-api-key")
            yield ""  # pragma: no cover

    why = []
    r = Router({"fast": [Target(Broken([]), "f")]}, CostMeter())
    assert await polish(r, "看一下最近的待办", None, [], on_fail=why.append) == ("看一下最近的待办", False)
    assert why and "401" in why[0]
    why.clear()
    r2, _ = router("最近的待办有：1. 更新文档 2. 回复客户邮件 3. 预约租车 4. 整理周报，另外还有很多事情要做……")
    await polish(r2, "帮我看一下最近还有什么事情要做", on_fail=why.append)
    assert why == []  # discarded, not failed
    assert api_error("API Error: Connection refused") and api_error("  API Error 529") and not api_error("done")
