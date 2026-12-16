"""Hold-to-talk on a single key for vibe mode, like a walkie-talkie: hold to talk, release to send.

Electron cannot take a lone modifier or a mouse button mapped to F13-F24 as a global shortcut, so the
engine watches the keyboard with a low-level hook (pynput). Any key name pynput knows works: "f14" (a
mouse side button mapped to F14 in the mouse software), "shift_r", ...

A modifier (Shift, Ctrl, Alt) is also used for typing, so for those: the key must be held on its own
for ``hold_s`` before listening starts, and pressing any other key while it is held means you are
typing (a capital letter): nothing starts, or a recording that already started is thrown away. Any
other key starts at once and other keys do not matter (you may be typing or moving the mouse while talking).

On macOS the engine does not hook the keyboard: the app does (uiohook, under the Accessibility permission
the user gives the app) and forwards the keys that can be held, and "other" for any other key pressed meanwhile,
to ``POST /keys`` (:func:`app_event`). The same objects decide what a hold means. ``AIRVIBE_APP_KEYS=1`` does the
same anywhere (tests).
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from collections.abc import Callable

log = logging.getLogger(__name__)
APP_HOOKS: list = []  # the hooks the app's key events reach (macOS)


def app_driven() -> bool:
    """The app sees the keys and forwards them (macOS), instead of a hook in the engine."""
    return sys.platform == "darwin" or os.environ.get("AIRVIBE_APP_KEYS") == "1"


def app_event(name: str, down: bool) -> None:
    """A key the app saw: ``name`` as pynput names it (``alt_r``, ``cmd_r``, ``f14``, ``esc``) or ``other``."""
    for hook in [*APP_HOOKS]:  # a callback may stop a hook
        (hook.press if down else hook.release)(name)


def _attach(hook) -> bool:
    if hook not in APP_HOOKS:
        APP_HOOKS.append(hook)
    return True


class HoldKey:
    def __init__(self, on_start: Callable[[], object], on_stop: Callable[[bool], object], key: str = "shift_r",
                 hold_s: float | None = None) -> None:
        self.on_start = on_start
        self.on_stop = on_stop  # on_stop(discard)
        self.key = key
        self.modifier = key.split("_")[0] in ("shift", "ctrl", "alt", "cmd")
        self.hold_s = hold_s if hold_s is not None else (0.25 if self.modifier else 0.0)
        self._down = False
        self._typed = False
        self._started = False
        self._timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self._listener = None

    # -- events (also called directly by tests) ----------------------------------------------
    def press(self, name: str) -> None:
        with self._lock:
            if name == self.key:
                if self._down:  # auto-repeat while held
                    return
                self._down, self._typed, self._started = True, False, False
                self._timer = threading.Timer(self.hold_s, self._fire)
                self._timer.daemon = True
                self._timer.start()
                return
            if self.modifier and self._down and not self._typed:  # typing with Shift held: not a talk
                self._typed = True
                if self._timer:
                    self._timer.cancel()
                if self._started:
                    self._started = False
                    self._call(self.on_stop, True)

    def release(self, name: str) -> None:
        with self._lock:
            if name != self.key or not self._down:
                return
            self._down = False
            if self._timer:
                self._timer.cancel()
            if self._started:
                self._started = False
                self._call(self.on_stop, False)

    def _fire(self) -> None:
        with self._lock:
            if self._down and not self._typed and not self._started:
                self._started = True
                self._call(self.on_start)

    @staticmethod
    def _call(fn, *args) -> None:
        try:
            fn(*args)
        except Exception:
            log.exception("hold-to-talk callback failed")

    # -- the real keyboard ---------------------------------------------------------------------
    def start(self) -> bool:
        """Watch the keyboard; False when no hook is available (not Windows/macOS, pynput missing)."""
        if app_driven():
            return _attach(self)
        try:
            from pynput import keyboard
        except ImportError:
            log.info("pynput not installed: no hold-to-talk key")
            return False

        def name(k) -> str:
            return getattr(k, "name", None) or getattr(k, "char", None) or str(k)

        self._listener = keyboard.Listener(on_press=lambda k: self.press(name(k)),
                                           on_release=lambda k: self.release(name(k)))
        self._listener.daemon = True
        self._listener.start()
        return True

    def stop(self) -> None:
        if self in APP_HOOKS:
            APP_HOOKS.remove(self)
        if self._listener:
            self._listener.stop()
            self._listener = None


class TapKey:
    """One press of ``key`` calls ``on_tap`` once (holding it down does not repeat): the screenshot key."""

    def __init__(self, on_tap: Callable[[], None], key: str = "f12") -> None:
        self.on_tap = on_tap
        self.key = key
        self._down = False
        self._listener = None

    def press(self, name: str) -> None:
        if name != self.key or self._down:
            return
        self._down = True
        HoldKey._call(self.on_tap)

    def release(self, name: str) -> None:
        if name == self.key:
            self._down = False

    def start(self) -> bool:
        if app_driven():
            return _attach(self)
        try:
            from pynput import keyboard
        except ImportError:
            log.info("pynput not installed: no screenshot key")
            return False

        def name(k) -> str:
            return getattr(k, "name", None) or getattr(k, "char", None) or str(k)

        self._listener = keyboard.Listener(on_press=lambda k: self.press(name(k)),
                                           on_release=lambda k: self.release(name(k)))
        self._listener.daemon = True
        self._listener.start()
        return True

    def stop(self) -> None:
        if self in APP_HOOKS:
            APP_HOOKS.remove(self)
        if self._listener:
            self._listener.stop()
            self._listener = None
