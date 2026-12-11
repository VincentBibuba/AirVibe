"""Tell the user on their phone when vibe work finishes or fails, while they are away from the computer.

The message goes through a command the user configures, so any channel works (a Feishu or Slack bot CLI,
ntfy, a script) and no account id lives in the code::

    [vibe]
    notify_cmd = ["lark-cli", "im", "+messages-send", "--user-id", "ou_xxx", "--as", "bot", "--text", "{text}"]
    notify_away_s = 300     # only after this long without keyboard or mouse input (0 = always)

``{text}`` is replaced by the message; the command runs without a shell, so the text needs no quoting.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

log = logging.getLogger(__name__)


def idle_seconds() -> float | None:
    """Seconds since the last keyboard or mouse input on this machine; None when the OS does not say."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    info = LASTINPUTINFO(cbSize=ctypes.sizeof(LASTINPUTINFO))
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return None
    now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
    return ((now - info.dwTime) & 0xFFFFFFFF) / 1000.0


@dataclass
class Notifier:
    cmd: Sequence[str] = field(default_factory=list)
    away_s: float = 300.0
    idle: Callable[[], float | None] = idle_seconds
    run: Callable[[list[str]], None] | None = None  # tests replace the subprocess call

    @classmethod
    def from_config(cls, section: dict | None) -> Notifier:
        sec = section or {}
        cmd = sec.get("notify_cmd") or []
        if isinstance(cmd, str):  # a single string is one program without arguments
            cmd = [cmd]
        return cls(cmd=[str(c) for c in cmd], away_s=float(sec.get("notify_away_s", 300)))

    @property
    def enabled(self) -> bool:
        return bool(self.cmd)

    def away(self) -> bool:
        if self.away_s <= 0:
            return True
        idle = self.idle()
        return idle is None or idle >= self.away_s  # unknown: better a message too many than none

    def __call__(self, text: str) -> bool:
        """Send ``text`` if the user is away; returns whether it was sent (handed to the command)."""
        if not self.cmd or not text.strip() or not self.away():
            return False
        args = [part.replace("{text}", text) for part in self.cmd]
        if not any("{text}" in part for part in self.cmd):
            args.append(text)
        if self.run:
            self.run(args)
        else:
            threading.Thread(target=self._exec, args=(args,), daemon=True).start()  # never hold up the session
        return True

    @staticmethod
    def _exec(args: list[str]) -> None:
        try:
            r = subprocess.run(args, capture_output=True, timeout=60, check=False,
                               creationflags=0x08000000 if sys.platform == "win32" else 0)  # no console window
            if r.returncode:
                log.warning("notify command failed (%s): %s", r.returncode, r.stderr[-300:])
        except (OSError, subprocess.SubprocessError):
            log.warning("notify command could not run", exc_info=True)
