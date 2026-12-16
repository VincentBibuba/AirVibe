"""What Orca waits on, said and answered by voice (``driver = "orca"``).

AirVibe watches Orca (``agent list`` every few seconds, the bots' Needs-you items every half minute). When a chat
stops for the user (state ``blocked`` / ``waiting``) or a bot sets an item to Needs you, the question shows on
the overlay and is read aloud; the next command that names no target answers it. Asked for, AirVibe lists every
open decision ("有什么要我决定的" / "決めることある？" / "anything for me to decide"), takes picks such as
"第一个选推荐的" / "1号选第二个" and says what it sent, or says in two sentences who is working and who waits
("现在都在干嘛" / "今どうなってる" / "status").

Answers to a bot's item go to the chat the item lives in as a message (``orca agent send``): Orca keeps item
comments in the owner's name to its own window, and refuses them from any CLI caller.

This module holds the parsing and the spoken texts; :class:`airvibe.vibe_hub.VibeHub` does the polling and
routing.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field

from .config import PRODUCT
from .orca_driver import NEEDS_YOU, OrcaError, OrcaTarget

log = logging.getLogger(__name__)

_END = r"\s*(?:呢|吗|嘛|啊|了|か|かな|ですか)?\s*[。．.!！?？]*\s*$"

# "有什么要我决定的" / "有没有需要我拍板的事" / "谁在等我" / "決めることある？" / "判断待ちは？" / "anything for me to decide"
_DECIDE = re.compile(
    r"^\s*(?:(?:现在|还|目前)?有(?:什么|啥|没有|哪些)(?:事情?|问题)?(?:要|需要|等)我(?:来)?(?:决定|拍板|确认|回答|定)的?"
    r"(?:事情?|问题)?(?:吗|嘛|没有)?|(?:有)?(?:谁|哪个)在等我(?:回答|决定)?"
    r"|(?:何か|なにか)?(?:私が|僕が|俺が)?(?:決める|決めな(?:きゃ|ければ)いけない|判断する)こと(?:は|って)?(?:ある|あります)?"
    r"|判断待ち(?:は|ある|あります)?|(?:is\s+there\s+)?anything\s+(?:for\s+me\s+to\s+decide|waiting\s+(?:on|for)\s+me|that\s+needs\s+me)"
    r"|what\s+(?:needs\s+me|do\s+i\s+(?:need|have)\s+to\s+decide|is\s+waiting\s+(?:on|for)\s+me)"
    r"|any\s+decisions(?:\s+for\s+me)?)" + _END, re.IGNORECASE)
# "现在都在干嘛" / "大家在忙什么" / "现在什么情况" / "今どうなってる" / "みんな何してる" / "status" / "what's going on"
_STATUS = re.compile(
    r"^\s*(?:(?:现在|目前)?(?:大家|都|它们|他们)?(?:都)?在(?:干|做|忙)(?:嘛|什么|啥)|(?:现在|目前)(?:是)?(?:什么|啥)(?:情况|状态)"
    r"|(?:现在|目前)(?:的)?(?:状态|进度)(?:怎么样|如何)?"
    r"|今\s*(?:、)?\s*(?:どう|どんな感じに?)(?:なってる|なってます|なっていますか|なってますか)?|(?:みんな|今)\s*何(?:を)?してる"
    r"|(?:the\s+)?status|what(?:'s|\s+is)\s+(?:going\s+on|happening)|what\s+is\s+everyone\s+(?:doing|working\s+on))"
    + _END, re.IGNORECASE)
# "先不管" / "稍后再说" / "跳过" / "後で" / "skip" / "later": the announced question stays open, the next command is a command again
_DEFER = re.compile(r"^\s*(?:先不(?:管|回答|答)|(?:稍后|晚点|以后)再?(?:说|回答)|跳过|待会儿?再说|後で|あとで|スキップ|skip(?:\s+it)?"
                    r"|later|not\s+now)" + _END, re.IGNORECASE)


def parse_orca_query(text: str) -> str | None:
    """"decide", "status", "defer", or None for anything else."""
    for name, pattern in (("decide", _DECIDE), ("status", _STATUS), ("defer", _DEFER)):
        if pattern.match(text or ""):
            return name
    return None


_CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_EN = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
       "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}
_NUM = r"(?:\d|[一二两三四五六七八九]|one|two|three|four|five|six|seven|eight|nine)"
_ORD = r"(?:first|second|third|fourth|fifth)"
# which decision: "第一个" / "1号" / "一番目" / "1つ目" / "the first one" / "number one"
_WHICH = (rf"(?:第\s*(?P<a>{_NUM})\s*(?:个|件|條|条|項)?|(?P<b>{_NUM})\s*(?:号|號)|(?P<c>{_NUM})\s*(?:番目|つ目|件目)"
          rf"|(?:the\s+)?(?P<d>{_ORD})(?:\s+one)?|number\s+(?P<e>{_NUM}))")
_VERB = r"(?:选择?|選んで|選択|回答|回复|答复?|pick|choose|answer|go\s+with)"
_PICK = re.compile(rf"^\s*(?:{_WHICH}\s*(?:は|を|で|[,，、:：])?)?\s*(?P<verb>{_VERB})?\s*[,，、:：]?\s*(?P<rest>.*?)\s*[。．.!！]*\s*$",
                   re.IGNORECASE)
_RECOMMENDED = re.compile(r"^(?:推荐的?(?:那个|那项|选项)?|按推荐(?:的)?(?:来)?|おすすめ(?:の)?(?:で)?|推奨(?:の)?(?:で)?"
                          r"|(?:the\s+)?recommended(?:\s+one)?)$", re.IGNORECASE)
_OPTION = re.compile(rf"^(?:第\s*(?P<a>{_NUM})\s*(?:个|項|项)?(?:选项)?|(?:选项|選択肢)\s*(?P<b>{_NUM})|(?P<c>{_NUM})\s*(?:番目|つ目)"
                     rf"|(?:the\s+)?(?P<d>{_ORD})(?:\s+(?:one|option))?|option\s+(?P<e>{_NUM}))(?:\s*(?:吧|の方|で))?$", re.IGNORECASE)


def _int(raw: str | None) -> int | None:
    if not raw:
        return None
    raw = raw.lower()
    return int(raw) if raw.isdigit() else _CN.get(raw) or _EN.get(raw)


def _group(m: re.Match) -> int | None:
    return next((_int(m.group(k)) for k in "abcde" if m.group(k)), None)


@dataclass
class Pick:
    """A spoken answer to an open decision: which one (1-based, None = the only or the announced one) and
    the choice: the recommended option, an option by number, or the user's own words."""

    which: int | None
    recommended: bool = False
    option: int | None = None  # 1-based
    words: str = ""
    explicit: bool = False  # it said "选" / "回答" / "pick": a pick even when the words match no option


def parse_pick(text: str) -> Pick | None:
    m = _PICK.match(text or "")
    if not m:
        return None
    which = _group(m)
    rest = m.group("rest").strip(" ，,、:：")
    # "1号，跑一下测试" / "第二个文件也改一下" stay commands: only 选 / 回答 / pick, or a recognised option, make a pick
    explicit = bool(m.group("verb"))
    if not rest:  # "第二个" / "the second one" alone: that option of the one open question
        return Pick(None, option=which, explicit=True) if which and not m.group("b") else None
    pick = Pick(which, explicit=explicit)
    if _RECOMMENDED.match(rest):
        pick.recommended = True
    elif (o := _OPTION.match(rest)) is not None:
        pick.option = _group(o)
    else:
        pick.words = rest
    return pick


@dataclass
class Ask:
    """One thing Orca waits on the user for: a chat that stopped, or one question of a bot's Needs-you item."""

    kind: str  # "chat" | "item"
    who: str  # bot name or chat title
    question: str
    session: str  # the Orca chat the answer goes to
    options: list[str] = field(default_factory=list)
    recommended: int | None = None  # index into options
    item: int | None = None  # the item's number
    title: str = ""  # the item's title
    home: bool = False  # it is (an item in) a bot's Home Chat: answered through the bot's session number
    key: str = ""  # what makes it the same ask on the next poll
    n: int | None = None  # the session number a chat got

    @property
    def notice(self) -> str:
        """The overlay's key for it: a chat by its session number, so the question the same chat asked
        through AirVibe ("[ask] ...", ``agent:<n>``) and through Orca's list is one entry; an item's question by the
        item and the question's place in it, not the event that posted it, so a re-posted question is the same
        entry (``key`` keeps the event: that is what an answer by voice is matched against)."""
        if self.kind == "chat" and self.n is not None:
            return f"agent:{self.n}"
        if self.kind == "item":
            head, _, i = self.key.rpartition(":")
            return f"{head.rpartition(':')[0]}:{i}"
        return self.key

    def choice(self, pick: Pick, lang: str = "zh") -> str | None:
        """What to send for ``pick``; None when it names an option this ask does not have. A chat's question
        comes without its options (Orca shows only the text), so there the pick goes in words the agent reads."""
        if not self.options and (pick.recommended or pick.option is not None):
            return _t(SAY_REC, lang) if pick.recommended else _t(SAY_OPTION, lang).format(k=pick.option)
        if pick.recommended:
            return self.options[self.recommended] if self.recommended is not None else None
        if pick.option is not None:
            return self.options[pick.option - 1] if 0 < pick.option <= len(self.options) else None
        low = pick.words.lower()
        return next((o for o in self.options if o.lower() == low), pick.words)

    def has_option(self, words: str) -> bool:
        return any(o.lower() == words.lower() for o in self.options)


def item_asks(bot: str, item: dict) -> list[Ask]:
    """The questions of one Needs-you item (Orca's ``question.decisions``; the gist when it asked in prose)."""
    q = item.get("question") or {}
    chat = item.get("chat") or {}
    base = {"kind": "item", "who": bot, "session": str(chat.get("id") or ""), "item": item.get("number"),
            "title": str(item.get("title") or ""), "home": chat.get("kind") == "home"}
    tag = f"item:{item.get('uid', '')}:{q.get('eventId') or item.get('lastEventId') or ''}"
    asks = []
    for i, d in enumerate(q.get("decisions") or []):
        replies = [r for r in d.get("replies") or [] if isinstance(r, dict) and r.get("label")]
        rec = next((k for k, r in enumerate(replies) if r.get("recommended")), None)
        asks.append(Ask(question=str(d.get("question") or ""), options=[str(r["label"]) for r in replies],
                        recommended=rec, key=f"{tag}:{i}", **base))
    if not asks:
        text = str(q.get("gist") or q.get("text") or item.get("title") or "")
        asks.append(Ask(question=text, key=f"{tag}:0", **base))
    return asks


def first_line(text: str, limit: int = 120) -> str:
    line = next((x.strip() for x in (text or "").splitlines() if x.strip()), "")
    line = re.sub(r"[`*#>]|\[([^\]]*)\]\([^)]*\)", r"\1", line).strip()
    return line[:limit] + ("…" if len(line) > limit else "")


ASKS = {"zh": "{who}在问：{q}", "ja": "{who}から質問：{q}", "en": "{who} asks: {q}"}
OPTS = {"zh": "（{opts}{rec}）", "ja": "（{opts}{rec}）", "en": " ({opts}{rec})"}
REC = {"zh": "，推荐 {o}", "ja": "、おすすめは {o}", "en": "; recommended: {o}"}
ANSWER_HINT = {"zh": "直接说答案就会发给它", "ja": "そのまま答えれば送ります", "en": "say the answer and it goes there"}
WAITING_AT_START = {"zh": "有 {count} 件事在等你决定，说「有什么要我决定的」听详情",
                    "ja": "判断待ちが {count} 件あります。「決めることある？」で読み上げます",
                    "en": "{count} thing(s) wait for you; say \"anything for me to decide\" to hear them"}
DECIDE_HEAD = {"zh": "有 {count} 件事等你决定。", "ja": "判断待ちが {count} 件あります。", "en": "{count} thing(s) for you to decide."}
DECIDE_ROW = {"zh": "{i}，{who}：{q}", "ja": "{i}、{who}：{q}", "en": "{i}: {who}: {q}"}
DECIDE_NONE = {"zh": "现在没有要你决定的事", "ja": "いま判断待ちはありません", "en": "Nothing waits for you right now"}
DECIDE_TAIL = {"zh": "说「第一个选推荐的」或「1号选第二个」来回答", "ja": "「1番目はおすすめで」のように答えてください",
               "en": "Answer with e.g. \"first one, recommended\""}
SAY_REC = {"zh": "选推荐的那个", "ja": "おすすめの方で", "en": "the recommended one"}
SAY_OPTION = {"zh": "选第 {k} 个", "ja": "{k} 番目で", "en": "option {k}"}
ALREADY = {"zh": "{who}的这个已经回答过了", "ja": "{who}のその質問は回答済みです", "en": "{who}'s question was already answered"}
ANSWERED = {"zh": "已回复{who}：{answer}", "ja": "{who}に返答しました：{answer}", "en": "Answered {who}: {answer}"}
NO_SUCH = {"zh": "没有第 {i} 件，现在有 {count} 件", "ja": "{i} 件目はありません（{count} 件）",
           "en": "There is no number {i}; there are {count}"}
NO_OPTION = {"zh": "{who}的这个问题没有那个选项：{opts}", "ja": "その選択肢はありません：{opts}",
             "en": "That question has no such option: {opts}"}
WHICH_ONE = {"zh": "有 {count} 件在等，说是第几个", "ja": "{count} 件あります。何番目か言ってください",
             "en": "{count} are open: say which one"}
DEFERRED = {"zh": "好，先放着，{who}的问题还在", "ja": "了解、{who}の質問は保留にします", "en": "OK, {who}'s question stays open"}
ITEM_MSG = {"zh": "[语音回答 #{item}「{title}」] {q} → {answer}", "ja": "[音声で回答 #{item}「{title}」] {q} → {answer}",
            "en": "[Voice answer, item #{item} \"{title}\"] {q} → {answer}"}
STATUS_WORKING = {"zh": "{count} 个在干活：{names}。", "ja": "作業中 {count} 件：{names}。", "en": "{count} working: {names}."}
STATUS_WAITING = {"zh": "{count} 个在等你：{names}。", "ja": "あなた待ち {count} 件：{names}。", "en": "{count} waiting for you: {names}."}
STATUS_IDLE = {"zh": "其余 {count} 个空闲。", "ja": "ほか {count} 件は待機中。", "en": "{count} idle."}
STATUS_NONE = {"zh": "Orca 里没有打开的会话", "ja": "Orca に開いている会話はありません", "en": "No chats are open in Orca"}
SEP = {"zh": "、", "ja": "、", "en": ", "}


def _t(table: dict, lang: str) -> str:
    return table.get(lang, table["en"])


def ask_body(ask: Ask, lang: str) -> str:
    """The question's first line, its options and the recommended one."""
    text = first_line(ask.question)
    if ask.options:
        rec = _t(REC, lang).format(o=ask.options[ask.recommended]) if ask.recommended is not None else ""
        text += _t(OPTS, lang).format(opts=" / ".join(ask.options), rec=rec)
    return text


def ask_text(ask: Ask, lang: str) -> str:
    """The question as said when it comes up: who asks, then the question."""
    return _t(ASKS, lang).format(who=ask.who, q=ask_body(ask, lang))


def decisions_text(asks: list[Ask], lang: str) -> str:
    if not asks:
        return _t(DECIDE_NONE, lang)
    rows = [_t(DECIDE_ROW, lang).format(i=i, who=a.who, q=ask_body(a, lang)) for i, a in enumerate(asks, 1)]
    return " ".join([_t(DECIDE_HEAD, lang).format(count=len(asks)), *rows, _t(DECIDE_TAIL, lang)])


def agent_name(row: dict, bots: set[str]) -> str:
    """A bot's chats go by the bot's name, other chats by their title (short)."""
    ws = str(row.get("workspace") or "")
    if ws in bots:
        return ws
    title = str(row.get("title") or ws or row.get("orcaSessionId", "")[:8])
    return title[:16] + ("…" if len(title) > 16 else "")


def is_home(row: dict, bots: set[str]) -> bool:
    """A bot's Home Chat: Orca lists it in the bot's own workspace under the bot's name."""
    return str(row.get("workspace") or "") in bots and row.get("title") == row.get("workspace")


def _epoch_s(value) -> float:
    """Orca's ``updatedAt`` (epoch milliseconds) in seconds; 0 when missing or not a number."""
    try:
        v = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return round(v / 1000 if v > 1e11 else v, 3)


def board_state(row: dict) -> str:
    state = str(row.get("state") or "")
    return "asking" if state in NEEDS_YOU else "working" if state == "working" else "done" if state == "done" else "idle"


def status_text(rows: list[dict], bots: set[str], lang: str) -> str:
    """Who works, who waits for the user, how many are idle: short enough to hear in a few seconds."""
    if not rows:
        return _t(STATUS_NONE, lang)
    sep = _t(SEP, lang)
    groups: dict[str, list[str]] = {"working": [], "asking": [], "idle": []}
    for row in rows:
        st = board_state(row)
        groups["idle" if st in ("done", "idle") else st].append(agent_name(row, bots))

    def names(xs: list[str]) -> str:
        return sep.join(xs[:4]) + (sep + "…" if len(xs) > 4 else "")

    parts = []
    if groups["working"]:
        parts.append(_t(STATUS_WORKING, lang).format(count=len(groups["working"]), names=names(groups["working"])))
    if groups["asking"]:
        parts.append(_t(STATUS_WAITING, lang).format(count=len(groups["asking"]), names=names(groups["asking"])))
    if groups["idle"]:
        parts.append(_t(STATUS_IDLE, lang).format(count=len(groups["idle"])))
    return (" " if lang == "en" else "").join(parts)


class OrcaVoice:
    """The Orca half of :class:`airvibe.vibe_hub.VibeHub`: watching what waits for the user, the spoken decisions
    list and status. Blocking CLI calls run in a thread; events are emitted on the event loop only."""

    ITEMS_S = 30.0  # bots' Needs-you items are checked this often (one CLI call per bot)
    DECISIONS_S = 600.0  # picks ("第一个选推荐的") refer to the list read out this recently

    def _init_orca_voice(self) -> None:
        self.asks: dict[str, Ask] = {}  # what Orca waits on the user for, by Ask.key
        self.answer_to: Ask | None = None  # the next command that names no target answers this
        self.decisions: list[Ask] = []  # the list read out last ("有什么要我决定的"), for picks by number
        self._decisions_at = -1e9
        self._orca_rows: list[dict] = []
        self._orca_shown = ""
        self._items_at = -1e9
        self._polled = False
        self._watch: asyncio.Task | None = None
        self._bots: set[str] = set()
        self._answered: dict[str, tuple[str, float]] = {}  # answered by voice -> (the question, when)

    def _say(self, text: str) -> None:
        """Read out what the user asked for (status, the decisions list, what was sent): an answer to the user's
        own command, so also in conversation mode with "播报" off."""
        self._speak(text, self.lang, own=True)

    def _tell(self, text: str, **extra) -> None:
        self.emit({"type": "vibe_answered", "text": text, "sent": False, **extra})
        self._say(text)

    # ---- watching ----
    def start_watch(self) -> None:
        """Poll Orca in the background (Orca mode only; once). Needs a running event loop."""
        if not self.orca or self._watch is not None or not self.settings.orca_poll_s:
            return
        self._watch = asyncio.ensure_future(self._watch_loop())

    async def _watch_loop(self) -> None:
        while True:
            try:
                await self.orca_poll()
            except OrcaError as exc:  # Orca not running: try again next round
                log.debug("orca poll: %s", exc)
            except Exception:  # the watch must outlive one bad round
                log.warning("orca poll failed", exc_info=True)
            await asyncio.sleep(max(1.0, float(self.settings.orca_poll_s)))

    async def orca_poll(self, items: bool | None = None) -> None:
        """One round: refresh the board, announce chats that stopped for the user and new Needs-you items."""
        cli = self._orca_cli
        rows = await asyncio.to_thread(cli.agents)
        self._orca_rows = rows
        if items is None:
            items = time.monotonic() - self._items_at >= self.ITEMS_S
        if items or not self._bots:
            self._bots = set(await asyncio.to_thread(cli.bots))
        found: dict[str, Ask] = {}
        seen: set[str] = set()  # keys still waiting in Orca, answered by voice or not
        for row in rows:
            sid = str(row.get("orcaSessionId") or "")
            if not sid or row.get("state") not in NEEDS_YOU:
                continue
            key = f"chat:{sid}"
            seen.add(key)
            ask = self.asks.get(key)
            question = ask.question if ask else ""
            if key in self._answered:  # answered by voice: Orca's list can say "waiting" a while longer
                answered, _ = self._answered[key]
                # a new question already (it used to be hidden for a minute after the answer): listed now
                question = await asyncio.to_thread(cli.question, sid, True)
                if not question or question == answered:  # no new question open: the same stop
                    continue
                del self._answered[key]  # it stopped again, on a new question
            if ask is None:
                question = question or await asyncio.to_thread(cli.question, sid)
                ask = Ask("chat", agent_name(row, self._bots), question or str(row.get("lastAssistantMessage") or ""),
                          sid, key=key, home=is_home(row, self._bots))
            found[key] = ask
        if items:
            self._items_at = time.monotonic()
            for bot in sorted(self._bots):
                for item in await asyncio.to_thread(cli.items, bot):
                    if str(item.get("status") or "").replace("-", "_") != "needs_you":
                        continue
                    for ask in item_asks(bot, item):
                        seen.add(ask.key)
                        if ask.key not in self._answered:  # answered: the bot has the answer in its chat
                            found.setdefault(ask.key, self.asks.get(ask.key) or ask)
        else:  # between item rounds the items known from the last one stay
            found.update({k: a for k, a in self.asks.items() if a.kind == "item"})
            seen.update(k for k in self._answered if k.startswith("item:"))
        self._answered = {k: v for k, v in self._answered.items() if k in seen}
        new = [a for k, a in found.items() if k not in self.asks]
        for key, ask in self.asks.items():  # first, so a question re-posted on the same item is one entry
            if key not in found:
                self._settled(ask)
        self.asks = found
        first, self._polled = not self._polled, True
        for ask in new:
            if ask.kind == "chat":
                ask.n = self._bind(OrcaTarget("bot", ask.who) if ask.home else OrcaTarget("chat", ask.who, ask.session))
                st = self.status.setdefault(ask.n, {"agent": ask.n, "state": "idle", "summary": "", "tool": "",
                                                    "worktree": "", "target": ask.who})
                st["asking"] = first_line(ask.question, 80)
        if first and new:  # what already waited when AirVibe started: one line, the details on request
            text = _t(WAITING_AT_START, self.lang).format(count=len(new))
            # the overlay keeps each one until it is settled: it shows the latest with the count
            self.emit({"type": "vibe_ask", "kind": "summary", "question": text, "options": [], "text": text, "orca": True,
                       "asks": [{"key": a.notice, "text": ask_text(a, self.lang)} for a in new]})
            # what was already listed before a restart is shown again, without a sound or a spoken line
            fresh = [a.notice for a in new if self._wait_open(a)]
            if fresh:
                self._speak(text, self.lang, kind="waiting")
                self._chime(fresh)  # with "播报" off: one sound for all of them
        else:
            for ask in new:
                self._announce(ask)
        if items:  # chats and items have both been looked at since the restart
            self.waiting.restored()
        if any(a.kind == "chat" for a in new):
            self._board()
        else:
            self._save_state()  # what is listed survives a restart (only written when it changed)
        self._emit_orca_board()

    def _settled(self, ask: Ask) -> None:
        """It no longer waits (answered in Orca or by voice, or dropped)."""
        if self.answer_to is not None and self.answer_to.key == ask.key:
            self.answer_to = None
        self.talk.drop(f"ask:{ask.key}")  # still queued to be read: not news any more
        if ask.n is not None and ask.n in self.status:
            self.status[ask.n].pop("asking", None)
        self.emit({"type": "vibe_ask_settled", "key": ask.notice, "who": ask.who})  # the overlay's ❓ goes
        self.waiting.settle(ask.notice)

    def _wait_open(self, ask: Ask) -> bool:
        """List it; True when it is new there (the sound)."""
        return self.waiting.open(ask.notice, ask.kind, ask.who, ask_text(ask, self.lang))

    def _announce(self, ask: Ask) -> None:
        text = ask_text(ask, self.lang)
        self.answer_to = ask
        self.emit({"type": "vibe_ask", "kind": "question", "agent": ask.n, "who": ask.who, "question": ask.question[:1000],
                   "options": ask.options, "recommended": ask.recommended, "text": text, "orca": True, "key": ask.notice})
        if not self._wait_open(ask):  # seen before (it flickered, or was re-posted): shown, not announced again
            return
        self._chime([ask.notice])  # "播报" off: a short sound instead of the spoken question, once per burst
        stop = "" if text[-1:] in "。？！?!.）)" else ". " if self.lang == "en" else "。"
        self._speak(text + stop + (" " if self.lang == "en" and not stop else "") + _t(ANSWER_HINT, self.lang), self.lang,
                    kind=f"ask:{ask.key}")
        if self._notify:
            self._notify(f"{PRODUCT} · " + text)

    def _emit_orca_board(self) -> None:
        """Orca's own chats and bots with their state, for the overlay and the console (only when it changed)."""
        by_session = {t.session: n for n, t in self.targets.items() if t.session}
        by_bot = {t.name: n for n, t in self.targets.items() if t.kind == "bot"}
        agents = []
        for row in self._orca_rows:
            sid = str(row.get("orcaSessionId") or "")
            name = agent_name(row, self._bots)
            bot = name in self._bots
            agents.append({"id": sid, "name": name, "kind": "bot" if bot else str(row.get("kind") or "chat"),
                           "state": board_state(row), "n": by_session.get(sid, by_bot.get(name) if bot else None),
                           "last": first_line(str(row.get("lastAssistantMessage") or ""), 90),
                           # the whole title, the worktree or folder it runs in, the reply's start as written, when
                           # it last moved
                           "title": str(row.get("title") or "")[:200], "workspace": str(row.get("workspace") or ""),
                           "repo": str(row.get("repo") or ""),
                           "text": str(row.get("lastAssistantMessage") or "")[:400],
                           "updated": _epoch_s(row.get("updatedAt"))})
        # "updated" moves on every round while a chat works: it rides along, but alone it does not re-send
        shown = json.dumps([{k: v for k, v in a.items() if k != "updated"} for a in agents], ensure_ascii=False,
                           sort_keys=True)
        if shown != self._orca_shown:
            self._orca_shown = shown
            self.emit({"type": "vibe_orca", "agents": agents})

    # ---- spoken queries ----
    async def orca_query(self, text: str) -> bool:
        """"有什么要我决定的" / "现在都在干嘛" / "先不管" / a pick from the list read out: handled here (True)."""
        q = parse_orca_query(text)
        if q == "decide":
            await self.list_decisions()
            return True
        if q == "status":
            await self.orca_status()
            return True
        if q == "defer" and self.answer_to is not None:
            ask, self.answer_to = self.answer_to, None
            self._tell(_t(DEFERRED, self.lang).format(who=ask.who), who=ask.who)
            return True
        listed = self.decisions and time.monotonic() - self._decisions_at < self.DECISIONS_S
        pick = parse_pick(text) if listed else None
        if pick and (pick.explicit or pick.recommended or pick.option is not None
                     or (pick.words and any(a.has_option(pick.words) for a in self.decisions))):
            await self._pick(pick)
            return True
        return False

    async def list_decisions(self) -> list[Ask]:
        """Every open ask, fresh from Orca, read out with numbers to pick by."""
        try:
            await self.orca_poll(items=True)
        except OrcaError as exc:
            self.emit({"type": "vibe_error", "error": f"Orca: {exc}"})
            return []
        self.decisions = sorted(self.asks.values(), key=lambda a: (a.kind != "chat", a.who, a.item or 0))
        self._decisions_at = time.monotonic()
        text = decisions_text(self.decisions, self.lang)
        self.emit({"type": "vibe_decisions", "text": text, "items": [
            {"i": i, "kind": a.kind, "who": a.who, "question": first_line(a.question, 200), "options": a.options,
             "recommended": a.recommended, "item": a.item, "agent": a.n} for i, a in enumerate(self.decisions, 1)]})
        self._say(text)
        return self.decisions

    async def orca_status(self) -> str:
        """Who works, who waits, how many are idle, from ``orca agent list``; shown and read out."""
        try:
            rows = await asyncio.to_thread(self._orca_cli.agents)
            if not self._bots:
                self._bots = set(await asyncio.to_thread(self._orca_cli.bots))
        except OrcaError as exc:
            self.emit({"type": "vibe_error", "error": f"Orca: {exc}"})
            return ""
        self._orca_rows = rows
        self._emit_orca_board()
        text = status_text(rows, self._bots, self.lang)
        self.emit({"type": "vibe_status", "text": text})
        self._say(text)
        return text

    async def _pick(self, pick: Pick) -> None:
        still = [a for a in self.decisions if a.key in self.asks]
        if pick.which is None and len(still) != 1:
            self._tell(_t(WHICH_ONE, self.lang).format(count=len(still)))
            return
        if pick.which is not None and not 0 < pick.which <= len(self.decisions):
            self._tell(_t(NO_SUCH, self.lang).format(i=pick.which, count=len(self.decisions)))
            return
        ask = self.decisions[pick.which - 1] if pick.which is not None else still[0]
        if ask.key in self._answered:
            self._tell(_t(ALREADY, self.lang).format(who=ask.who), who=ask.who)
            return
        await self.answer(ask, pick=pick)

    async def answer(self, ask: Ask, text: str = "", pick: Pick | None = None,
                     images: list[bytes] | None = None) -> int | None:
        """Send the user's answer to the chat that asks and say what was sent; the session it went to. A spoken
        answer (``text``) is sent as said, except "推荐的" / "第二个" / an option's label, which become that option."""
        if pick is None:
            said = parse_pick(text)
            pure = said and said.which is None and (said.recommended or said.option is not None or ask.has_option(said.words))
            pick = said if pure and ask.options else Pick(None, words=text)
        choice = ask.choice(pick, self.lang)
        if not choice:
            self._tell(_t(NO_OPTION, self.lang).format(who=ask.who, opts=" / ".join(ask.options) or "—"), who=ask.who)
            return None
        if ask.kind == "chat":  # its turn is still open: the answer goes into it
            n = ask.n if ask.n is not None else self._bind(
                OrcaTarget("bot", ask.who) if ask.home else OrcaTarget("chat", ask.who, ask.session))
            message, now = choice, True
        else:  # into the chat the item lives in, saying which item and question it answers
            n = self._bind(OrcaTarget("bot", ask.who) if ask.home else OrcaTarget("chat", ask.who, ask.session))
            message, now = _t(ITEM_MSG, self.lang).format(item=ask.item, title=ask.title, q=first_line(ask.question),
                                                          answer=choice), False
        self.current = n
        agent = self._agent(n)
        self._board()
        self.asks.pop(ask.key, None)
        self._answered[ask.key] = (ask.question, time.monotonic())
        self._settled(ask)
        await agent.send(message, images, now=now)
        text = _t(ANSWERED, self.lang).format(who=ask.who, answer=choice)
        self.emit({"type": "vibe_answered", "who": ask.who, "agent": n, "answer": choice, "text": text, "sent": True})
        self._say(text)
        return n
