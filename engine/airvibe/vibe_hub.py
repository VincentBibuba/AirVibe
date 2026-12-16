"""Several vibe coding sessions at once, addressed by number, with spoken digests.

People who code by voice run 3-5 agents in parallel; the hard part is routing commands and knowing
which agent needs attention without looking. Sessions are numbered (1, 2, 3 ...). A command that starts
with an address ("2号，…", "2番、…", "number two, …") goes to that session; "new session" in zh / ja / en
opens a new one; anything else goes to the session used last. When a session finishes, a spoken
digest ("2号完成了。…"; with the "播报" switch on) tells the user without looking. Screenshots taken
with the screenshot key wait and go with the next command that reaches a session.

With ``orchestrator`` on (the default), session 0 takes every command that names no session. It plans,
hands the work to sessions 1 and 2 (``<dispatch to="1">…</dispatch>`` in its reply), gets each worker's
result back as a report and tells the user; it does the work itself only when it is trivial or the
user says so ("0号，…", "你自己做"). "查看1号" / "进入1号查看" only changes which session the overlay
shows; commands still go to session 0.

Other coding agents (Gemini CLI, Antigravity CLI, Codex) can run a session through ACP
(airvibe.acp_agent): a command that starts with the agent's name ("Gemini，…") goes to a session of that agent, and with
``acp_fallback`` set, the workers' tasks move to that agent once plan usage reaches ``budget_warn``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable
from pathlib import Path

from .acp_agent import AcpAgent, agent_commands, match_agent, resolve, spoken_names, with_model
from .config import PRODUCT
from .dictate import parse_type_command
from .done_voice import confirmation, parse_done_show
from .llm.types import sign_in_error
from .orca_driver import OrcaAgent, OrcaCli, OrcaTarget, OrcaTargets, match_target
from .orca_voice import OrcaVoice
from .t3_driver import NAME as T3CODE
from .t3_driver import T3Agent, T3Cli
from .talk import Talk, TalkSettings, parse_announce_command, parse_talk_command, said
from .undo import hook_settings, last_change, restore
from .vibe import OVERLAY_DONE_MAX, VibeAgent, VibeSettings, in_git_repo, workdir_notice
from .waiting import WaitList

# what runs a session: Claude Code itself, an Orca chat or bot, a T3 Code thread, or another agent over ACP
AnyAgent = VibeAgent | OrcaAgent | T3Agent | AcpAgent

log = logging.getLogger(__name__)

_CN_NUM = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_EN_NUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
_SEP = r"[\s,，、。.:：!！]*"


def _n(tag: str) -> str:
    """A session number (2 / 二 / two); group names carry a tag because a pattern may use it twice."""
    return (rf"(?:(?P<d{tag}>\d)|(?P<c{tag}>[零〇一二两三四五六七八九])"
            rf"|(?P<e{tag}>zero|one|two|three|four|five|six|seven|eight|nine))")


_SESS = r"(?:会话|對話|对话|session|窗口|セッション|会話)"

# "2号，…" / "2番、…" / "number two, …": the rest goes to that session
_ADDRESS = re.compile(
    r"^\s*(?:(?P<d>\d)\s*(?:号|號|番)|(?P<c>[零〇一二两三四五六七八九])\s*号|"
    r"(?:number|session|no\.?)\s*(?P<e>\d|zero|one|two|three|four|five|six|seven|eight|nine)\b)" + _SEP,
    re.IGNORECASE)
# "切到2号" / "回到三号会话" / "2番に切り替えて" / "switch to session 2": select it (rest, if any, goes there)
_SWITCH = re.compile(
    r"^\s*(?:(?:切换到|切换|切到|换到|转到|回到)\s*第?\s*" + _n("1") + r"\s*(?:号|號)?\s*" + _SESS + r"?"
    r"|" + _n("2") + r"\s*番(?:の" + _SESS + r")?(?:に|へ)(?:切り替えて|戻って|移って|切り替え)"
    r"|(?:switch|go|back|change)\s+to\s+(?:session|number|no\.?)\s*" + _n("3") + r"\b)" + _SEP,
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
    r"(?:" + _n("1") + r"\s*(?:号|號)\s*" + _SESS + r"?|" + _SESS + r")"
    r"|(?:この|今の)?(?:セッション|会話)を(?:閉じて|終了して|破棄して|閉じる)"
    r"|(?:close|end|drop|discard|kill|quit)\s+(?:this|the\s+current|current|the)?\s*(?:session|chat)"
    r"(?:\s+(?:number\s+)?" + _n("2") + r")?)" + _SEP,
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
    r"|" + _n("2") + r"\s*番(?:の" + _SESS + r")?を?(?:見せて|表示して|見る)"
    r"|(?:show|view|open|watch)\s+(?:me\s+)?(?:session|number|no\.?)\s*" + _n("3") + r"\b)"
    r"\s*(?:吧|一下)?\s*[。．.!！?？]*\s*$",
    re.IGNORECASE)


def _num(m: re.Match) -> int | None:
    if m.groupdict().get("orch"):
        return 0
    raw = next((v for k, v in m.groupdict().items() if v and k[0] in "dce"), None)
    if not raw:
        return None
    if raw.isdigit():
        return int(raw)
    n = _CN_NUM.get(raw)
    return n if n is not None else _EN_NUM.get(raw.lower())


def parse_command(text: str) -> tuple[str, int | None, str]:
    """-> (action, session number or None, remaining text). action is "view", "new", "to", "close" or "last"."""
    m = _VIEW.match(text)
    if m:
        return "view", _num(m), ""
    for action, pattern in (("close", _CLOSE), ("new", _NEW), ("to", _SWITCH), ("to", _ADDRESS)):
        m = pattern.match(text)
        if m and m.group(0).strip():
            n = _num(m)
            return action, n, text[m.end():].strip()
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


def wake_gate(text: str, wake_words, *, recent: bool = False) -> str | None:
    """Always-on mic: the command inside ``text``; "" for a bare wake word (listen for the command next);
    None when it was not meant for the assistant.

    Accepted: anything while ``recent`` (just woken, or a command moments ago), an utterance that addresses
    a session ("2号，…", "new session …"), or one that contains a wake word anywhere ("Claude，跑一下测试",
    "帮我跑一下测试，克劳德"; the wake word is removed). With no wake words configured everything is accepted.
    """
    text = text.strip()
    if not wake_words or recent or parse_command(text)[0] != "last":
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


def first_sentence(text: str, limit: int = 80) -> str:
    text = re.sub(r"[`*#>\[\]()]|https?://\S+", " ", text or "").strip()
    m = re.search(r"^(.{4,}?(?:[。．！？]|[.!?](?=\s|$)))", text)
    s = (m.group(1) if m else text)[:limit]
    return s.strip()


ORCH = 0  # the orchestrator's session number
WORKERS = (1, 2)

ORCH_PROMPT = """You are session 0 (0号), the orchestrator of the user's voice coding sessions in AirVibe. The user \
talks to you by voice: the text is a speech transcript and may contain recognition errors; read it for meaning. \
Sessions 1 and 2 (1号, 2号) are separate Claude Code sessions that do the work. Session 1 works in this directory; \
session 2 works in its own git worktree when this is a git repository (otherwise also here).

Your job is to plan, assign and report, not to do the work. Split the request into tasks and assign each one by \
putting a block in your reply:
<dispatch to="1">complete, self-contained instructions</dispatch>
Start each block with one short line naming the task (it becomes the task's title on the status board), then \
the details. A worker cannot see this conversation: say what to do, where (paths), the constraints, and how to \
check the result. \
Give independent tasks to different sessions so they run in parallel; never let two sessions edit the same files \
at once (give dependent steps to the same session, or wait for the report). Each message starts with a [status] \
line saying what each session is doing; prefer an idle one (a busy session queues the task).

Do it yourself only when it is trivial (answering from what you already know, one quick look at a file or a \
status check) or when the message carries [do it yourself]: then do the work yourself and do not dispatch.

When a worker finishes you get a message "[report from #N] ...". Tell the user in one to three short sentences \
what was done or what failed, and dispatch the next step if one is needed. Do not repeat the worker's whole output. \
While other sessions are still working, report only what has come back and wait for the rest: never redo, check \
or take over a task that a session is still working on.

Your replies appear on a small overlay and may be read aloud: keep them short, no tables, and reply in the \
user's language. Say which session got which task in a few words (e.g. "1号去改登录页，2号补测试")."""

_DISPATCH = re.compile(r"<dispatch\s+to\s*=\s*[\"']?#?(\d)[\"']?\s*>(.*?)</dispatch\s*>", re.DOTALL | re.IGNORECASE)
_DISPATCH_SHOWN = re.compile(r"<dispatch\s+to\s*=\s*[\"']?#?(\d)[\"']?\s*>(.*?)(?:</dispatch\s*>|$)",
                             re.DOTALL | re.IGNORECASE)
_DISPATCH_OPEN = re.compile(r"<(?:d(?:i(?:s(?:p(?:a(?:t(?:c(?:h[^>]*)?)?)?)?)?)?)?)?$", re.IGNORECASE)  # a tag still streaming in
# "0号，…" / "让0号自己做" / "你自己来" / "不用委派" / "自分でやって" / "do it yourself": the orchestrator does it
_SELF = re.compile(r"^\s*[0零〇]\s*号|[0零〇]\s*号\s*(?:自己|亲自|来做|来执行|执行)|你(?:自己|亲自)(?:来|做|执行|干|弄|处理)"
                   r"|不用(?:委派|分配|派)|自分で(?:やって|実行して|やる)|do it yourself", re.IGNORECASE)
ASSIGNED = {"zh": "→ **{n}号**：{task}", "ja": "→ **{n}番**：{task}", "en": "→ **#{n}**: {task}"}


WORKER_PROMPT = """You are session {n} ({n}号), one of the user's voice coding sessions in AirVibe; the user may be away from the computer. When a decision only the user can make blocks you (a product choice, something risky or irreversible, missing access), do not guess: do what you can, then end your reply with ONE line
[ask] <the question, one sentence> | <option 1> | <option 2>
and stop. The user answers by voice ("{n}号，<answer>") and you continue. Keep your final reply short: what you did, what you found, what is left; it appears on a small overlay."""

ASK = {"zh": "{n}号在问：{q}", "ja": "{n}番から質問：{q}", "en": "Session {n} asks: {q}"}
DENIED = {"zh": "{n}号有操作被权限拦下：{what}", "ja": "{n}番の操作が権限で止められました：{what}",
          "en": "Session {n} was stopped by permissions: {what}"}
_ASK = re.compile(r"^\s*\[ask\]\s*(?P<body>.+?)\s*$", re.MULTILINE | re.IGNORECASE)


def parse_ask(text: str) -> tuple[str, list[str]] | None:
    """A worker's "[ask] question | option | option" line (the last one) -> (question, options)."""
    hits = _ASK.findall(text or "")
    if not hits:
        return None
    parts = [p.strip() for p in hits[-1].split("|")]
    return (parts[0], [p for p in parts[1:] if p]) if parts[0] else None


# "撤销上一步" / "撤回刚才的修改" / "1号，撤销" / "元に戻して" / "undo (that)": the whole utterance. Also as the
# speech engine mishears it ("撤销上诉。", "撤消上一部": where it went to the agent instead)
_UNDO = re.compile(
    r"^\s*(?:(?P<d>\d)\s*(?:号|號|番)|(?P<c>[零〇一二两三四五六七八九])\s*号|(?:number|session)\s*(?P<e>\d))?\s*[,，、]?\s*"
    r"(?:(?:请|帮我)?(?:撤销|撤消|撤回|回退|还原)(?:一下)?"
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


def parse_undo(text: str) -> tuple[bool, int | None] | None:
    """An undo command -> (True, session number or None for "whichever changed files last"); else None."""
    m = _UNDO.match(text or "")
    if not m:
        return None
    raw = m.group("d") or m.group("c") or m.group("e")
    n = None if raw is None else (int(raw) if raw.isdigit() else _CN_NUM.get(raw))
    return True, n


RESTORE = {"zh": "上次还有 {count} 个任务没做完（{n}号：{task}…）。说「恢复任务」接着做",
           "ja": "前回の未完了タスクが {count} 件あります（{n}番：{task}…）。「タスクを再開」で続けます",
           "en": "{count} task(s) were unfinished when AirVibe stopped (#{n}: {task}…). Say \"resume tasks\" to continue"}
# the agent behind the sessions changed (airvibe setup --agent, or the config) since the sessions were saved
SWITCHED = {"zh": "会话的后端从 {old} 换成了 {new}：之前的会话不再接着用，从新会话开始",
            "ja": "セッションのエージェントが {old} から {new} に変わりました：前のセッションは引き継がず、新しく始めます",
            "en": "Sessions now run on {new} instead of {old}: earlier sessions are not continued, starting fresh"}
BACKEND_TITLES = {"claude": "Claude Code", "orca": "Orca", "codex": "Codex", "gemini": "Gemini CLI",
                  "antigravity": "Antigravity", "t3code": "T3 Code"}
RESUMED = {"zh": "已重新派出 {count} 个没做完的任务", "ja": "未完了タスク {count} 件を再開しました",
           "en": "Handed out {count} unfinished task(s) again"}
_RESUME = re.compile(r"^\s*(?:恢复任务|继续(?:没做完|未完成)的?任务|タスクを再開(?:して)?|resume(?:\s+the)?\s+tasks?)\s*[。．.!！]*\s*$",
                     re.IGNORECASE)

BUDGET = {"zh": "订阅额度用到 {pct} 了（{window}），注意节省", "ja": "プランの利用量が {pct} です（{window}）",
          "en": "Plan usage is at {pct} ({window})"}

PAUSED = {"zh": "额度快用完了（{window} {pct}），暂停派新活：{task}",
          "ja": "利用上限が近いため（{window} {pct}）新しい依頼を止めました：{task}",
          "en": "Plan usage nearly used up ({window} {pct}): not handing out {task}"}


def parse_dispatch(text: str) -> list[tuple[int, str]]:
    """The tasks the orchestrator handed out in its reply: [(session, instructions)]."""
    return [(int(n), body.strip()) for n, body in _DISPATCH.findall(text or "") if body.strip()]


def show_dispatch(text: str, lang: str = "zh") -> str:
    """The orchestrator's reply for the overlay: each dispatch block becomes one line naming the session."""
    tpl = ASSIGNED.get(lang, ASSIGNED["en"])

    def one(m: re.Match) -> str:
        body = re.sub(r"\s+", " ", m.group(2)).strip()
        return tpl.format(n=m.group(1), task=body[:80] + ("…" if len(body) > 80 else ""))

    return _DISPATCH_OPEN.sub("", _DISPATCH_SHOWN.sub(one, text or ""))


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
        self.queued: dict[int, list[str]] = {}  # waiting for that worker to finish its current task
        self.reports: list[str] = []  # workers' results waiting for the orchestrator to be free
        self._starting: set[int] = set()  # a send is on its way (the agent is not busy yet)
        self._tasks: set[asyncio.Task] = set()
        self._report_timer: asyncio.TimerHandle | None = None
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
        """Session 0 plans and hands out work. Not with Orca, whose own orchestration does that, and not when
        another coding agent runs the sessions (``agent``): session 0's hand-off protocol is Claude Code's."""
        return self.settings.orchestrator and self.settings.driver != "orca" and not self._default_agent()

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
                              target=target, shot_dir=shots)
            if n in self.resume_ids:
                agent.resume_id = self.resume_ids.pop(n)
            self.agents[n] = agent
            self.status[n] = {"agent": n, "state": "idle", "summary": "", "tool": "", "worktree": "",
                              "target": target.name}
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
            self.agents[n] = AcpAgent(self.settings, lambda ev, n=n: self._on_event(n, ev), name, cmd,
                                      system_prompt=WORKER_PROMPT.format(n=n), permissions=self.settings.acp_permissions)
            if n in self.resume_ids:
                self.agents[n].resume_id = self.resume_ids.pop(n)
            self.status[n] = {"agent": n, "state": "idle", "summary": "", "tool": "", "worktree": "", "backend": name}
        if n not in self.agents:
            # Session 1 works in the project itself; parallel sessions get their own worktree so two
            # agents editing the same repository never trample each other's files.
            wt = f"vibe-{n}" if n > 1 and self.settings.worktrees and in_git_repo(self.settings.cwd) else ""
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
        read = False  # conversation mode reads this reply aloud
        if orch and t == "vibe_text":
            ev = {**ev, "text": show_dispatch(ev["text"], self.lang)}
        elif orch and t == "vibe_done":
            a = self.agents.get(n)
            final = a.last_result if a else ev["result"]
            # blocks from the whole turn: a Stop hook may have asked for a second reply after them
            dispatched = list(dict.fromkeys(parse_dispatch((a.turn_text if a else "") + "\n" + final)))
            shown = show_dispatch(ev["result"], self.lang)
            if dispatched and not parse_dispatch(final):  # the final reply no longer names them: add them
                blocks = "".join(f'<dispatch to="{k}">{task}</dispatch>\n' for k, task in dispatched)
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
            if len(label) >= 8 or not st.get("task"):  # "好了，继续" keeps the label of the real task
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
        if t == "vibe_done" and not orch:  # a worker stopped to ask, or permissions stopped it
            ask = parse_ask(agent.last_result if agent and agent.last_result else ev.get("result", ""))
            if ask:
                st["asking"] = ask[0]
                asking = {"type": "vibe_ask", "agent": n, "kind": "question", "question": ask[0], "options": ask[1]}
                if ev.get("denied"):  # refused in the same turn: said with the question, not dropped
                    asking["denied"] = list(ev["denied"])
            elif ev.get("denied"):
                asking = {"type": "vibe_ask", "agent": n, "kind": "permission", "question": "; ".join(ev["denied"]),
                          "options": []}
        self.emit({**ev, "agent": n})
        if asking:
            self._ask(n, asking, quiet=t == "vibe_done" and read)
        if t in ("vibe_state", "vibe_user", "vibe_tool", "vibe_done", "vibe_error"):
            self._board()
        if not self.orchestrating:
            pass
        elif orch and t == "vibe_done":
            for k, task in dispatched:
                if k != ORCH:
                    self.assign(k, task)
            self._flush_reports()
        elif n != ORCH and (t == "vibe_done" or (t == "vibe_error" and agent and not agent.busy)):
            if st.get("asking"):  # waiting for the user's answer: the task is not done, nothing to report yet
                pass
            elif self.assigned.get(n):  # a task from the orchestrator ended: report back
                task = self.assigned[n].pop(0)
                if t == "vibe_done":
                    head = "done" if ev.get("ok", True) else "failed"
                    body = (agent.last_result if agent else ev.get("result", ""))[:2000]
                else:
                    head, body = "failed", ev.get("error", "")
                self.reports.append(f"[report from #{n}] ({head}) task: {task_label(task, 60)}\nresult: {body}")
                self.emit({"type": "vibe_report", "from": n, "to": ORCH, "ok": head == "done", "task": task_label(task, 60)})
                self._flush_reports()
            if self.queued.get(n):
                self._start(n, self.queued[n].pop(0))
        if (t == "vibe_done" and not asking) or (t == "vibe_error" and agent and not agent.busy):
            self._maybe_notify(n, t, ev)
        if t == "vibe_done" and ev.get("needs_you") and self.orca:  # a chat AirVibe talks to stopped for the user
            self._spawn(self._poll_now())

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
            self._speak(text, self.lang, kind=f"ask:{n}")
            self._chime([f"agent:{n}"])  # "播报" off: a short sound instead, once per burst
        if self._notify:
            self._notify(f"{PRODUCT} · " + text)

    def _chime(self, keys: list[str]) -> None:
        """The ask sound for entries new in the waiting list, and a line per entry in its log."""
        played = self.talk.ask_chime()
        why = ("" if played else "quiet hours" if self.talk.quiet() else "播报 on: read instead" if self.talk.announce
               else "voice held" if self.talk.in_call() else "no sound set" if self.talk.chime is None else "same burst, or volume 0")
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
        for k in sorted({*WORKERS, *(a for a in self.agents if a != ORCH)}):
            st = self.status.get(k, {})
            busy = st.get("state") == "working" or k in self._starting
            line = f"#{k}" + (f" [{st['backend']}]" if st.get("backend") else "") + f" {'working' if busy else 'idle'}"
            if st.get("task"):
                line += f" ({'on' if busy else 'last'}: {st['task']})"
            if self.queued.get(k):
                line += f", {len(self.queued[k])} queued"
            parts.append(line)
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
        if not text.startswith("[report from") and _SELF.search(text):
            head += "\n[do it yourself]"
        return head + "\n" + text

    def _spawn(self, coro) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _start(self, n: int, text: str, track: bool = True) -> None:
        agent = self._agent(n)
        if track:
            self.assigned.setdefault(n, []).append(text)
        self._starting.add(n)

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
        n = next((k for k, b in self.backends.items() if b == name), None)
        if n is None:
            n = self._next_free()
            self.backends[n] = name
        return n

    def assign(self, n: int, task: str) -> None:
        """Give a worker a task from the orchestrator (queued while that worker is busy). Near the plan's
        usage limit: one worker at a time, then nothing new at all."""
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
        queued = bool(agent.busy or n in self._starting or self.queued.get(n))
        self.emit({"type": "vibe_dispatch", "from": ORCH, "to": n, "task": task_label(task, 60), "text": task[:2000],
                   "queued": queued})
        if queued:
            self.queued.setdefault(n, []).append(task)
            self._board()
        else:
            self._start(n, task)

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
        if orch.busy or ORCH in self._starting:
            return  # its next vibe_done tries again
        text, self.reports = "\n\n".join(self.reports), []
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
        undo = parse_undo(text) if self.undo_dir else None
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
            action, n, rest = parse_command(text)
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
            action, n, rest2 = parse_command(rest)
            if action == "last":
                action, rest = "new", rest.lstrip("再然后并且和").strip()
            else:
                rest = rest2
        if action == "new" and self.orca:
            n = self._next_free()
        elif action == "new":
            n = max((k for k in self.agents if k != ORCH), default=0) + 1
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
        if rest:  # pending screenshots go with it ("切到2号" alone or an overlay command keeps them waiting)
            images, self.shots = self.shots, []
            self.status.get(n, {}).pop("asking", None)  # whatever it asked, this is the answer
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

    def _next_free(self) -> int:
        """A session number nothing uses yet, also counting sessions waiting to be resumed after a restart."""
        return max([*self.agents, *self.targets, *self.resume_ids, *self.status, *self.backends, 0]) + 1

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
            self.reports = []
            self.resume_ids = {}
            self.targets = {}
            self.backends = {}
            self._fell_back = set()
        if not self.agents:
            self.current = ORCH if self.zero_first else 1
        self._board()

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
        if self._report_timer is not None:
            self._report_timer.cancel()
            self._report_timer = None
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*(a.close() for a in self.agents.values()))
