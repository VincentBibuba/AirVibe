"""What waits on the owner: the one list behind the overlay's ❓ notice and the ask sound.

Every source of a question opens an entry here: an Orca chat that stopped for the owner (``chat``), one question
of a bot's Needs-you item (``item``), an AirVibe session's own ``[ask]`` or permission stop (``session``). An entry's
key is the overlay's (``agent:<n>`` for a chat or a session, ``item:<uid>:<i>`` for an item's question), so the
same thing seen again is the same entry.

The sound is for an entry that was not in the list before, and only once: not when it is seen again, not when it
left and came back within ``FLAP_S`` (a chat whose state flickers, an item whose question was re-posted), not when
it was already listed before AirVibe restarted. Every change goes to the overlay as the whole list
(``vibe_waiting``), so the notice always shows exactly what is listed here, whatever its source. Each sound, each
new entry and each settled one is a line in ``vibe_asks.log`` (next to ``vibe_state.json``), to check later
which entry made which sound.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

SOURCES = ("chat", "item", "session")
FLAP_S = 120.0  # an entry back within this long of leaving is the same one: shown again, no sound
LOG_MAX = 512 * 1024  # vibe_asks.log is moved to vibe_asks.log.1 beyond this


@dataclass
class Entry:
    key: str
    source: str  # one of SOURCES
    who: str
    text: str  # as the overlay shows it ("修登录页在问：…")
    since: float  # epoch seconds, when it came


class WaitList:
    """The open entries, oldest first. ``open`` says whether an entry is new (it gets the sound); ``settle`` takes
    one off. ``emit`` gets a ``vibe_waiting`` event with the whole list after every change."""

    def __init__(self, emit: Callable[[dict], None], log_path: Path | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.emit = emit
        self.log_path = log_path
        self.clock = clock
        self.entries: dict[str, Entry] = {}
        self._gone: dict[str, float] = {}  # key -> when it left (clock), for FLAP_S
        self._before: set[str] = set()  # listed when AirVibe last stopped: no sound when seen again

    # ---- the list ----
    def restore(self, keys) -> None:
        """Keys that were listed when AirVibe last stopped (vibe_state.json)."""
        self._before = {str(k) for k in keys or [] if k}

    def restored(self) -> None:
        """The first full look after a restart is done: what was listed before and is gone now is forgotten."""
        self._before.clear()

    def open(self, key: str, source: str, who: str, text: str) -> bool:
        """``key`` waits on the owner. True when it is new: not listed now, not back within ``FLAP_S`` of
        leaving, not listed before the restart. Seen again, only its text is updated."""
        now = self.clock()
        cur = self.entries.get(key)
        if cur is not None:
            if (cur.text, cur.who) != (text, who):
                cur.text, cur.who = text, who
                self._send()
            return False
        left = self._gone.pop(key, None)
        before = key in self._before
        self._before.discard(key)
        new = not before and (left is None or now - left >= FLAP_S)
        self.entries[key] = Entry(key, source, who, text, round(time.time(), 3))
        how = "new" if new else "back (restart)" if before or left is None else f"back after {now - left:.0f}s"
        self._log(how, key, source, text)
        self._send()
        return new

    def settle(self, key: str) -> bool:
        """It no longer waits (answered, handled in Orca, moved on). True when it was listed."""
        e = self.entries.pop(key, None)
        if e is None:
            return False
        now = self.clock()
        self._gone = {k: t for k, t in self._gone.items() if now - t < FLAP_S}
        self._gone[key] = now
        self._log("settled", key, e.source, e.text)
        self._send()
        return True

    def chimed(self, keys: list[str], played: bool, why: str = "") -> None:
        """The sound for these new entries: played, or why not (one line per entry)."""
        for key in keys:
            e = self.entries.get(key)
            source, text = (e.source, e.text) if e else ("?", "")
            self._log("chime" if played else f"no sound ({why or 'quiet'})", key, source, text)

    @property
    def keys(self) -> list[str]:
        return list(self.entries)

    def snapshot(self) -> dict:
        return {"type": "vibe_waiting", "entries": [
            {"key": e.key, "source": e.source, "who": e.who, "text": e.text, "since": e.since}
            for e in self.entries.values()]}

    def _send(self) -> None:
        self.emit(self.snapshot())

    # ---- the log ----
    def _log(self, what: str, key: str, source: str, text: str) -> None:
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {what}: {key} [{source}] {text[:120]}".replace("\n", " ")
        log.info("ask %s", line)
        if not self.log_path:
            return
        try:
            if self.log_path.exists() and self.log_path.stat().st_size > LOG_MAX:
                self.log_path.replace(self.log_path.with_name(self.log_path.name + ".1"))
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            log.debug("could not write %s", self.log_path, exc_info=True)
