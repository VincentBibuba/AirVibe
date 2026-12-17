"""Session numbers as people say them, 0 to 100: digits ("12"), Chinese and Japanese ("十二", "二十三", "一百"),
English ("twelve", "twenty-three", "twenty three", "one hundred")."""

from __future__ import annotations

import re

MAX = 100
INVALID = -1  # looks like a number but is none of 0 to 100 ("101", "一二")

_CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_ONES = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
_TEENS = {"zero": 0, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
          "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_SMALL = "|".join([*_TEENS, *_ONES])  # "seventeen" before "seven"

# Regex pieces. Atomic groups: "twenty-three" is never read as "twenty" because of what follows it.
DIGITS = r"(?>\d{1,3})(?!\d)"
CJK = r"(?>[零〇一二两兩三四五六七八九十百]{1,6})"
_WORDS = f"{'|'.join(_TENS)}|{_SMALL}"
ENGLISH = (rf"(?>(?:one\s+)?hundred(?!\s+(?:and\s+)?(?:{_WORDS})\b)"
           rf"|(?:{'|'.join(_TENS)})(?:[\s-]+(?:{'|'.join(_ONES)})\b)?|{_SMALL})\b(?!\s+(?:hundred|thousand|million|point)\b)")


def value(raw: str) -> int:
    """The number, or INVALID."""
    raw = raw.strip().lower()
    if raw.isdigit():  # also full-width digits
        n = int(raw)
        return n if n <= MAX else INVALID
    if raw[:1].isascii():
        words = re.split(r"[\s-]+", raw)
        if words[-1] == "hundred":
            return 100
        return sum({**_ONES, **_TEENS, **_TENS}[w] for w in words)
    if raw in ("百", "一百"):
        return 100
    m = re.fullmatch(r"([一二两兩三四五六七八九]?)十([一二三四五六七八九]?)", raw)
    if m:
        return _CN.get(m.group(1), 1) * 10 + _CN.get(m.group(2), 0)
    return _CN.get(raw, INVALID)
