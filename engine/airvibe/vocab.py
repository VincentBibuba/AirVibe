"""Learn the user's words from their own corrections of dictated text.

A few seconds after a dictation is typed, the target field is read again (UI Automation, never a password
field; :func:`airvibe.focus_context.read_field`). The stretch AirVibe typed is found between the text that was
before and after the cursor, and compared with what AirVibe typed. When the user replaced a word or a name
there ("绘画" -> "会话", "Agent falls out" -> "Agentforce"), the pair is proposed. A pair that comes back
``repeat`` times is kept on its own; the console keeps or dismisses one with a click.

What is kept feeds recognition and the polish: the corrected spelling becomes a hotword and a term for the
polish, and when the wrong spelling came from the speech model itself (it is in what was heard) the pair
also becomes a correction applied after recognition. Only the word pairs are stored, never the field's
text. The file lives in the engine's data folder (``[vibe] vocab_file``, default
``<data_dir>/vocabulary.json``).
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
import time
from difflib import SequenceMatcher
from pathlib import Path

log = logging.getLogger(__name__)

_CJK = "぀-ヿ㐀-鿿豈-﫿"
_TOKEN = re.compile(rf"[A-Za-z0-9](?:[A-Za-z0-9_'+#.-]*[A-Za-z0-9_+#])?|[{_CJK}]|\S")
_WORDY = re.compile(r"^[A-Za-z0-9]")
_IS_CJK = re.compile(rf"^[{_CJK}]$")
_MEANINGFUL = re.compile(rf"[A-Za-z{_CJK}]")
_PUNCT = re.compile(rf"[^\w{_CJK}]+")

ANCHOR = 40  # characters of the text before / after the cursor used to find the typed stretch again
MIN_SIMILAR = 0.5  # below this the user rewrote the text instead of fixing a word
MAX_EDITS = 3  # more replaced spans than this: a rewrite too
MAX_PAIR = 24  # characters per side; longer is a phrase, not a word
GARBLED_SIMILAR = 0.4  # a typed stretch of 20 characters or more, against the field, character by character
_RUN = re.compile(r"([^\s\d])\1{3,}")  # one character 4 times or more: "....", "IIIII", "。。。。"


def tokens(text: str) -> list[str]:
    """Latin words and numbers whole, every CJK / kana character on its own, other symbols one by one."""
    return _TOKEN.findall(text or "")


def join_tokens(toks: list[str]) -> str:
    out = ""
    for t in toks:
        if out and _WORDY.match(t) and _WORDY.match(out[-1]):
            out += " "
        out += t
    return out


def locate_edit(field: str, before: str, after: str, typed: str) -> str | None:
    """What now stands where AirVibe typed ``typed``: the field text between the end of ``before`` and the
    start of ``after`` (both as they were when dictation started). None when it cannot be found."""
    if not field or not typed:
        return None
    b, a = before[-ANCHOR:], after[:ANCHOR]
    starts = [0] if not b.strip() else []
    i = field.find(b) if b.strip() else -1
    while i >= 0 and len(starts) < 5:
        starts.append(i + len(b))
        i = field.find(b, i + 1)
    best, best_score = None, -1.0
    for s in starts:
        e = field.find(a, s) if a.strip() else len(field)
        if e < 0:
            continue
        region = field[s:e]
        if len(region) > 3 * len(typed) + 50:
            continue
        score = SequenceMatcher(None, region, typed, autojunk=False).ratio()
        if score > best_score:
            best, best_score = region, score
    return best


def looks_garbled(typed: str, region: str) -> bool:
    """The field shows something other than what AirVibe typed (an input method mangled the key events:
    "Please add a unit test" came out as "Please ssst ......"): nothing to learn from it."""
    if any(m.group(0) not in typed for m in _RUN.finditer(region)):
        return True
    return len(typed) >= 20 and SequenceMatcher(None, typed, region, autojunk=False).ratio() < GARBLED_SIMILAR


def _expand_single_cjk(ta: list[str], tb: list[str], i1: int, i2: int, j1: int, j2: int):
    """One CJK character replaced by another ("绘话" -> "会话" seen as 绘 -> 会) says little alone: take the
    neighbouring unchanged character along so the pair is a word."""
    if i2 - i1 == 1 and j2 - j1 == 1 and _IS_CJK.match(ta[i1]) and _IS_CJK.match(tb[j1]):
        if i2 < len(ta) and j2 < len(tb) and ta[i2] == tb[j2] and _IS_CJK.match(ta[i2]):
            return i1, i2 + 1, j1, j2 + 1
        if i1 > 0 and j1 > 0 and ta[i1 - 1] == tb[j1 - 1] and _IS_CJK.match(ta[i1 - 1]):
            return i1 - 1, i2, j1 - 1, j2
    return i1, i2, j1, j2


def _good_pair(wrong: str, right: str) -> bool:
    w, r = wrong.strip(), right.strip()
    if not w or not r or w == r:
        return False
    if len(w.replace(" ", "")) < 2 or len(r.replace(" ", "")) < 2 or len(w) > MAX_PAIR or len(r) > MAX_PAIR:
        return False
    if not _MEANINGFUL.search(r):  # numbers and punctuation are content, not vocabulary
        return False
    return _PUNCT.sub("", w) != _PUNCT.sub("", r)  # only punctuation changed


def corrections_between(typed: str, edited: str) -> list[tuple[str, str]]:
    """(what AirVibe typed, what the user made of it) for each word the user replaced; [] when the user
    rewrote the text, deleted it, or only added to it."""
    ta, tb = tokens(typed), tokens(edited)
    if not ta or not tb or ta == tb:
        return []
    sm = SequenceMatcher(None, ta, tb, autojunk=False)
    if sm.ratio() < MIN_SIMILAR:
        return []
    ops = [op for op in sm.get_opcodes() if op[0] != "equal"]
    if len(ops) > MAX_EDITS:
        return []
    pairs = []
    for tag, i1, i2, j1, j2 in ops:
        if tag != "replace":
            continue
        i1, i2, j1, j2 = _expand_single_cjk(ta, tb, i1, i2, j1, j2)
        wrong, right = join_tokens(ta[i1:i2]), join_tokens(tb[j1:j2])
        if _good_pair(wrong, right):
            pairs.append((wrong, right))
    return pairs


@dataclasses.dataclass
class Pair:
    wrong: str
    right: str
    count: int = 1
    heard: bool = False  # the wrong spelling came from the speech model (it was in what was heard)
    first: str = ""
    last: str = ""
    app: str = ""
    how: str = ""  # learned: "repeat" or "click"

    @property
    def key(self) -> str:
        return f"{self.wrong}→{self.right}"


class Vocabulary:
    """Proposed and learned word pairs in a small JSON file. Used on the event loop only."""

    def __init__(self, path: Path | str, repeat: int = 2) -> None:
        self.path = Path(path)
        self.repeat = max(1, int(repeat))
        self.candidates: dict[str, Pair] = {}
        self.learned: dict[str, Pair] = {}
        self.dismissed: set[str] = set()
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("could not read %s; starting with no learned words", self.path)
            return
        fields = {f.name for f in dataclasses.fields(Pair)}
        for name in ("candidates", "learned"):
            for d in data.get(name) or []:
                if isinstance(d, dict) and d.get("wrong") and d.get("right"):
                    p = Pair(**{k: v for k, v in d.items() if k in fields})
                    getattr(self, name)[p.key] = p
        self.dismissed = set(data.get("dismissed") or [])

    def save(self) -> None:
        data = {"version": 1, "candidates": [dataclasses.asdict(p) for p in self.candidates.values()],
                "learned": [dataclasses.asdict(p) for p in self.learned.values()], "dismissed": sorted(self.dismissed)}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            log.warning("could not save %s", self.path, exc_info=True)

    def propose(self, wrong: str, right: str, heard: bool = False, app: str = "") -> Pair | None:
        """Count one correction; the pair (learned once it repeats) or None when dismissed or known."""
        p = Pair(wrong, right)
        if p.key in self.dismissed or p.key in self.learned:
            return None
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        old = self.candidates.get(p.key)
        if old:
            old.count += 1
            old.heard = old.heard or heard
            old.last, old.app = now, app or old.app
            p = old
        else:
            p = Pair(wrong, right, heard=heard, first=now, last=now, app=app)
            self.candidates[p.key] = p
        if p.count >= self.repeat:
            self._learn(p, "repeat")
        self.save()
        return p

    def _learn(self, p: Pair, how: str) -> None:
        self.candidates.pop(p.key, None)
        p.how = how
        self.learned[p.key] = p

    def keep(self, key: str) -> bool:
        p = self.candidates.get(key)
        if not p:
            return False
        self._learn(p, "click")
        self.save()
        return True

    def dismiss(self, key: str) -> bool:
        """Drop a proposal, or forget a learned pair; either way it is never proposed again."""
        found = self.candidates.pop(key, None) or self.learned.pop(key, None)
        if not found:
            return False
        self.dismissed.add(key)
        self.save()
        return True

    def hotwords(self) -> list[str]:
        return list(dict.fromkeys(p.right for p in self.learned.values()))

    def corrections(self) -> dict[str, str]:
        return {p.wrong: p.right for p in self.learned.values() if p.heard}

    def snapshot(self) -> dict:
        return {"candidates": [{**dataclasses.asdict(p), "key": p.key} for p in self.candidates.values()],
                "learned": [{**dataclasses.asdict(p), "key": p.key} for p in self.learned.values()],
                "repeat": self.repeat}


def with_learned(stt, vocab: Vocabulary | None):
    """``stt`` (a VibeStt) with the learned hotwords and corrections added; the config's own entries win."""
    if vocab is None or not vocab.learned:
        return stt
    return dataclasses.replace(stt, hotwords=list(dict.fromkeys([*stt.hotwords, *vocab.hotwords()])),
                               corrections={**vocab.corrections(), **stt.corrections})
