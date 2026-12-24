"""Several vibe coding sessions at once, addressed by number, with spoken digests.

People who code by voice run 3-5 agents in parallel; the hard part is routing commands and knowing
which agent needs attention without looking. Sessions are numbered (1, 2, 3 ...). A command that starts
with an address ("2号，…", "2番、…", "task two, …"; 0 to 100) goes to that session; "new session" in zh / ja / en
opens a new one; anything else goes to the session used last. When a session finishes, a spoken
digest ("2号完成了。…"; with the "播报" switch on) tells the user without looking. Screenshots taken
with the screenshot key wait and go with the next command that reaches a session.

With ``orchestrator`` on (the default), session 0 takes every command that names no session. It plans,
hands the work to as many sessions as it needs (``<dispatch to="1">…</dispatch>`` in its reply; at most
``max_parallel`` work at the same time, the rest wait), gets each worker's result back as a report and tells
the user; it does the work itself only when it is trivial or the user says so ("0号，…", "你自己做"). "查看1号" / "进入1号查看" only changes which session the overlay
shows; commands still go to session 0.

Other coding agents (Codex, Antigravity CLI, DSH, Gemini CLI) can run a session through ACP (airvibe.acp_agent).
With ``agent`` set to one, every session runs on it, session 0 too; otherwise a command that starts with the agent's name ("Gemini，…") goes to a session of that agent, and with
``acp_fallback`` set, the workers' tasks move to that agent once plan usage reaches ``budget_warn``.
"""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import json
import logging
import re
import time
from collections.abc import Callable, Collection
from pathlib import Path

from .acp_agent import AcpAgent, agent_commands, match_agent, resolve, spoken_names, with_model
from .config import PRODUCT
from .dictate import parse_type_command
from .done_voice import confirmation, parse_done_show
from .llm.types import sign_in_error
from .memguard import ram_free_now
from .orca_driver import OrcaAgent, OrcaCli, OrcaTarget, OrcaTargets, match_target
from .orca_voice import OrcaVoice
from .spoken_number import CJK, DIGITS, ENGLISH, INVALID, MAX, value
from .t3_driver import NAME as T3CODE
from .t3_driver import T3Agent, T3Cli
from .talk import URL, Talk, TalkSettings, parse_announce_command, parse_talk_command, said, site_names
from .undo import hook_settings, last_change, restore
from .vibe import OVERLAY_DONE_MAX, VibeAgent, VibeSettings, in_git_repo, max_parallel, workdir_notice
from .waiting import WaitList

# what runs a session: Claude Code itself, an Orca chat or bot, a T3 Code thread, or another agent over ACP
AnyAgent = VibeAgent | OrcaAgent | T3Agent | AcpAgent

log = logging.getLogger(__name__)

_SEP = r"[\s,，、。.:：!！]*"


def _n(tag: str) -> str:
    """A session number (2 / 二 / two); group names carry a tag because a pattern may use it twice."""
    return rf"(?:(?P<d{tag}>{DIGITS})|(?P<c{tag}>{CJK})|(?P<e{tag}>{ENGLISH}))"


# "task 2" / "タスク2" is said in ordinary commands too ("task 2 is broken"): an address only when a pause or the end
# of the utterance follows
_PAUSE = r"(?=\s*(?:[,，、。:：!！．]|\.(?!\d)|$))"


def _en(tag: str) -> str:
    """"session 2" / "number two" / "no. 2", or "task two" before a pause."""
    return rf"(?:(?:session|number|no\.?)\s*{_n(tag)}|task\s*{_n(tag + 't')}{_PAUSE})"


_SESS = r"(?:会话|對話|对话|session|窗口|セッション|会話)"

# The word that makes a number a session's, not one that is part of another word or a date: "2番目の関数" (the second
# function), "2号线" (a metro line), "2号之前" (before the 2nd), "session 2's log" are ordinary text. Taken as an
# address they reached session 2 with their start cut off.
_BAN = r"番(?![目め線手街地館組を]|煎じ|弟子|出口|窓口)"
_HAO = (r"(?:号|號)(?![楼樓机機门門店院馆館厅廳桌车車位字]|[线線](?!上)"
        r"|\s*(?:之前|以前|之后|之後|以后|以後|凌晨|早上|上午|中午|下午|晚上|当天|當天|那天))")
_NOT_EN = r"(?!['’]s\b|\s+(?:is|was|has|of|and|or|priority|reason)\b)"

# "2号，…" / "2番、…" / "number two, …" / "task two, …": the rest goes to that session. A kanji number before 番 needs a
# pause ("一番簡単な方法で" is "the simplest way"), and so does タスク. SenseVoice writes "1番、テストを実行して" as
# "一番テストを実行して": one noun and one を after it are taken as a command too.
_ICHIBAN = r"番(?:" + _PAUSE + r"|(?=\s*(?![上下左右前後端最奥先中外内目手])[一-龯ァ-ヶーA-Za-z0-9]+\s*を[^を]*$))"
_ADDRESS = re.compile(
    rf"^\s*(?:(?P<d>{DIGITS})\s*(?:{_HAO}|{_BAN})|(?P<c>{CJK})\s*(?:{_HAO}|{_ICHIBAN})|タスク\s*{_n('1')}{_PAUSE}|"
    rf"(?:number|session|no\.|no(?=\s*\d))\s*(?P<e>{DIGITS}|{ENGLISH})(?![.:]\d){_NOT_EN}|task\s*{_n('2')}{_PAUSE})"
    + _SEP, re.IGNORECASE)
# "切到2号" / "回到三号会话" / "2番に切り替えて" / "switch to session 2": select it (rest, if any, goes there)
_SWITCH = re.compile(
    r"^\s*(?:(?:切换到|切换|切到|换到|转到|回到)\s*第?\s*" + _n("1") + r"\s*(?:" + _HAO + r"|(?!号|號|[.:]\d|\s*分支))\s*" + _SESS + r"?"
    r"|(?:タスク\s*" + _n("2") + "|" + _n("4") + r"\s*番(?:の" + _SESS + r")?)(?:に|へ)(?:切り替えて|戻って|移って|切り替え)"
    r"|(?:switch|go|back|change)\s+to\s+" + _en("3") + r")" + _SEP,
    re.IGNORECASE)
# "新开一个会话" / "切换到新会话" / "换个新会话" / "新しいセッションに切り替えて" / "new session" / "new chat"
# The speech model hears "会话" as "绘画" / "会画" and "new session" as "news session" (real-device runs,
# 2026-12-11): taken as a new session only here, and not before "的", "工具", ... ("新绘画工具" stays a command).
_SESS_NEW = _SESS[:-1] + r"|(?:绘画|会画)(?!的|工具|软件|功能|模型|应用|程序|页面|模块|作品|板|课))"
_NEW = re.compile(
    r"^\s*(?:(?:新开|开|新建|再开|来)(?:一?个)?(?:新的?)?" + _SESS_NEW +
    r"|(?:切换|切|换)(?:到|成)?(?:一?个)?新的?" + _SESS_NEW + r"|新" + _SESS_NEW +
    r"|新しい(?:セッション|会話)(?:を(?:開いて|作って)|に(?:切り替えて|して))?"
    r"|(?:open|start|switch\s+to|begin)\s+(?:a\s+)?(?:new|fresh)\s+(?:session|chat)|(?:new|fresh)\s+(?:session|chat)"
    r"|news\s+session)" + _SEP,
    re.IGNORECASE)
# "放弃当前会话" / "关掉2号" / "このセッションを閉じて" / "close this session": close it
_CLOSE = re.compile(
    r"^\s*(?:(?:关掉|关闭|结束|放弃|丢掉|扔掉|退出)\s*(?:当前|这个|现在|目前)?的?\s*"
    r"(?:" + _n("1") + r"\s*" + _HAO + r"\s*" + _SESS + r"?|" + _SESS + r")"
    r"|(?:この|今の)?(?:セッション|会話)を(?:閉じて|終了して|破棄して|閉じる)"
    r"|(?:タスク\s*" + _n("3") + "|" + _n("4") + r"\s*番(?:の" + _SESS + r")?)を(?:閉じて|終了して|破棄して|閉じる)"
    r"|(?:close|end|drop|discard|kill|quit)\s+(?:(?:this|the\s+current|current|the)?\s*(?:session|chat)"
    r"(?:\s+(?:number\s+)?" + _n("2") + r")?|number\s*" + _n("5") + r"|task\s*" + _n("6") + _PAUSE + "))" + _SEP,
    re.IGNORECASE)


# "查看1号" / "进入1号查看" / "看看2号的执行过程" / "1番を見せて" / "show session 1": only what the overlay
# shows changes. The whole utterance must be that, so "看一下1号的报错" is still a command.
_LOOK_TAIL = (r"(?:\s*(?:的|一下|在)?\s*(?:查看|看看|看一下|看)?\s*(?:一下)?\s*(?:的)?\s*(?:具体)?\s*(?:的)?"
              r"\s*(?:执行|推理|思考|工作)?\s*(?:和|与|、|跟)?\s*(?:执行|推理|思考)?\s*(?:过程|内容|输出|情况|进度|细节)?"
              r"(?:\s*(?:在|正在)?\s*(?:干|做)(?:嘛|什么|啥))?)")
_VIEW = re.compile(
    r"^\s*(?:请|帮我|让我|我要|我想)?\s*(?:(?:进入|查看|看看|看一下|看|打开|显示)\s*第?\s*" + _n("1")
    + r"\s*(?:号|號)\s*" + _SESS + r"?" + _LOOK_TAIL
    + r"|(?:回到|返回|切回|查看|看看?|进入)\s*(?P<orch>主控|总控|调度|orchestrator)"
    r"|(?:タスク\s*" + _n("2") + "|" + _n("4") + r"\s*番(?:の" + _SESS + r")?)を?(?:見せて|表示して|見る)"
    r"|(?:show|view|open|watch)\s+(?:me\s+)?(?:session|number|no\.?|task)\s*" + _n("3") + r")"
    r"\s*(?:吧|一下)?\s*[。．.!！?？]*\s*$",
    re.IGNORECASE)


def _num(m: re.Match) -> int | None:
    """The session number in a match; None when it names none, INVALID when it is not one of 0 to 100."""
    if m.groupdict().get("orch"):
        return 0
    raw = next((v for k, v in m.groupdict().items() if v and k[0] in "dce"), None)
    return value(raw) if raw else None


def _tight(text: str) -> str:
    """Japanese without the spaces SenseVoice puts between its words ("12 番 を 見せ て")."""
    if not re.search(r"[ぁ-ゟ]", text):
        return text
    return re.sub(r"(?<=[ぁ-ヿ一-龯])\s+(?=[ぁ-ヿ一-龯])|(?<=\d)\s+(?=番)", "", text)


def _is_session(n: int | None, known: Collection[int]) -> bool:
    """1 to 9 may name a session that is not open yet; 10 and up only one that is ("12号之前上线" is a date)."""
    return n is None or 0 <= n < 10 or (n != INVALID and n in known)


def parse_command(text: str, known: Collection[int] = ()) -> tuple[str, int | None, str]:
    """-> (action, session number or None, remaining text). action is "view", "new", "to", "close" or "last".
    ``known``: the sessions there are; a number of 10 or more that is not one of them is ordinary text."""
    said = _tight(text)
    for action, pattern in (("view", _VIEW), ("close", _CLOSE), ("new", _NEW), ("to", _SWITCH), ("to", _ADDRESS)):
        m = pattern.match(said)
        if m and m.group(0).strip():
            n = _num(m)
            if not _is_session(n, known):
                break
            return action, n, said[m.end():].strip()
    return "last", None, text.strip()


# Overlay control by voice ("缩小浮窗", "vibeモードにして", "minimize the overlay"): the whole
# utterance must be the command, so "缩小这张图片" still goes to the coding agent.
_UI_PRE = r"^\s*(?:请|帮我|给我|麻烦|把)?\s*"
_UI_END = r"\s*(?:一下|吧|啊|了|下)?\s*[。．.!！?？]*\s*$"
_PANEL = r"(?:悬?浮窗|小窗|窗口|面板|overlay|オーバーレイ)"
_GO = r"(?:切换|切|换|转|改|进入|开启|打开)\s*(?:到|成|为)?\s*"
_VIBE_WORD = r"(?:vibe(?:\s*coding)?|外部|外布|歪布|ワイブ|バイブ)"  # common mis-hearings of "vibe"
_MODE_TAIL = r"\s*(?:模式|mode|モード)"
_JA_MODE = r"\s*モードに(?:切り替えて|して|変えて)"
_EN_MODE = r"(?:switch|change|go)\s+to\s+(?:the\s+)?"
_UI_PATTERNS = [
    # alone or with the panel named; words that also mean code work ("简化一下", "还原") only with the panel
    ("mini", (rf"(?:缩小|最小化|收起来?|变小)\s*{_PANEL}?|(?:简化|简单化|折叠)\s*{_PANEL}"
             rf"|{_PANEL}\s*(?:缩小|最小化|收起来?|简化|简单化|折叠|变小)"
             rf"|{_PANEL}を?(?:小さくして|最小化して|たたんで)|(?:minimi[sz]e|shrink)(?:\s+the)?(?:\s+{_PANEL})?")),
    ("expand", (rf"(?:展开|放大|变大)\s*{_PANEL}?|(?:还原|恢复)\s*{_PANEL}|{_PANEL}\s*(?:展开|放大|还原|恢复|变大)"
               rf"|{_PANEL}を?(?:大きくして|広げて|元に戻して)|(?:expand|unfold)(?:\s+the)?(?:\s+{_PANEL})?"
               rf"|restore(?:\s+the)?\s+{_PANEL}")),
    ("hide", rf"(?:隐藏|关掉|关闭|藏起来?)\s*{_PANEL}|{_PANEL}を?(?:隠して|閉じて)|hide(?:\s+the)?\s+{_PANEL}"),
    ("show", rf"(?:显示|打开)\s*{_PANEL}|{_PANEL}を?(?:表示して|出して)|show(?:\s+the)?\s+{_PANEL}"),
    ("vibe", rf"{_GO}{_VIBE_WORD}(?:{_MODE_TAIL})?|{_VIBE_WORD}{_JA_MODE}|{_EN_MODE}{_VIBE_WORD}(?:\s+mode)?"),
]
_UI = [(a, re.compile(_UI_PRE + "(?:" + p + ")" + _UI_END, re.IGNORECASE)) for a, p in _UI_PATTERNS]


def parse_ui_command(text: str) -> dict | None:
    """An overlay command -> {"ui": "mini" | "expand" | "hide" | "show" | "mode", "mode": "vibe" | another
    mode's key}; None for anything else (it goes to a coding session)."""
    for action, pattern in _UI:
        if pattern.match(text or ""):
            if action == "vibe":
                return {"ui": "mode", "mode": "vibe"}
            return {"ui": action}
    return None


_LEAD =re.compile(r"^\s*(?:hey|hi|ok|okay|嘿|喂|那个|ねえ|ねぇ|おい)?" + _SEP, re.IGNORECASE)


_PUNCT = " ,，、。.:：!！?？"
# Mis-hearings of the wake word that are also everyday words ("the cloud is down"): only at the start.
START_ONLY = {"cloud"}


def wake_gate(text: str, wake_words, *, recent: bool = False, known: Collection[int] = ()) -> str | None:
    """Always-on mic: the command inside ``text``; "" for a bare wake word (listen for the command next);
    None when it was not meant for the assistant.

    Accepted: anything while ``recent`` (just woken, or a command moments ago), an utterance that addresses
    a session ("2号，…", "new session …"), or one that contains a wake word anywhere ("Claude，跑一下测试",
    "帮我跑一下测试，克劳德"; the wake word is removed). With no wake words configured everything is accepted.
    """
    text = text.strip()
    if not wake_words or recent or parse_command(text, known)[0] != "last":
        return text
    lead = _LEAD.match(text)  # matches every text (all of it is optional)
    body = text[lead.end() if lead else 0:]
    words = sorted(wake_words, key=len, reverse=True)
    for w in words:  # at the start
        if body[: len(w)].lower() != w.lower():
            continue
        nxt = body[len(w): len(w) + 1]
        if w.isascii() and nxt.isascii() and nxt.isalnum():  # "Cloudflare ..." is not "Cloud, ..."
            continue
        return body[len(w):].strip(_PUNCT)
    for w in words:  # anywhere else
        if w.lower() in START_ONLY:
            continue
        if w.isascii():
            found = re.search(rf"(?<![A-Za-z0-9]){re.escape(w)}(?![A-Za-z0-9])", text, re.IGNORECASE)
            m = found.span() if found else None
        else:
            i = text.find(w)
            m = (i, i + len(w)) if i >= 0 else None
        if m is None:
            continue
        a, b = m
        before, after = text[:a].rstrip(_PUNCT), text[b:].lstrip(_PUNCT)
        joiner = " " if before[-1:].isascii() and after[:1].isascii() and before and after else ""
        return (before + joiner + after).strip(_PUNCT)
    return None


DIGEST = {"zh": "{n}号完成了。{summary}", "ja": "{n}番、終わりました。{summary}", "en": "Session {n} is done. {summary}"}
DIGEST_FAIL = {"zh": "{n}号出错了。", "ja": "{n}番でエラーです。", "en": "Session {n} failed."}
# Claude Code not signed in, or its sign-in expired: its own English line, then what to do
SIGN_IN = {"zh": "Claude Code 还没登录或登录已过期（{msg}）。在终端里运行 claude，输入 /login 登录后再说一次；"
                 "或者在设置里换一个 Agent。",
           "zh-Hant": "Claude Code 尚未登入或登入已過期（{msg}）。在終端機執行 claude，輸入 /login 登入後再說一次；"
                      "或者在設定裡換一個 Agent。",
           "ja": "Claude Code にログインしていないか、ログインの期限が切れています（{msg}）。ターミナルで claude を"
                 "起動して /login でログインしてから、もう一度話してください。設定で別の Agent を選ぶこともできます。",
           "en": "Claude Code is not signed in, or its sign-in expired ({msg}). Run claude in a terminal and type "
                 "/login, then say it again; or pick another agent in Settings."}


def task_label(text: str, limit: int = 24) -> str:
    """What a session is working on, for the status board: the command's first clause, without filler."""
    t = re.sub(r"\s+", " ", text or "").strip()
    t = re.sub(r"^(?:然后|另外|还有|接着|顺便|那就?|好了|好的?|OK|Okay)[，,、。\s]*", "", t, flags=re.IGNORECASE)
    m = re.match(r"(.+?)[。．！？!?\n]", t)
    t = (m.group(1) if m else t).strip(" ，,、。")
    return t[:limit] + ("…" if len(t) > limit else "")


_CODE = re.compile(r"(`+)([^`\n]+)\1")


def without_marks(text: str, addresses: bool = False) -> str:
    """Markdown's own marks out of a reply, and its addresses unless they are wanted; what only looks like a mark
    stays: ``delete <id>``, ``a > b``, ``f(x)``, ``list[0]``, ``#2``, ``*.py``, ``logs/*``, and all of a piece of code."""
    t = re.sub(r"!?\[([^\]\n]*)\]\([^)\s]*\)", r"\1", text or "")  # [text](address)
    if not addresses:
        t = URL.sub(" ", t)
    code: list[str] = []
    t = _CODE.sub(lambda m: f"\0{code.append(m[2]) or len(code) - 1}\0", t)  # set aside: a star in it is no mark
    t = re.sub(r"^[ \t]*(?:>[ \t]?|#{1,6}[ \t]+|[*+-][ \t]+)+", "", t, flags=re.MULTILINE)  # a quote, a heading, a list
    t = re.sub(r"(?<![A-Za-z0-9*/])(\*{2,3})(?=[^\s*])(?!/\*|/[^\n*]*/\1)([^\n]*?[^\s*])\1(?![A-Za-z0-9*]|(?<=/\*\*)/)", r"\2", t)  # **bold**
    t = re.sub(r"(?<=/)\*\*([^\s*/][^\n*/]*)(?<!\s)\*\*(?![A-Za-z0-9*/])", r"\1", t)  # "**npm**/**yarn**": the second one
    t = re.sub(r"(?<![A-Za-z0-9*/])\*(?=[^\s*./])([^\n]*?[^\s*/])\*(?![A-Za-z0-9*])", r"\1", t)  # *slanted*
    t = re.sub(r"\0(\d+)\0", lambda m: code[int(m[1])], t.replace("`", ""))
    return re.sub(r"[ \t]{2,}", " ", t).strip()


def first_sentence(text: str, limit: int = 80) -> str:
    text = without_marks(text)
    m = re.search(r"^(.{4,}?(?:[。．！？]|[.!?](?=\s|$)))", text)
    s = (m.group(1) if m else text)[:limit]
    return s.strip()


ORCH = 0  # the orchestrator's session number
# Auto limit on sessions working at once ([vibe] max_parallel = "auto"). One Claude Code session with its children
# took 0.3 GB without MCP servers and 0.75 GB with the owner's (19 processes), measured 2026-12-16.
SESSION_GB = 0.75
KEEP_FREE_GB = 4.0  # left for everything else on the computer
AUTO_MIN = 2  # always allowed, whatever is free
ANSWER_MAX = 60  # an answer longer than this may be a new task: the row takes its name
IDLE_LISTED = 12  # idle sessions named in the [status] line, the last used first
START_S = 20.0  # a session started this recently may not have taken its memory yet: it is counted as if it will

ORCH_PROMPT = """You are session 0, the orchestrator of the user's voice coding sessions in AirVibe. The user \
talks to you by voice: the text is a speech transcript and may contain recognition errors; read it for meaning. \
Sessions 1, 2, 3 ... are separate coding agent sessions that do the work. Session 1 works in this directory; each session from 2 on works in its own git worktree when this is a git repository (otherwise also here), \
so it does not see what another session changed until the user merges that.

Your job is to plan, assign and report, not to do the work. Split the request into tasks and assign each one by \
putting a block in your reply:
<dispatch to="1">complete, self-contained instructions</dispatch>
Start each block with one short line naming the task (it becomes the task's title on the status board), then \
the details. A worker cannot see this conversation: say what to do, where (paths), the constraints, and how to \
check the result.

Each message starts with a [status] line: the sessions there are, what each is doing, and the number of the next new \
session. Dispatching to that number opens it.

Use as few sessions as the request needs: one for each part that is truly independent of the others (other files, and \
no part needs another's result), so that they run in parallel, also when the parts are small. Parts that touch the \
same files or build on each other go to one session. Reuse idle sessions first and open new ones only for what is left. \
Never let two sessions edit the same files at once: give dependent steps to the same session, or wait for the report. \
A busy session queues the task, and when more sessions have work than this computer runs at once, the rest wait and \
start by themselves: do not dispatch them again.

The [status] line says which session waits for an answer from the user. When the user's words answer it, pass them on, \
nothing else in the block:
<dispatch to="1" answer>the user's answer, in their words</dispatch>

Do it yourself only when it is trivial (answering from what you already know, one quick look at a file or a \
status check) or when the message carries [do it yourself]: then do the work yourself and do not dispatch.

When a worker finishes you get a message "[report from #N] ...". Tell the user in one to three short sentences \
what was done or what failed, and dispatch the next step if one is needed. Do not repeat the worker's whole output. \
While other sessions are still working, report only what has come back and wait for the rest: never redo, check \
or take over a task that a session is still working on.

When you cannot go on without a decision that only the user can make, end your reply with ONE line
[ask] <the question, one sentence> | <option 1> | <option 2>
Only for a question of your own: a session that waits for an answer has already shown its question to the user.

Your replies appear on a small overlay and may be read aloud: keep them short, no tables, and reply in the \
user's language. Say which session got which task in a few words, in that language (to an English speaker "Session 1 \
does the login page, session 2 the tests", in Chinese "1号去改登录页，2号补测试", in Japanese "1番はログイン画面、2番はテスト")."""

# added for an agent without a system prompt of its own and without Claude Code's tools (ACP)
ORCH_ACP = """

In this session you must not create, change or delete any file: what needs that goes into a <dispatch> block, also when \
it is one small edit. Shell commands are refused; read a file with your file tools, and only when the split depends on \
it: the workers look at the project themselves. Only a message that carries [do it yourself] lifts this. The blocks \
are plain text in your reply, not a tool and not a sub-agent of yours; a program reads them and starts the sessions. \
Never write a [status] or [report] line yourself. Reply in the language of the user's own words: in English when they \
speak English, whatever language the examples above are in.

The user's first message follows."""

# the examples in ORCH_PROMPT are Chinese: over ACP a command without Chinese or Japanese says so each time (Codex
# answered English commands in Chinese, and told their results in Japanese)
_CJK = re.compile("[\u3040-\u30ff\u3400-\u9fff]")
LANGUAGE = ("[language] the user's own words are not Chinese or Japanese: reply, and write the tasks, in the language of "
            "the user's last command")
_STATUS_ECHO = re.compile(r"^[ \t]*\[(?:status|language)\][^\n]*\n?", re.MULTILINE)  # a line of AirVibe's, repeated in a reply

# a block without its end tag ends where the next one starts; "answer" marks the user's answer to a session's question
_ANSWERS = r"(?:\s+answer(?:\s*=\s*[\"']?\w*[\"']?)?)"
_DISPATCH = re.compile(rf"<dispatch\s+to\s*=\s*[\"']?#?(\d{{1,3}})[\"']?{_ANSWERS}?\s*>(.*?)(?:</dispatch\s*>|(?=<dispatch\s+to\s*=))",
                       re.DOTALL | re.IGNORECASE)
_DISPATCH_FENCE = re.compile(r"^[ \t]*```[\w-]*[ \t]*\n(\s*<dispatch\s.*?</dispatch\s*>\s*)^[ \t]*```[ \t]*$",
                             re.DOTALL | re.IGNORECASE | re.MULTILINE)  # blocks put in a code fence
_ANSWER_TO = re.compile(rf"<dispatch\s+to\s*=\s*[\"']?#?(\d{{1,3}})[\"']?{_ANSWERS}\s*>(.*?)(?:</dispatch\s*>|(?=<dispatch\s+to\s*=))",
                        re.DOTALL | re.IGNORECASE)
_DISPATCH_SHOWN = re.compile(rf"<dispatch\s+to\s*=\s*[\"']?#?(\d{{1,3}})[\"']?{_ANSWERS}?\s*>(.*?)(?:</dispatch\s*>|(?=<dispatch\s+to\s*=)|$)",
                             re.DOTALL | re.IGNORECASE)
_DISPATCH_OPEN = re.compile(r"<(?:d(?:i(?:s(?:p(?:a(?:t(?:c(?:h[^>]*)?)?)?)?)?)?)?)?$", re.IGNORECASE)  # a tag still streaming in
# "0号，…" / "让0号自己做" / "你自己来" / "不用委派" / "自分でやって" / "do it yourself": the orchestrator does it
_SELF = re.compile(r"^\s*[0零〇]\s*号|(?<!\d)[0零〇]\s*号\s*(?:自己|亲自|来做|来执行|执行)|你(?:自己|亲自)(?:来|做|执行|干|弄|处理)"
                   r"|不用(?:委派|分配|派)|自分で(?:やって|実行して|やる)|do it yourself", re.IGNORECASE)
ASSIGNED = {"zh": "→ **{n}号**：{task}", "ja": "→ **{n}番**：{task}", "en": "→ **#{n}**: {task}"}


WORKER_PROMPT = """You are session {n} ({n}号), one of the user's voice coding sessions in AirVibe; the user may be away from the computer. When a decision only the user can make blocks you (a product choice, something risky or irreversible, missing access), do not guess: do what you can, then end your reply with ONE line
[ask] <the question, one sentence> | <option 1> | <option 2>
and stop. The user answers by voice ("{n}号，<answer>") and you continue. Keep your final reply short: what you did, what you found, what is left; it appears on a small overlay."""

ASK = {"zh": "{n}号在问：{q}", "ja": "{n}番から質問：{q}", "en": "Session {n} asks: {q}"}
DENIED = {"zh": "{n}号有操作被权限拦下：{what}", "ja": "{n}番の操作が権限で止められました：{what}",
          "en": "Session {n} was stopped by permissions: {what}"}
_ASK = re.compile(r"^\s*\**\[ask\]\**\s*(?P<body>.+?)\s*$", re.MULTILINE | re.IGNORECASE)


def parse_ask(text: str) -> tuple[str, list[str]] | None:
    """A worker's "[ask] question | option | option" line (the last one) -> (question, options), as plain text: the
    overlay's question line and the voice show no Markdown."""
    hits = _ASK.findall(text or "")
    if not hits:
        return None
    # bold that began in one part and ends in another leaves its stars at the edges; an address is what is asked about
    parts = [re.sub(r"^\*{2,}(?!/)|(?<!/)\*{2,}$", "", without_marks(p, addresses=True)).strip() for p in hits[-1].split("|")]
    return (parts[0], [p for p in parts[1:] if p]) if parts[0] else None


# "撤销上一步" / "撤回刚才的修改" / "1号，撤销" / "元に戻して" / "undo (that)": the whole utterance. Also as the
# speech engine mishears it ("撤销上诉。", "撤消上一部": where it went to the agent instead)
_UNDO = re.compile(
    r"^\s*(?:(?:请|帮我)?(?:撤销|撤消|撤回|回退|还原)(?:一下)?"
    r"(?:上一?[步部布不补]|上[诉速述]|刚才的?(?:修改|改动|那一步)?|最后一步)?"
    r"|(?:さっきの(?:変更)?を?)?(?:元に戻して|取り消して)|undo(?:\s+(?:that|it|the\s+last\s+(?:step|change)))?)"
    r"\s*(?:吧|了)?\s*[。．.!！]*\s*$", re.IGNORECASE)
UNDONE = {"zh": "已撤销{n}号上一步：恢复 {r} 个文件，删除 {d} 个新建文件（命令行做的改动撤不了）",
          "zh-Hant": "已復原{n}號上一步：還原 {r} 個檔案，刪除 {d} 個新建檔案（命令列做的改動無法復原）",
          "ja": "{n}番の直前の変更を戻しました：復元 {r} 件、新規ファイル削除 {d} 件（コマンドでの変更は対象外）",
          "en": "Undid session {n}'s last step: {r} file(s) restored, {d} new file(s) removed (shell changes are not covered)"}
# Only edits through Claude Code's Edit / Write tools have backups (airvibe.undo): say what to do about the rest.
NOTHING = {"zh": "没有找到可撤销的修改。用命令行改的文件撤销不了，请用 git 退回",
           "zh-Hant": "沒有找到可復原的修改。用命令列改的檔案無法復原，請用 git 還原",
           "ja": "戻せる変更が見つかりません。コマンドで変えたファイルは戻せないので、git で戻してください",
           "en": "Nothing to undo found. Files changed by shell commands cannot be undone here: use git to go back"}
BUSY_UNDO = {"zh": "{n}号还在执行，等它停下再撤销", "ja": "{n}番は実行中です。止まってから戻してください",
             "en": "Session {n} is still working: undo once it stops"}


FULL = {"zh": "已经有 {max} 个会话了，先关掉几个再开新的", "zh-Hant": "已經有 {max} 個會話了，先關掉幾個再開新的",
        "ja": "セッションはすでに {max} 個あります。いくつか閉じてから新しく開いてください",
        "en": "There are already {max} sessions: close some before opening a new one"}


def parse_undo(text: str, known: Collection[int] = ()) -> tuple[bool, int | None] | None:
    """An undo command -> (True, session number or None for "whichever changed files last"); else None."""
    text = _tight(text or "")
    m = _ADDRESS.match(text)
    n = _num(m) if m else None
    if not _is_session(n, known) or not _UNDO.match(text[m.end() if m else 0:]):
        return None
    return True, n


RESTORE = {"zh": "上次还有 {count} 个任务没做完（{n}号：{task}…）。说「恢复任务」接着做",
           "ja": "前回の未完了タスクが {count} 件あります（{n}番：{task}…）。「タスクを再開」で続けます",
           "en": "{count} task(s) were unfinished when AirVibe stopped (#{n}: {task}…). Say \"resume tasks\" to continue"}
# the agent behind the sessions changed (airvibe setup --agent, or the config) since the sessions were saved
SWITCHED = {"zh": "会话的后端从 {old} 换成了 {new}：之前的会话不再接着用，从新会话开始",
            "ja": "セッションのエージェントが {old} から {new} に変わりました：前のセッションは引き継がず、新しく始めます",
            "en": "Sessions now run on {new} instead of {old}: earlier sessions are not continued, starting fresh"}
BACKEND_TITLES = {"claude": "Claude Code", "orca": "Orca", "codex": "Codex", "gemini": "Gemini CLI",
                  "antigravity": "Antigravity", "dsh": "DSH", "t3code": "T3 Code"}
RESUMED = {"zh": "已重新派出 {count} 个没做完的任务", "ja": "未完了タスク {count} 件を再開しました",
           "en": "Handed out {count} unfinished task(s) again"}
_RESUME = re.compile(r"^\s*(?:恢复任务|继续(?:没做完|未完成)的?任务|タスクを再開(?:して)?|resume(?:\s+the)?\s+tasks?)\s*[。．.!！]*\s*$",
                     re.IGNORECASE)

BUDGET = {"zh": "订阅额度用到 {pct} 了（{window}），注意节省", "ja": "プランの利用量が {pct} です（{window}）",
          "en": "Plan usage is at {pct} ({window})"}

# session 0 gave a task out again that had just failed because the agent cannot run (quota, sign-in, a crash)
NOT_AGAIN = {"zh": "没有再派「{task}」：{name} 刚才没能跑起来。要再试就说一声",
             "zh-Hant": "沒有再派「{task}」：{name} 剛才沒能跑起來。要再試就說一聲",
             "ja": "「{task}」はもう一度渡していません：{name} が動かなかったためです。再試行するときは言ってください",
             "en": "Not handed out again: {task}. {name} could not run just now; say so to try again"}
PAUSED = {"zh": "额度快用完了（{window} {pct}），暂停派新活：{task}",
          "ja": "利用上限が近いため（{window} {pct}）新しい依頼を止めました：{task}",
          "en": "Plan usage nearly used up ({window} {pct}): not handing out {task}"}


def parse_dispatch(text: str) -> list[tuple[int, str]]:
    """The tasks the orchestrator handed out in its reply: [(session, instructions)]; a block written twice counts once."""
    tasks: dict[tuple[int, str], str] = {}
    for n, body in _DISPATCH.findall(text or ""):
        if body.strip():
            tasks.setdefault((int(n), same_task(body)), body.strip())
    return [(n, body) for (n, _), body in tasks.items()]


def parse_answers(text: str) -> set[tuple[int, str]]:
    """The blocks with the user's answer to a session's question (``<dispatch to="1" answer>``): {(session, same_task)}.
    A session may get a new task in the same reply, before or after its answer."""
    return {(int(n), same_task(body)) for n, body in _ANSWER_TO.findall(text or "")}


def alike(a: str, b: str) -> bool:
    """Two tasks that ask for the same, perhaps in other words."""
    return difflib.SequenceMatcher(None, same_task(a)[:600], same_task(b)[:600], autojunk=False).ratio() > 0.7


def same_task(text: str) -> str:
    """A task's words without its line breaks and spacing, to tell whether two are the same."""
    return " ".join(text.split())


def show_dispatch(text: str, lang: str = "zh") -> str:
    """The orchestrator's reply for the overlay: each dispatch block becomes one line naming the session."""
    tpl = ASSIGNED.get(lang, ASSIGNED["en"])

    def one(m: re.Match) -> str:
        body = re.sub(r"\s+", " ", m.group(2)).strip()
        return tpl.format(n=m.group(1), task=body[:80] + ("…" if len(body) > 80 else ""))

    text = _STATUS_ECHO.sub("", text or "")
    return _DISPATCH_OPEN.sub("", _DISPATCH_SHOWN.sub(one, _DISPATCH_FENCE.sub(r"\1", text)))


class VibeHub(OrcaVoice):
    def __init__(self, settings: VibeSettings, emit: Callable[[dict], None], lang: str = "zh",
                 exe=None, speak_fn: Callable[[str, str], None] | None = None,
                 notify: Callable[[str], bool] | None = None, typer: Callable[[str], bool] | None = None,
                 undo_dir: Path | None = None, state_path: Path | None = None, talk: Talk | None = None) -> None:
        self.settings = settings
        self.emit = emit
        self.lang = lang
        self.exe = exe
        self.agents: dict[int, AnyAgent] = {}
        self.current = 1
        self.status: dict[int, dict] = {}
        self._latin = False  # the last command to session 0 had no Chinese or Japanese in it (ACP)
        self._speak_fn = speak_fn  # tests: gets each line that would be read, instead of the voice
        # AirVibe's only voice (airvibe.talk): conversation mode and the "播报" lines, one at a time
        self.talk = talk if talk is not None else Talk(TalkSettings(), emit, lang=lang)
        # the "播报" switch said by voice; the server also keeps it in settings.json and tells the overlay
        self.on_announce: Callable[[bool], None] = self.talk.set_announce
        self._notify = notify  # phone message while the user is away (airvibe.notify.Notifier)
        self._type = typer  # types dictation into the focused window (airvibe.dictate.type_text)
        # no dictation key now (the one-key set-up): "输入…" / "type …" at the start dictates without a separator
        self.loose_type: Callable[[], bool] = lambda: False
        # [vibe] overlay_done_max as it is now (the server's; the settings window can change it)
        self.done_default: Callable[[], int] = lambda: OVERLAY_DONE_MAX
        # file backups for "撤销上一步" (airvibe.undo); None = no undo. Orca chats run without AirVibe's backup hook,
        # so there "撤销…" goes to the chat as an ordinary command instead of finding nothing to put back.
        self.undo_dir = undo_dir if settings.driver != "orca" else None
        self.state_path = state_path  # sessions and unfinished tasks survive a restart (vibe_state.json)
        self._saved = ""
        self.resume_ids: dict[int, str] = {}  # conversations to continue, from before the restart
        self.unfinished: list[tuple[int, str]] = []  # tasks that were handed out or queued when AirVibe stopped
        self.shots: list[bytes] = []  # screenshots waiting for the next command
        self.orca = settings.driver == "orca"  # sessions are Orca chats and bots (airvibe.orca_driver)
        self._workdir_told = False  # the note on the agent's folder (no project folder chosen) was shown
        self.targets: dict[int, OrcaTarget] = {}  # with Orca: which chat or bot each session number is
        # sessions run by another coding agent through ACP: session number -> agent name (airvibe.acp_agent)
        self.backends: dict[int, str] = {}
        self._fell_back: set[int] = set()  # moved to acp_fallback near the plan's limit (back to Claude after)
        self._acp_cmds = {} if self.orca else agent_commands(settings.acp_agents)
        self._acp_spoken: dict[str, str] | None = None
        self._orca_cli = OrcaCli(settings.orca_cli) if self.orca else None
        self._orca_names = OrcaTargets(self._orca_cli, settings.orca_aliases) if self._orca_cli else None
        self._hub = settings.orca_hub.strip() if self.orca else ""  # Orca bot that is session 0
        if self.zero_first:
            self.current = ORCH
        self.assigned: dict[int, list[str]] = {}  # tasks the orchestrator gave a worker, oldest first
        self.handed: set[tuple[int, str]] = set()  # what session 0 gave out since the user's last command to it
        # what failed since then because the agent could not run: its task, the agent, and whether that agent cannot run
        # anything now (no quota, not signed in)
        self.failed: list[tuple[str, str, bool]] = []
        self.queued: dict[int, list[str]] = {}  # waiting for that worker to finish its current task
        self.reports: list[str] = []  # workers' results waiting for the orchestrator to be free
        self._told: list[str] = []  # reports session 0 is working on
        self._untold: list[str] = []  # ... and those it could not take because it could not run: told when it can
        self._answers: set[int] = set()  # sessions whose next message answers the question they asked
        self._starting: set[int] = set()  # a send is on its way (the agent is not busy yet)
        self._started: dict[int, float] = {}  # when each session last got a task (monotonic), for the auto limit
        self._tasks: set[asyncio.Task] = set()
        self._report_timer: asyncio.TimerHandle | None = None
        self._idle: dict[int, asyncio.TimerHandle] = {}  # when an idle session's process ends (_release)
        self.usage: dict[str, float] = {}  # plan usage per window (five_hour, seven_day), from Claude Code
        self._warned_usage = False
        # what waits on the user, for the overlay's ❓ notice and the ask sound (airvibe.waiting)
        self.waiting = WaitList(emit, state_path.parent / "vibe_asks.log" if state_path else None)
        self._init_orca_voice()  # with Orca: what waits for the user, read out and answered by voice (orca_voice)
        self._load_state()

    MAX_SHOTS = 5

    def _speak(self, text: str, lang: str, kind: str = "", own: bool = False) -> None:
        """AirVibe's spoken lines (digests, questions, confirmations) on AirVibe's one voice, queued behind whatever
        is being read, never over it; read only with "播报" on, or (``own``: it answers the user's command) in
        conversation mode. In conversation mode a question that waits for an answer is followed by listening, and
        the next command answers it (orca_voice). ``kind``: a newer line of the same kind replaces a queued one."""
        if self._speak_fn is not None:
            if self.talk.may_say(own):
                self._speak_fn(text, lang)
            return
        self.talk.say(text, listen=self.answer_to is not None, kind=kind, own=own)

    @property
    def orchestrating(self) -> bool:
        """Session 0 plans and hands out work, on Claude Code or the ACP agent that runs the sessions
        (``agent``). Not with Orca, whose own orchestration does that, nor with T3 Code."""
        return self.settings.orchestrator and self.settings.driver != "orca" and self._default_agent() != T3CODE

    def _default_agent(self) -> str:
        """``[vibe] agent``: the ACP agent every new session runs on ("" = Claude Code)."""
        name = (self.settings.agent or "").strip().lower()
        return name if name and name not in ("claude", "claude_code") and name in self._acp_cmds else ""

    @property
    def zero_first(self) -> bool:
        """A command that names no session goes to session 0: AirVibe's orchestrator, or with Orca the hub bot
        (``orca_hub``), which decides which bot, chat or worker takes it."""
        return self.orchestrating or bool(self._hub)

    def add_shot(self, jpeg: bytes) -> None:
        """A screenshot to send with the next command (the oldest goes when there are too many)."""
        self.shots = [*self.shots, jpeg][-self.MAX_SHOTS:]
        self.emit({"type": "vibe_shots", "count": len(self.shots)})

    def clear_shots(self) -> None:
        self.shots = []
        self.emit({"type": "vibe_shots", "count": 0})

    def _agent(self, n: int) -> AnyAgent:
        if n not in self.agents and self._orca_cli:
            hub = OrcaTarget("bot", self._hub) if n == ORCH and self._hub else None
            target = self.targets.setdefault(n, hub or OrcaTarget("chat", ""))
            shots = self.state_path.parent / "vibe_shots" if self.state_path else None
            agent = OrcaAgent(self._orca_cli, lambda ev, n=n: self._on_event(n, ev), workspace=self.settings.cwd,
                              target=target, shot_dir=shots, agent=self.settings.orca_agent.strip() or "claude")
            if n in self.resume_ids:
                agent.resume_id = self.resume_ids.pop(n)
            self.agents[n] = agent
            self.status[n] = {"agent": n, "state": "idle", "summary": "", "tool": "", "worktree": "",
                              "target": target.name}
        if n == ORCH and n in self.agents and self.orchestrating and not self._works(n) \
                and self.backends.get(n, "") != self._default_agent():  # ``agent`` was changed: session 0 follows it
            self._spawn(self.agents.pop(n).close())
            self.backends.pop(n, None)
            self.resume_ids.pop(n, None)
        if n not in self.agents and n not in self.backends and self._default_agent():
            self.backends[n] = self._default_agent()  # [vibe] agent: Codex, Gemini, ... instead of Claude Code
        if n not in self.agents and n != ORCH and n not in self.backends and self._fallback():
            self.backends[n] = self._fallback()  # a new session while the plan is nearly used up
            self._fell_back.add(n)
        name = self.backends.get(n, "")
        if n not in self.agents and name == T3CODE and name in self._acp_cmds:  # a T3 Code thread (airvibe.t3_driver)
            shots = self.state_path.parent / "vibe_shots" if self.state_path else None
            self.agents[n] = T3Agent(self.settings, lambda ev, n=n: self._on_event(n, ev),
                                     T3Cli(resolve(self._acp_cmds[name]) or ["t3"]), shot_dir=shots)
            if n in self.resume_ids:
                self.agents[n].resume_id = self.resume_ids.pop(n)
            self.status[n] = {"agent": n, "state": "idle", "summary": "", "tool": "", "worktree": "", "backend": name}
        if n not in self.agents and name in self._acp_cmds:
            cmd = with_model(name, self._acp_cmds[name], self.settings.gemini_model)
            wt = self._worktree(n)
            orch = n == ORCH and self.orchestrating
            acp = AcpAgent(self.settings, lambda ev, n=n: self._on_event(n, ev), name, cmd,
                           system_prompt=ORCH_PROMPT + ORCH_ACP if orch else WORKER_PROMPT.format(n=n),
                           permissions=self.settings.acp_permissions, worktree=wt)
            if orch:
                acp.wrap, acp.plans = self._orch_message, lambda text: not self._hands_on(text)
            self.agents[n] = acp
            if n in self.resume_ids:
                self.agents[n].resume_id = self.resume_ids.pop(n)
            self.status[n] = {"agent": n, "state": "idle", "summary": "", "tool": "", "worktree": wt, "backend": name}
        if n not in self.agents:
            wt = self._worktree(n)
            orch = n == ORCH and self.orchestrating
            claude = VibeAgent(self.settings, lambda ev, n=n: self._on_event(n, ev), exe=self.exe, worktree=wt,
                               system_prompt=ORCH_PROMPT if orch else WORKER_PROMPT.format(n=n),
                               extra_settings=hook_settings(self.undo_dir) if self.undo_dir else "")
            if orch:
                claude.wrap = self._orch_message
            self.agents[n] = claude
            if n in self.resume_ids:
                self.agents[n].resume_id = self.resume_ids.pop(n)
            self.status[n] = {"agent": n, "state": "idle", "summary": "", "tool": "", "worktree": wt}
        return self.agents[n]

    def _worktree(self, n: int) -> str:
        """Session 1 works in the project itself; parallel sessions get their own worktree so two agents editing the
        same repository never trample each other's files."""
        return f"vibe-{n}" if n > 1 and self.settings.worktrees and in_git_repo(self.settings.cwd) else ""

    def _on_event(self, n: int, ev: dict) -> None:
        st = self.status.setdefault(n, {"agent": n, "state": "idle", "summary": "", "tool": ""})
        t = ev["type"]
        if t == "vibe_done" and sign_in_error(ev.get("result", "")):  # a failure, said in the UI language
            from .models import ui_lang

            lang = ui_lang(self.lang)
            text = SIGN_IN.get(lang, SIGN_IN["en"]).format(msg=" ".join(str(ev["result"]).split()))
            ev = {**ev, "ok": False, "result": text}
            if (a := self.agents.get(n)) and a.last_result:
                a.last_result = text
        orch = n == ORCH and self.orchestrating
        dispatched: list[tuple[int, str]] = []
        answers: set[tuple[int, str]] = set()  # the blocks that pass the user's answer to a session
        read = False  # conversation mode reads this reply aloud
        if orch and t == "vibe_text":
            ev = {**ev, "text": show_dispatch(ev["text"], self.lang)}
        elif orch and t == "vibe_done":
            a = self.agents.get(n)
            final = a.last_result if a else ev["result"]
            # blocks from the whole turn: a Stop hook may have asked for a second reply after them
            whole = a.turn_text if a else ""
            whole = whole if final in whole else whole + "\n" + final
            dispatched, answers = parse_dispatch(whole), parse_answers(whole)
            shown = show_dispatch(ev["result"], self.lang)
            named = parse_dispatch(final)
            if unnamed := [d for d in dispatched if d not in named]:  # the final reply leaves them out: add them
                blocks = "".join(f'<dispatch to="{k}">{task}</dispatch>\n' for k, task in unnamed)
                shown = shown.rstrip() + "\n" + show_dispatch(blocks, self.lang).rstrip()
            ev = {**ev, "result": shown}
        if t == "vibe_limits":
            self.usage.update({k: float(w["utilization"]) for k, w in (ev.get("windows") or {}).items()
                               if isinstance(w, dict) and w.get("utilization") is not None})
            top, window = self._usage_top()
            warn = self.settings.budget_warn
            if warn and top >= warn and not self._warned_usage:  # once, when it crosses; again after it drops
                self._warned_usage = True
                text = BUDGET.get(self.lang, BUDGET["en"]).format(window=window, pct=f"{top:.0%}")
                self.emit({"type": "vibe_budget", "pct": round(top, 3), "window": window, "text": text})
                if self._notify:
                    self._notify(f"{PRODUCT} · " + text)
            elif warn and top < warn:
                self._warned_usage = False
        if t == "vibe_session" and "worktree" in ev:  # an ACP agent: "" when git could not make one
            st["worktree"] = ev["worktree"]
        if t == "vibe_state":
            st["state"] = ev["state"]
        elif t == "vibe_user" and ev["text"].startswith("[report from"):  # workers reporting: not a new task for 0
            st.update(tool="")
        elif t == "vibe_user":
            if st.pop("asking", None) is not None:  # answered (or moved on): the overlay's ❓ goes
                self.emit({"type": "vibe_ask_settled", "key": f"agent:{n}", "agent": n})
            self.waiting.settle(f"agent:{n}")
            st.update(summary=ev["text"][:80], tool="")
            label = task_label(ev["text"])
            answer = n in self._answers and len(ev["text"]) <= ANSWER_MAX  # "the third option" is not a new task
            self._answers.discard(n)
            if (len(label) >= 8 and not answer) or not st.get("task"):  # "好了，继续" keeps the label of the real task
                st["task"] = label
        elif t == "vibe_tool":
            st["tool"] = f"{ev['name']}: {ev.get('detail', '')}".strip(": ")
        elif t == "vibe_done":
            # "ended": the overlay lists only the most recently finished sessions (overlay_done_max)
            st.update(summary=first_sentence(ev["result"]), tool="", ok=ev.get("ok", True), ended=round(time.time(), 3))
            read = self.talk.reply(n, ev["result"])  # conversation mode: the whole reply (spoken form), not a digest
            if not read:
                tpl = DIGEST if ev.get("ok", True) else DIGEST_FAIL
                self._speak(tpl.get(self.lang, tpl["en"]).format(n=n, summary=st["summary"]), self.lang, kind=f"done:{n}")
        agent = self.agents.get(n)
        asking = None
        # a session stopped to ask (session 0 too, before it hands the work out), or permissions stopped it: of session
        # 0 only over ACP, while it does something itself
        if t == "vibe_done":
            ask = parse_ask(agent.last_result if agent and agent.last_result else ev.get("result", ""))
            if ask:
                st["asking"] = ask[0]
                asking = {"type": "vibe_ask", "agent": n, "kind": "question", "question": ask[0], "options": ask[1]}
                if ev.get("denied"):  # refused in the same turn: said with the question, not dropped
                    asking["denied"] = list(ev["denied"])
            elif ev.get("denied") and (not orch or n in self.backends):
                asking = {"type": "vibe_ask", "agent": n, "kind": "permission", "question": "; ".join(ev["denied"]),
                          "options": []}
                if n in self.backends:  # over ACP the refusal ended the turn: its task waits for the answer (Claude
                    st["asking"] = asking["question"]  # Code goes on after one and reports what it did)
        self.emit({**ev, "agent": n})
        if asking:
            self._ask(n, asking, quiet=t == "vibe_done" and read)
        if t in ("vibe_state", "vibe_user", "vibe_tool", "vibe_done", "vibe_error"):
            self._board()
        if orch and t == "vibe_done":
            # the answers first: a new task may give a session that waits to another agent (_near_limit), and its question with it
            for k, task in sorted(dispatched, key=lambda d: (d[0], same_task(d[1])) not in answers):
                if k == ORCH:
                    continue
                if (k, same_task(task)) in answers and self.status.get(k, {}).get("asking"):
                    self._pass_answer(k, task)
                    continue
                if self._just_failed(k, task):
                    self.emit({"type": "vibe_error", "agent": ORCH, "error": NOT_AGAIN.get(self.lang, NOT_AGAIN["en"]).format(
                        task=task_label(task, 30), name=self._title(self.backends.get(k) or self._default_agent()))})
                    continue
                if (k, same_task(task)) in self.handed:  # it repeats a block of an earlier reply
                    log.info("session 0 repeated a task of session %s: not handed out again", k)
                    continue
                self.handed.add((k, same_task(task)))
                self.assign(k, task)
            self.reports, self._told, self._untold = self._untold + self.reports, [], []
            self._flush_reports()
        elif n == ORCH and t == "vibe_error" and agent and not agent.busy:
            if self._told:
                self._untold, self._told = self._told, []
            else:  # another turn failed: the reports that waited for its end are still to be told
                self._flush_reports()
        elif n != ORCH and (t == "vibe_done" or (t == "vibe_error" and agent and not agent.busy)):
            if st.get("asking"):  # waiting for the user's answer: the task is not done, nothing to report yet
                pass
            elif self.assigned.get(n) and not self.orchestrating:  # "恢复任务" with session 0 off: no one to report to
                self.assigned[n].pop(0)
            elif self.assigned.get(n):  # a task from the orchestrator ended: report back
                task = self.assigned[n].pop(0)
                if t == "vibe_done":
                    head = "done" if ev.get("ok", True) else "failed"
                    body = (agent.last_result if agent else ev.get("result", ""))[:2000]
                else:
                    head, body = "failed", ev.get("error", "")
                    if n in self.backends:  # no quota, signed out, crashed: the user decides what to do about it
                        self.failed.append((task, self.backends[n], ev.get("code") in ("agent_quota", "agent_login", "agent_missing")))
                        body += "\nThe agent could not run. Tell the user why; do not hand this task out again unless they say so."
                self.reports.append(f"[report from #{n}] ({head}) task: {task_label(task, 60)}\nresult: {body}")
                self.emit({"type": "vibe_report", "from": n, "to": ORCH, "ok": head == "done", "task": task_label(task, 60)})
                self._flush_reports()
            self.start_waiting()
        if t == "vibe_error" and n in self.backends and agent and not agent.busy:
            self._speak(DIGEST_FAIL.get(self.lang, DIGEST_FAIL["en"]).format(n=n), self.lang, kind=f"done:{n}")
        if t in ("vibe_done", "vibe_error"):
            self._idle_later(n)
        if (t == "vibe_done" and not asking) or (t == "vibe_error" and agent and not agent.busy):
            self._maybe_notify(n, t, ev)
        if t == "vibe_done" and ev.get("needs_you") and self.orca:  # a chat AirVibe talks to stopped for the user
            self._spawn(self._poll_now())

    def _just_failed(self, k: int, task: str) -> bool:
        """Session 0 hands out by itself what just failed because the agent could not run (or more work for it)."""
        name = self.backends.get(k) or self._default_agent()
        return any(name == agent and (down or alike(task, old)) for old, agent, down in self.failed)

    @staticmethod
    def _title(name: str) -> str:
        return BACKEND_TITLES.get(name or "claude", name)

    def _ask(self, n: int, ev: dict, quiet: bool = False) -> None:
        """Bring a worker's question (or a permission stop) to the user: overlay, voice, phone. ``quiet``: the
        reply that asks it is being read aloud already (conversation mode)."""
        tpl = ASK if ev["kind"] == "question" else DENIED
        text = tpl.get(self.lang, tpl["en"]).format(n=n, q=ev["question"], what=ev["question"])
        if ev.get("options"):
            text += "（" + " / ".join(ev["options"]) + "）"
        if ev.get("denied"):
            text += " " + DENIED.get(self.lang, DENIED["en"]).format(n=n, what="; ".join(ev["denied"]))
        self.emit({**ev, "text": text, "key": f"agent:{n}"})
        if not self.waiting.open(f"agent:{n}", "session", str(n), text):  # already listed: shown, not again
            return
        if not quiet:  # quiet: the reply that asks it is being read aloud, which says it already
            self._speak(site_names(text), self.lang, kind=f"ask:{n}")
            self._chime([f"agent:{n}"])  # "播报" off: a short sound instead, once per burst
        if self._notify:
            self._notify(f"{PRODUCT} · " + text)

    def _chime(self, keys: list[str]) -> None:
        """The ask sound for entries new in the waiting list, and a line per entry in its log."""
        played = self.talk.ask_chime()
        why = ("" if played else "quiet hours" if self.talk.quiet() else "播报 on: read instead" if self.talk.reads_asks()
               else "voice held" if self.talk.in_call() else "no sound set" if self.talk.chime is None
               else "volume 0 or muted" if self.talk.volume("ask") <= 0 else "same burst")
        self.waiting.chimed(keys, played, why)

    def _in_flight(self) -> bool:
        """Work the orchestrator handed out is still going: assigned, queued, starting, or a report waits."""
        return bool(any(self.assigned.values()) or any(self.queued.values()) or self.reports or self._starting
                    or any(a.busy for k, a in self.agents.items() if k != ORCH))

    def _maybe_notify(self, n: int, t: str, ev: dict) -> None:
        """Phone message: any failure; otherwise each finished turn, or with the orchestrator on only its
        summary once the whole job is done (no hand-off, queue or report left), so one request = one message."""
        if not self._notify:
            return
        ok = t == "vibe_done" and ev.get("ok", True)
        if ok and self.orchestrating and (n != ORCH or self._in_flight()):
            return
        detail = first_sentence(ev.get("result") or "", 140) if t == "vibe_done" else str(ev.get("error", ""))[:140]
        tpl = DIGEST if ok else DIGEST_FAIL
        text = tpl.get(self.lang, tpl["en"]).format(n=n, summary=detail)
        if not ok and detail:
            text += " " + detail
        self._notify(f"{PRODUCT} · " + text.strip())

    # ---- surviving a restart ----
    @property
    def backend(self) -> str:
        """What runs the sessions: Orca, or the agent of ``[vibe] agent`` ("claude" = Claude Code)."""
        return "orca" if self.orca else (self._default_agent() or "claude")

    def _load_state(self) -> None:
        if not self.state_path or not self.state_path.exists():
            return
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        old = data.get("backend") or ""
        if old and old != self.backend:
            # Saved on another backend: its conversations, board and tasks belong there (session 0 would go on
            # telling of the old agent), so nothing is continued; said once, then the state is the new one's.
            title = BACKEND_TITLES.get
            self.emit({"type": "vibe_restore", "count": 0, "text": SWITCHED.get(self.lang, SWITCHED["en"]).format(
                old=title(old, old), new=title(self.backend, self.backend))})
            self._save_state()
            return
        self.resume_ids = {int(k): v for k, v in (data.get("sessions") or {}).items() if v}
        if self.orca:
            self.targets = {int(k): OrcaTarget(*v[:3]) for k, v in (data.get("targets") or {}).items()
                            if isinstance(v, list) and len(v) >= 3}
            if self._hub and self.targets.get(ORCH, OrcaTarget("bot", self._hub)).name != self._hub:
                self.targets.pop(ORCH)  # the hub bot changed in config: session 0 follows it
                self.resume_ids.pop(ORCH, None)
        self.backends = {int(k): v for k, v in (data.get("backends") or {}).items() if v in self._acp_cmds}
        self._fell_back = {int(k) for k in data.get("fell_back") or [] if int(k) in self.backends}
        self.unfinished = [(int(n), t) for n, t in data.get("assigned", []) + data.get("queued", [])]
        if self.orca and self.settings.orca_poll_s:  # Orca's next look forgets what is gone (orca_poll)
            self.waiting.restore(data.get("waiting"))  # listed before the restart: shown again without a sound
        for n, task in self.status_from(data):
            self.status[n] = task
        if self.unfinished:
            first = self.unfinished[0]
            self.emit({"type": "vibe_restore", "count": len(self.unfinished),
                       "text": RESTORE.get(self.lang, RESTORE["en"]).format(
                           count=len(self.unfinished), n=first[0], task=task_label(first[1], 30))})

    @staticmethod
    def status_from(data: dict) -> list[tuple[int, dict]]:
        """The board as it was (idle now), so the sessions show up before anyone talks to them."""
        return [(int(n), {"agent": int(n), "state": "idle", "summary": st.get("summary", ""), "tool": "",
                          "task": st.get("task", ""), "worktree": st.get("worktree", ""),
                          **({"target": st["target"]} if st.get("target") else {}),
                          **({"backend": st["backend"]} if st.get("backend") else {})})
                for n, st in (data.get("status") or {}).items()]

    def _save_state(self) -> None:
        if not self.state_path:
            return
        data = {
            "backend": self.backend,
            "sessions": {str(n): a.session_id or self.resume_ids.get(n, "") for n, a in self.agents.items()}
            | {str(n): sid for n, sid in self.resume_ids.items() if n not in self.agents},
            "assigned": [[n, t] for n, ts in self.assigned.items() for t in ts],
            "queued": [[n, t] for n, ts in self.queued.items() for t in ts]
            + [[n, t] for n, t in self.unfinished],
            "status": {str(n): {k: st.get(k, "") for k in ("task", "summary", "worktree", "target", "backend")}
                       for n, st in self.status.items()},
        }
        if self.backends:
            data["backends"] = {str(n): b for n, b in self.backends.items()}
            data["fell_back"] = sorted(self._fell_back)
        if self.targets:
            data["targets"] = {str(n): [t.kind, t.name, t.session] for n, t in self.targets.items() if t.name or t.session}
        if self.waiting.keys:
            data["waiting"] = self.waiting.keys
        text = json.dumps(data, ensure_ascii=False)
        if text == self._saved:
            return
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(self.state_path)
            self._saved = text
        except OSError:
            log.warning("could not save %s", self.state_path, exc_info=True)

    def resume_tasks(self) -> int:
        """"恢复任务": hand the tasks that were unfinished at the restart out again."""
        tasks, self.unfinished = self.unfinished, []
        for n, task in tasks:
            self.assign(n, "[note] AirVibe restarted while this task was in progress: check what is already done "
                           "before continuing.\n\n" + task)
        self._board()
        return len(tasks)

    def _board(self) -> None:
        """The status board; each session also says how many tasks wait for it and how many it owes a report."""
        self._save_state()
        agents = [{**st, "queued": len(self.queued.get(n, [])), "assigned": len(self.assigned.get(n, []))}
                  for n, st in self.status.items()]
        self.emit({"type": "vibe_board", "current": self.current, "agents": agents,
                   "orchestrator": self.zero_first, "driver": self.settings.driver})

    # ---- orchestrator ----
    def _orch_message(self, text: str) -> str:
        """What session 0 gets for a command: the workers' state first, and whether to do it itself."""
        parts = []
        sessions = sorted({1, *self.known} - {ORCH})
        idle = [k for k in sessions if not self._works(k) and not self.queued.get(k)
                and not self.status.get(k, {}).get("asking")]
        idle.sort(key=lambda k: -self.status.get(k, {}).get("ended", 0))  # only the last used ones are named
        for k in sessions:
            if k in idle[IDLE_LISTED:]:
                continue
            st, busy = self.status.get(k, {}), self._works(k)
            waits = not busy and bool(st.get("asking"))  # its task is not done
            line = (f"#{k}" + (f" [{st['backend']}]" if st.get("backend") else "")
                    + f" {'working' if busy else 'waiting for an answer from the user' if waits else 'idle'}")
            if st.get("task"):
                line += f" ({'on' if busy or waits else 'last'}: {st['task']})"
            if self.queued.get(k):
                line += f", {len(self.queued[k])} queued"
            parts.append(line)
        if len(idle) > IDLE_LISTED:
            parts.append(f"{len(idle) - IDLE_LISTED} more idle")
        new = self._next_free()
        parts.append(f"next new session: #{max(new, 2)}" if new not in self.known else "no new session: all numbers are in use")
        head = "[status] " + "; ".join(parts)
        top, window = self._usage_top()
        if self._budget("stop"):
            head += (f"\n[budget] the plan's {window} usage limit is nearly used up ({top:.0%}): do not dispatch "
                     "anything new; answer briefly and tell the user work is paused until it resets")
        elif self._fallback():
            head += (f"\n[budget] plan usage {window} at {top:.0%}: the workers now run on {self._fallback()} (another "
                     "coding agent, outside the plan); give each one a complete, self-contained task")
        elif self._budget("tight"):
            head += (f"\n[budget] plan usage {window} at {top:.0%}: keep tasks small and use one worker at a time "
                     "(dispatch the next step after the report)")
        if self._hands_on(text):
            head += "\n[do it yourself]"
        if ORCH in self.backends:
            if not text.startswith("[report from"):  # the reports are told in the language of the last command
                self._latin = not _CJK.search(text)
            if self._latin:
                head = LANGUAGE + "\n" + head
        return head + "\n" + text

    @staticmethod
    def _hands_on(text: str) -> bool:
        """The user tells session 0 to do this one itself."""
        return not text.startswith("[report from") and bool(_SELF.search(text))

    def _spawn(self, coro) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _start(self, n: int, text: str, track: bool = True) -> None:
        agent = self._agent(n)
        if track:
            self.assigned.setdefault(n, []).append(text)
        self._starting.add(n)
        self._started[n] = time.monotonic()

        async def go() -> None:
            try:
                await agent.send(text)
            except Exception as e:  # the worker could not start: report it, keep the hub going
                log.warning("session %s could not start", n, exc_info=True)
                self._on_event(n, {"type": "vibe_error", "error": f"could not start: {e}"})
            finally:
                self._starting.discard(n)

        self._spawn(go())
        self._board()

    def _works(self, n: int) -> bool:
        a = self.agents.get(n)
        return n in self._starting or bool(a and a.busy)

    def _room(self) -> bool:
        """One more session may start working now (``max_parallel``; near the plan's limit only one works)."""
        working = [k for k in {*self.agents, *self._starting} if k != ORCH and self._works(k)]
        if self._budget("tight") and not self._fallback():
            return not working
        limit = max_parallel(self.settings.max_parallel)
        if limit:
            return len(working) < limit
        if len(working) < AUTO_MIN:
            return True
        now = time.monotonic()
        young = sum(now - self._started.get(k, -START_S) < START_S for k in working)
        return ram_free_now() - SESSION_GB * (young + 1) >= KEEP_FREE_GB

    def start_waiting(self) -> None:
        """Start waiting tasks, oldest first, as far as their session is free and one more may work. A session
        that waits for the user's answer keeps its queue until it has it."""
        for n in list(self.queued):
            if not self.queued[n]:
                del self.queued[n]
            elif not self._works(n) and not self.status.get(n, {}).get("asking") and self._room():
                self._start(n, self.queued[n].pop(0))

    IDLE_RELEASE_S = 600.0  # a session idle this long gives its agent process (0.2-0.7 GB) back

    def _idle_later(self, n: int) -> None:
        if timer := self._idle.pop(n, None):
            timer.cancel()
        with contextlib.suppress(RuntimeError):  # no event loop (tests that only feed events)
            self._idle[n] = asyncio.get_running_loop().call_later(self.IDLE_RELEASE_S, lambda: self._spawn(self._release(n)))

    async def _release(self, n: int) -> None:
        """End the process of a session that has been idle; its next command continues the conversation. Not while it
        works, waits for an answer or has tasks to come; Orca and T3 Code keep their own processes."""
        self._idle.pop(n, None)
        release = getattr(self.agents.get(n), "release", None)
        if release is None or self._works(n):  # the end of its work sets the time again
            return
        if (self.status.get(n, {}).get("asking") or f"agent:{n}" in self.waiting.keys or self.queued.get(n)
                or self.assigned.get(n) or (n == ORCH and self._in_flight())):
            self._idle_later(n)
        elif await release():
            log.info("session %s idle for %.0f s: its process ended, the conversation stays", n, self.IDLE_RELEASE_S)
            self.start_waiting()  # there is more memory now

    def _usage_top(self) -> tuple[float, str]:
        if not self.usage:
            return 0.0, ""
        window = max(self.usage, key=lambda w: self.usage[w])
        return self.usage[window], window.replace("_", "-")

    def _budget(self, level: str) -> bool:
        limit = self.settings.budget_stop if level == "stop" else self.settings.budget_tight
        return bool(limit) and self._usage_top()[0] >= limit

    def _fallback(self) -> str:
        """The ACP agent that takes the workers' tasks now (plan usage at ``budget_warn`` or above), else ""."""
        name = self.settings.acp_fallback.strip().lower()
        warn = self.settings.budget_warn
        if not name or not warn or self._usage_top()[0] < warn or name not in self._acp_cmds:
            return ""
        if resolve(self._acp_cmds[name]) is None:
            log.warning("acp_fallback %s is not installed; the workers stay on Claude", name)
            return ""
        return name

    def _swap(self, n: int, name: str) -> None:
        """Run worker ``n`` on ACP agent ``name`` from its next task ("" = back on Claude). A busy worker, or one
        the user put on an agent by name, keeps what it has."""
        if self.backends.get(n, "") == name or (n in self.backends and n not in self._fell_back):
            return
        a = self.agents.get(n)
        if a and (a.busy or n in self._starting or self.queued.get(n)):
            return
        if a:  # the task is self-contained, so the worker's conversation so far is not needed
            self.agents.pop(n)
            self._spawn(a.close())
        self.resume_ids.pop(n, None)
        if name:
            self.backends[n] = name
            self._fell_back.add(n)
        else:
            self.backends.pop(n, None)
            self._fell_back.discard(n)

    def _acp_names(self) -> dict[str, str]:
        if self._acp_spoken is None:  # installed agents only; looked up once
            self._acp_spoken = spoken_names(self._acp_cmds) if self._acp_cmds else {}
        return self._acp_spoken

    def _bind_acp(self, name: str) -> int:
        """The session number of an ACP agent the user named: its session, else a new one."""
        n = next((k for k, b in self.backends.items() if b == name and (k != ORCH or not self.orchestrating)), None)
        if n is None:
            n = self._next_free()
            self.backends[n] = name
        return n

    def assign(self, n: int, task: str) -> None:
        """Give a worker a task from the orchestrator (queued while that worker is busy or as many as may work do).
        Near the plan's usage limit: one worker at a time, then nothing new at all."""
        if not 0 < n <= MAX:  # no such session: the next new one, so that the task is not lost
            n = self._next_free()
        if self._budget("stop"):
            top, window = self._usage_top()
            self.emit({"type": "vibe_error", "agent": n, "error": PAUSED.get(self.lang, PAUSED["en"]).format(
                pct=f"{top:.0%}", window=window, task=task_label(task, 30))})
            return
        fallback = self._fallback()
        if fallback:  # near the plan's limit: the worker runs on another agent instead of waiting its turn
            self._swap(n, fallback)
        elif n in self._fell_back:  # the plan has room again
            self._swap(n, "")
        if self._budget("tight") and not fallback:
            busy = next((k for k, a in self.agents.items()
                         if k not in (ORCH, n) and (a.busy or k in self._starting or self.queued.get(k))), None)
            if busy is not None:  # run it after the busy worker's task instead of in parallel
                n = busy
        agent = self._agent(n)
        waits = self.status.get(n, {}).get("asking")  # for the user's answer, which this task is not
        queued = bool(agent.busy or n in self._starting or self.queued.get(n) or waits) or not self._room()
        self.emit({"type": "vibe_dispatch", "from": ORCH, "to": n, "task": task_label(task, 60), "text": task[:2000],
                   "queued": queued})
        if queued:
            self.queued.setdefault(n, []).append(task)
            self._board()
        else:
            self._start(n, task)

    def _pass_answer(self, n: int, answer: str) -> None:
        """The user answered a session's question without naming the session: session 0 passes it on. It goes in at
        once, not behind the question it answers; the task the session had is reported when it is done."""
        self.emit({"type": "vibe_dispatch", "from": ORCH, "to": n, "task": task_label(answer, 60), "text": answer[:2000],
                   "queued": False})
        self._agent(n)
        self._answering(n)
        self._start(n, answer, track=not self.assigned.get(n))

    def _answering(self, n: int) -> None:
        """What goes to session ``n`` next answers its question, if it asked one: the row keeps its task's name."""
        if self.status.get(n, {}).pop("asking", None) is not None:
            self._answers.add(n)

    REPORT_WAIT_S = 3.0  # workers finishing about together report in one message (one summary, not two)

    def _flush_reports(self) -> None:
        """Hand the workers' results to the orchestrator once it is free."""
        if not self.reports or self._report_timer is not None:
            return
        if self.REPORT_WAIT_S <= 0:
            self._send_reports()
            return

        def fire() -> None:
            self._report_timer = None
            self._send_reports()

        self._report_timer = asyncio.get_running_loop().call_later(self.REPORT_WAIT_S, fire)

    def _send_reports(self) -> None:
        if not self.reports:
            return
        orch = self._agent(ORCH)
        # commands that wait in the session go first: behind them, the end of their turn would pass for the end of this one
        if orch.busy or ORCH in self._starting or getattr(orch, "_waiting", None):
            return  # the end of its turn tries again
        self._told, self._untold, self.reports = self._untold + self.reports, [], []
        text = "\n\n".join(self._told)
        self._start(ORCH, text, track=False)

    async def command(self, text: str) -> int | None:
        """Route one spoken or typed command; returns the session it went to (None if empty or an overlay
        command, which the overlay carries out itself)."""
        ui = parse_ui_command(text)
        if ui:
            self.emit({"type": "vibe_ui", "text": text.strip(), **ui})
            # back from "transcribing" to what the current session is doing
            self.emit({"type": "vibe_state", "state": self.status.get(self.current, {}).get("state", "idle")})
            return None
        show = parse_done_show(text)
        if show is not None:  # "显示 10 条已完成" / "已完成全部显示" / "恢复默认": the overlay keeps it for a while
            self.emit({"type": "vibe_ui", "ui": "done", "show": show, "text": text.strip()})
            self._tell(confirmation(show, self.done_default(), self.lang))
            self.emit({"type": "vibe_state", "state": self.status.get(self.current, {}).get("state", "idle")})
            return None
        talk = parse_talk_command(text, self.talk.on)
        if talk:  # "对话模式" / "结束对话": handled here, never sent to an agent
            self.talk.set(talk == "on")
            self._tell(said(talk, self.lang))
            self.emit({"type": "vibe_state", "state": self.status.get(self.current, {}).get("state", "idle")})
            return None
        announce = parse_announce_command(text)
        if announce:  # "播报开" / "关闭播报": the "播报" switch, handled here, never sent to an agent
            self.on_announce(announce == "on")
            self._tell(said("announce_" + announce, self.lang))  # read when turned on (or in conversation mode)
            self.emit({"type": "vibe_state", "state": self.status.get(self.current, {}).get("state", "idle")})
            return None
        if _RESUME.match(text or "") and (self.unfinished or not self.agents):
            count = self.resume_tasks()
            self.emit({"type": "vibe_restore", "count": 0, "text": RESUMED.get(self.lang, RESUMED["en"]).format(count=count)})
            return None
        undo = parse_undo(text, self.known) if self.undo_dir else None
        if undo is not None:  # "撤销上一步" / "1号，撤销": put back the files the last step changed
            await self.undo(undo[1])
            return None
        typed = parse_type_command(text, loose=self.loose_type()) if self._type else None
        if typed and self._type:  # "输入：…": dictation into the focused window, not a command for a session
            ok = await asyncio.to_thread(self._type, typed)
            self.emit({"type": "vibe_dictated", "text": typed, "ok": bool(ok)})
            self.emit({"type": "vibe_state", "state": self.status.get(self.current, {}).get("state", "idle")})
            return None
        if self.orca and await self.orca_query(text):  # "有什么要我决定的" / "现在都在干嘛" / "第一个选推荐的"
            self.emit({"type": "vibe_state", "state": self.status.get(self.current, {}).get("state", "idle")})
            return None
        orch = self.zero_first
        named = match_target(text, await asyncio.to_thread(self._orca_names.names)) if self._orca_names else None
        acp = match_agent(text, self._acp_names()) if self._acp_cmds and not named else None
        if named:  # "文档，…" / "跟 Web Dev 说…": an Orca bot or an aliased chat, kept on one session number
            action, n, rest = "to", self._bind(named[0]), named[1]
        elif acp:  # "Gemini，…" / "让 Codex 来，…": a session of that agent (ACP)
            action, n, rest = "to", self._bind_acp(acp[0]), acp[1]
        else:
            action, n, rest = parse_command(text, self.known)
        if self.orca and not named and action == "last" and rest and self.answer_to is not None:
            # a chat or bot asked and it was read out: a command that names no target is the answer
            images, self.shots = self.shots, []
            if images:
                self.emit({"type": "vibe_shots", "count": 0})
            return await self.answer(self.answer_to, rest, images=images)
        if action == "view" or (orch and action == "to" and not rest):  # only what the overlay shows changes
            n = self.current if n is None else n
            self.select(n)
            self.emit({"type": "vibe_state", "state": self.status.get(n, {}).get("state", "idle"), "agent": n})
            return n
        if action == "close":
            await self.reset(self.current if n is None else n)
            if not rest:  # just close: carry on with the orchestrator, or the newest remaining session
                self.current = ORCH if orch else max(self.agents, default=1)
                self._board()
                return self.current
            # "close this one, (open a new one and) do X": X goes to a fresh session
            action, n, rest2 = parse_command(rest, self.known)
            if action == "last":
                action, rest = "new", rest.lstrip("再然后并且和").strip()
            else:
                rest = rest2
        if action == "new":
            if len(self.known - {ORCH}) >= MAX:
                self._tell(FULL.get(self.lang, FULL["en"]).format(max=MAX))
                return None
            n = self._next_free()
        elif action == "to":
            n = self.current if n is None else n
            if self.orchestrating and n == ORCH and rest:  # "0号，…": the orchestrator does it itself
                rest = "0号，" + rest
        elif self.talk.on and self.talk.peer is not None and self.talk.peer in self.agents:
            n = self.talk.peer  # conversation mode: what names no one answers the agent that just spoke
        else:
            n = ORCH if orch else self.current
        self.current = n
        agent = self._agent(n)
        self._board()
        if n == ORCH:
            self.handed.clear()  # a new request: the same task may be wanted again
            self.failed.clear()
        if rest:  # pending screenshots go with it ("切到2号" alone or an overlay command keeps them waiting)
            images, self.shots = self.shots, []
            self._answering(n)  # whatever it asked, this is the answer
            self.talk.sent(n)
            if not self._workdir_told and not self.orca:  # once per run: where the agent works when it is not
                self._workdir_told = True                  # a folder the user chose
                note = workdir_notice(self.settings, self.lang)
                if note:
                    self.emit({"type": "vibe_talk_notice", "code": "workdir", "text": note})
            await agent.send(rest, images)
            if images:
                self.emit({"type": "vibe_shots", "count": 0})
        return n

    @property
    def known(self) -> set[int]:
        """The sessions there are, also those waiting to be resumed after a restart."""
        return {*self.agents, *self.targets, *self.resume_ids, *self.status, *self.backends}

    def _next_free(self) -> int:
        """A session number nothing uses yet: after the highest one, or once that is 100 the lowest free one."""
        known = self.known
        n = max(known, default=0) + 1
        return n if n <= MAX else next((k for k in range(1, MAX) if k not in known), MAX)

    def _bind(self, target: OrcaTarget) -> int:
        """The session number of an Orca bot or chat: the one it already has, else a new one."""
        if self._hub and target.kind == "bot" and target.name == self._hub:
            return ORCH  # the hub bot is always session 0, also when it is named before anything else
        same = (target.kind, target.name) if target.kind == "bot" else (target.kind, target.session)
        for k, t in self.targets.items():
            if (t.kind, t.name if t.kind == "bot" else t.session) == same:
                return k
        n = self._next_free()
        self.targets[n] = OrcaTarget(target.kind, target.name, target.session)
        return n

    async def undo(self, n: int | None = None) -> list[tuple[str, str]]:
        """Put back the files the last step changed: of session ``n``, or of whichever session changed
        files most recently. The session is told with its next command."""
        undo_dir = self.undo_dir
        if undo_dir is None:  # Orca keeps no backups (asked only when there are, parse_undo)
            return []
        cands = {k: a for k, a in self.agents.items() if a.session_id and a.turn_started_at}
        if n is None and cands:
            n = max(cands, key=lambda k: last_change(undo_dir, cands[k].session_id, cands[k].turn_started_at))
        agent = cands.get(n) if n is not None else None
        if agent and agent.busy:
            self.emit({"type": "vibe_undo", "agent": n, "files": [],
                       "text": BUSY_UNDO.get(self.lang, BUSY_UNDO["en"]).format(n=n)})
            return []
        done = restore(undo_dir, agent.session_id, agent.turn_started_at) if agent else []
        if not agent or not done:
            self.emit({"type": "vibe_undo", "agent": n, "files": [], "text": NOTHING.get(self.lang, NOTHING["en"])})
            return []
        r = [p for p, act in done if act == "restored"]
        d = [p for p, act in done if act == "removed"]
        parts = ([f"restored {', '.join(r)}"] if r else []) + ([f"removed new files {', '.join(d)}"] if d else [])
        agent.note = ("[note] The user undid your last turn's file edits: " + "; ".join(parts)
                      + ". Changes made with shell commands were not undone. Treat these files as they are now.")
        text = UNDONE.get(self.lang, UNDONE["en"]).format(n=n, r=len(r), d=len(d))
        self.emit({"type": "vibe_undo", "agent": n, "files": [p for p, _ in done], "text": text})
        return done

    def summary(self) -> str:
        """A few lines for a remote channel (a phone chat): each session's state and task, what waits for the
        user, and the plan usage."""
        zh = self.lang == "zh"
        names = {"idle": "空闲" if zh else "idle", "working": "执行中" if zh else "working"}
        lines = []
        for n in sorted(self.status):
            st = self.status[n]
            who = (f"{n}号" + (" 主控" if n == ORCH and self.zero_first else "")) if zh else f"#{n}"
            if st.get("backend"):
                who += f" ({st['backend']})"
            if st.get("asking"):
                state = ("等你回答：" if zh else "needs you: ") + st["asking"]
            else:
                state = names.get(st.get("state", "idle"), st.get("state", ""))
                if st.get("ok") is False and st.get("state") == "idle":
                    state = "出错" if zh else "failed"
            parts = [state]
            if st.get("task"):
                parts.append(st["task"])
            if st.get("state") == "working" and st.get("tool"):
                parts.append("› " + st["tool"][:60])
            elif st.get("summary") and st.get("state") != "working" and not st.get("asking"):
                parts.append(st["summary"][:80])
            if self.queued.get(n):
                parts.append(f"排队 {len(self.queued[n])}" if zh else f"{len(self.queued[n])} queued")
            lines.append(f"{who}：" + " · ".join(p for p in parts if p))
        if not lines:
            lines.append("没有会话" if zh else "no sessions")
        if self.usage:
            u = " · ".join(f"{k.replace('five_hour', '5h').replace('seven_day', '7d')} {v:.0%}" for k, v in sorted(self.usage.items()))
            lines.append(("额度：" if zh else "plan usage: ") + u)
        return "\n".join(lines)

    def select(self, n: int) -> None:
        self.current = n
        self._agent(n)
        self._board()

    @property
    def busy(self) -> bool:
        return any(a.busy for a in self.agents.values())

    async def reset(self, n: int | None = None) -> None:
        for k in [n] if n is not None else list(self.agents):
            a = self.agents.pop(k, None)
            if a:
                await a.close()
            self.status.pop(k, None)
            self.assigned.pop(k, None)
            self.queued.pop(k, None)
            self.resume_ids.pop(k, None)  # a closed session is not continued after a restart either
            self.targets.pop(k, None)  # with Orca the chat stays open there; AirVibe only lets go of it
            self.backends.pop(k, None)
            self._fell_back.discard(k)
        self.unfinished = [(k, t) for k, t in self.unfinished if n is not None and k != n]
        if n is None:
            self.reports, self._told, self._untold = [], [], []
            self.resume_ids = {}
            self.targets = {}
            self.backends = {}
            self._fell_back = set()
        if not self.agents:
            self.current = ORCH if self.zero_first else 1
        self._board()
        self.start_waiting()  # a session that worked is gone: another may start

    async def _poll_now(self) -> None:
        try:
            await self.orca_poll(items=False)
        except Exception:  # the background watch tries again
            log.debug("orca poll after a stop failed", exc_info=True)

    async def close(self) -> None:
        await self.talk.close()
        if self._watch is not None:
            self._watch.cancel()
            self._watch = None
        for timer in self._idle.values():
            timer.cancel()
        self._idle.clear()
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*(a.close() for a in self.agents.values()))
        if self._report_timer is not None:  # last: a turn cut off by the close may have set it
            self._report_timer.cancel()
            self._report_timer = None
