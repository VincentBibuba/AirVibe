"""How many finished items the overlay's Vibe board lists, changed by voice for a while.

"显示 10 条已完成" / "显示五条完成的" / "已完成全部显示" / "完成的全部给我看" / "恢复默认" (and "完了を10件表示" /
"完了を全部見せて" / "デフォルトに戻して", "show 10 finished" / "show all finished" / "reset finished") are
handled by AirVibe itself, never sent to a session, a chat or the hub. The value is temporary: the overlay keeps
it until it folds into the pill (a minute without a click or key on it, or "缩小浮窗"), until it leaves vibe
mode, until "恢复默认", or until AirVibe restarts; ``overlay_done_max`` in config stays the default and the
temporary value is never written to settings.
"""

from __future__ import annotations

import re

MAX = 99  # more than any board holds; a larger number is "all"
_I = re.IGNORECASE

_CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
             "八": 8, "九": 9}
_EN_NUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20}


def _number(raw: str) -> int | None:
    """"10" / "１０" / "五" / "十" / "十二" / "二十" / "三十五" / "ten" -> the number; None when it is not one."""
    raw = raw.strip().lower()
    if not raw:
        return None
    if raw.isdigit():  # also full-width digits
        return int(raw)
    if raw in _EN_NUM:
        return _EN_NUM[raw]
    if not all(c in _CN_DIGIT or c == "十" for c in raw) or raw.count("十") > 1:
        return None
    if "十" not in raw:
        return _CN_DIGIT[raw] if len(raw) == 1 else None
    tens, _, ones = raw.partition("十")
    if len(tens) > 1 or len(ones) > 1:
        return None
    return (_CN_DIGIT[tens] if tens else 1) * 10 + (_CN_DIGIT[ones] if ones else 0)


_NUM = r"(?P<n>[0-9０-９]{1,2}|[零〇一二两兩三四五六七八九十]{1,3}|zero|one|two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty)"
_PRE = r"^\s*(?:请|帮我|给我|麻烦|把)?\s*(?:(?:悬?浮窗|面板|列表)(?:里|上|中)?(?:的)?\s*)?"
_END = r"\s*(?:吧|啊|了|一下|下|就行|就好|ね|よ|ください)?\s*[。．.!！?？]*\s*$"
_DONE = r"(?:已经?完成|完成了?)(?:的)?(?:任务|项目?|会话|聊天)?"  # 已完成 / 完成的 / 已完成的任务
_SHOW = r"(?:只|最多)?(?:显示|列出|展示)"  # not 看 / 留: "看一下完成的" is not a count
_UNIT = r"\s*(?:条|個|个|项|項|件)"
_ALL = r"(?:全部|所有|全都|都)"
_SHOW_ALL = r"(?:(?:显示|列|展示)(?:出来)?|列出来?|给我看|让我看|看看?|出来)"
_JA_DONE = r"完了(?:した(?:もの|の|やつ)?|済み)?(?:の(?:もの|項目))?"
_JA_SHOW = r"(?:表示(?:して)?|見せて|出して)"

_SET = [
    re.compile(_PRE + rf"{_SHOW}\s*{_NUM}{_UNIT}?\s*{_DONE}" + _END, _I),  # 显示 10 条已完成 / 显示五条完成的
    re.compile(_PRE + rf"{_DONE}\s*(?:的)?\s*{_SHOW}\s*{_NUM}{_UNIT}?" + _END, _I),  # 已完成显示 10 条
    re.compile(_PRE + rf"{_JA_DONE}\s*(?:を|は)?\s*{_NUM}{_UNIT}\s*{_JA_SHOW}" + _END, _I),  # 完了を10件表示
    re.compile(rf"^\s*(?:please\s+)?(?:show|list)\s+(?:me\s+)?{_NUM}\s+(?:finished|done|completed)(?:\s+(?:ones|items|chats))?"
               r"\s*[.!]*\s*$", _I),
]
_ALL_RE = [
    re.compile(_PRE + rf"{_DONE}\s*(?:的)?\s*{_ALL}\s*{_SHOW_ALL}" + _END, _I),  # 已完成全部显示 / 完成的全部给我看
    re.compile(_PRE + rf"(?:显示|列出|展示)\s*{_ALL}\s*(?:的)?\s*{_DONE}" + _END, _I),  # 显示全部已完成
    re.compile(_PRE + rf"{_JA_DONE}\s*(?:を|は)?\s*(?:全部|すべて|全て)\s*{_JA_SHOW}" + _END, _I),  # 完了を全部見せて
    re.compile(r"^\s*(?:please\s+)?(?:show|list)\s+(?:me\s+)?all\s+(?:the\s+)?(?:finished|done|completed)(?:\s+(?:ones|items|chats))?"
               r"\s*[.!]*\s*$", _I),
]
_DEFAULT_RE = re.compile(
    _PRE + rf"(?:{_DONE}\s*(?:的)?\s*(?:显示)?\s*)?(?:恢复|还原|回到|改回)\s*(?:成|到)?\s*默认(?:值|的?(?:数量|条数))?" + _END
    + r"|^\s*(?:" + _JA_DONE + r"\s*(?:の表示)?\s*(?:を|は)?\s*)?(?:デフォルト|既定)(?:値)?に戻して(?:ください)?\s*[。．.!！]*\s*$"
    + r"|^\s*reset\s+(?:the\s+)?(?:finished|done)(?:\s+(?:ones|items|list))?\s*[.!]*\s*$",
    _I)


def parse_done_show(text: str) -> int | str | None:
    """A number (0..99), "all", "default", or None when ``text`` is not this command (it goes on as usual)."""
    text = text or ""
    if _DEFAULT_RE.match(text):
        return "default"
    if any(p.match(text) for p in _ALL_RE):
        return "all"
    for p in _SET:
        m = p.match(text)
        if m:
            n = _number(m.group("n"))
            if n is None:
                return None
            return "all" if n > MAX else n
    return None


_SAID = {
    "n": {"zh": "已完成显示 {n} 条，收起浮窗后恢复 {d} 条", "ja": "完了を {n} 件表示します（たたむと {d} 件に戻ります）",
          "en": "Showing {n} finished (back to {d} when the overlay folds)"},
    "all": {"zh": "已完成全部显示，收起浮窗后恢复 {d} 条", "ja": "完了を全部表示します（たたむと {d} 件に戻ります）",
            "en": "Showing all finished (back to {d} when the overlay folds)"},
    "default": {"zh": "已完成恢复默认 {d} 条", "ja": "完了の表示を {d} 件に戻しました", "en": "Finished items back to {d}"},
}


def confirmation(show: int | str, default: int, lang: str) -> str:
    """The short line shown on the overlay and read out."""
    key = show if show in ("all", "default") else "n"
    table = _SAID[key]
    return table.get(lang, table["en"]).format(n=show, d=default)
