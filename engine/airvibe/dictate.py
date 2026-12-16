"""Dictation: what you say is typed into whatever window has the keyboard focus (an editor, a terminal,
another agent's prompt such as Orca or T3 Code), using the same local speech model, hotwords and
correction list as voice commands.

Two ways in: hold the dictation key (``[vibe] dictate_key``) and talk, or start a voice command with
"输入：…" / "打字：…" / "入力：…" / "type: …" (with the talk key or the always-on mic and its wake word).
Typing uses Unicode key events, so any script goes in and the clipboard is left alone.
"""

from __future__ import annotations

import logging
import re
import sys
import time

log = logging.getLogger(__name__)

# "输入：…" (traditional: "輸入：…"), "打字，…", "入力して：…", "type: …", "dictate, …": the rest is typed, not sent
# to a session. The separator is required, so "输入框的样式改一下" or "type hints for this module" stay commands.
_TYPE = re.compile(
    r"^\s*(?:请|請|帮我|幫我)?\s*(?:输入|輸入|打字|键入|鍵入|入力(?:して)?|タイプして|type|dictate)\s*[:：，,、]\s*"
    r"(?P<rest>.+)$",
    re.IGNORECASE | re.DOTALL)
# Without a dictation key (the one-key set-up, airvibe.keyadvice "one") saying the word is the only way to dictate,
# and the speech model often drops the separator ("输入今天的天气很好。", "Type hello world."): there the word
# at the start is enough, unless what follows makes it a word about code ("输入框", "type hints", "typescript").
_TYPE_LOOSE = re.compile(
    r"^\s*(?:请|請|帮我|幫我)?\s*(?:(?:输入|輸入|打字|键入|鍵入|入力して|タイプして)\s*|(?:type|dictate)\b[\s:：，,、.]*)"
    r"(?P<rest>.+)$",
    re.IGNORECASE | re.DOTALL)
_NOT_TYPING = re.compile(
    r"^(?:框|法|栏|区|源|流|值|项|口|端|的|了|后|时|完|和|与|或|参数|输出|验证|校验|事件|控件|组件|类型|格式|数据|字段|长度"
    r"|模式|设备|提示|速度|机|错误|检查|内容|文字|文本"
    r"|欄|區|項|後|時|與|參數|輸出|驗證|校驗|組件|類型|數據|資料|長度|設備|機|錯誤|檢查|內容)"  # the same, traditional
    r"|^(?:hints?|check(?:s|ing|er)?|errors?|annotations?|alias(?:es)?|of|systems?|safety|inference|definitions?"
    r"|signatures?|stubs?|info|guards?|params?|parameters?|vars?|variables?|names?|fields?|class(?:es)?|is|in|for"
    r"|from|as|and|or|to|with|here)\b",
    re.IGNORECASE)


def log_dictation(data_dir, heard: str, typed: str, polished: bool, ctx=None, **extra) -> None:
    """One line per dictation in ``<data_dir>/dictation_log.jsonl``: what was heard and what was typed, with the
    app and window (not the text around the cursor), to measure the polish and learn the user's words later."""
    import json
    import time
    from pathlib import Path

    rec = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "heard": heard, "typed": typed, "polished": polished,
           "app": getattr(ctx, "app", ""), "window": getattr(ctx, "window", ""), **extra}
    try:
        with open(Path(data_dir) / "dictation_log.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        log.warning("could not write the dictation log", exc_info=True)


def parse_type_command(text: str, loose: bool = False) -> str | None:
    """The text to type when a command asks for typing ("输入：hello world"); None otherwise. ``loose`` (no
    dictation key): "输入今天的天气很好" and "type hello world" count too, without the separator."""
    m = _TYPE.match(text or "")
    if not m and loose:
        m = _TYPE_LOOSE.match(text or "")
        if m and _NOT_TYPING.match(m.group("rest").strip()):
            return None
    if not m:
        return None
    rest = m.group("rest").strip()
    return rest or None


# Primary language ids (the low 10 bits of the keyboard layout) of the input methods that take ASCII key
# events as input: Chinese, Japanese, Korean.
_IME_LANGS = {0x04, 0x11, 0x12}
# between characters on the slow path: Microsoft Pinyin garbled Notepad at 2 ms, not at 10 or 30 ms; WeType (WeChat's
# input method) in 中 mode still garbled it at 10 ms ("update the install section" typed as "update hhe ccccc…"),
# not at 20, 30 or 60 ms (2026-12-11)
SLOW_GAP_S = 0.030


def _foreground_layout_lang() -> int | None:
    """Primary language id of the keyboard layout of the window that has the focus; None when unknown."""
    import ctypes

    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    tid = user32.GetWindowThreadProcessId(hwnd, None)
    hkl = user32.GetKeyboardLayout(tid) & 0xFFFF
    return (hkl & 0x3FF) or None


def needs_slow_typing(text: str, layout_lang: int | None) -> bool:
    """Type one character at a time? Only when a Chinese, Japanese or Korean input method may be active (or the
    layout cannot be read) and the text has an ASCII character. Notepad with Microsoft Pinyin in 中 mode garbled
    "Please add a unit test" into "Please ssst ......" when every key event came in one burst; pure Chinese or
    Japanese text, and every layout without an input method, are fine in one burst and stay fast."""
    if layout_lang is not None and layout_lang not in _IME_LANGS:
        return False
    return any(0x20 <= ord(ch) < 0x7F for ch in text)


def _key_events(ch: str) -> list[tuple[int, int, int]]:
    """(virtual key, scan code, flags) of one character: Unicode key events, a newline is a real Enter key."""
    keyup, unicode_flag, vk_return, sc_return = 0x0002, 0x0004, 0x0D, 0x1C
    if ch == "\n":
        # with its scan code: Chromium apps (T3 Code's prompt) read event.code from it, and an Enter without one
        # was a new line in the prompt instead of sending it (WeType on)
        return [(vk_return, sc_return, 0), (vk_return, sc_return, keyup)]
    out = []
    data = ch.encode("utf-16-le")
    for i in range(0, len(data), 2):  # a character outside the BMP is two code units
        unit = int.from_bytes(data[i:i + 2], "little")
        out += [(0, unit, unicode_flag), (0, unit, unicode_flag | keyup)]
    return out


def _send_input(events: list[tuple[int, int, int]]) -> int:
    """Windows: the key events in ONE SendInput call, so nothing can come between them; how many went in."""
    import ctypes
    from ctypes import wintypes

    ulong_ptr = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ulong_ptr)]

    class MOUSEINPUT(ctypes.Structure):  # only to give the union its real size
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ulong_ptr)]

    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    arr = (INPUT * len(events))()
    for ev, (vk, scan, flags) in zip(arr, events):
        ev.type = 1
        ev.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    return ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))


def _send_input_unicode(text: str, send=_send_input, layout_lang=_foreground_layout_lang, sleep=time.sleep) -> bool:
    """Windows: every character as a Unicode key event. (pynput types ASCII as virtual keys and the rest as
    Unicode; mixing the two reordered "test & 100%" into "&test 100%".) Usually all in one SendInput call; with
    a Chinese, Japanese or Korean input method and ASCII in the text, one call per character
    ``SLOW_GAP_S`` apart (:func:`needs_slow_typing`), about 6 s more for 200 characters."""
    chars = list(text.replace("\r\n", "\n"))
    batches = [_key_events(ch) for ch in chars]
    if not needs_slow_typing(text, layout_lang()):
        batches = [[ev for b in batches for ev in b]]
    want = sum(len(b) for b in batches)
    sent = 0
    for i, batch in enumerate(batches):
        if i:
            sleep(SLOW_GAP_S)
        n = send(batch)
        sent += n
        if n != len(batch):
            break
    if sent != want:
        log.warning("SendInput typed %s of %s key events (the window may refuse synthetic input)", sent, want)
    return sent == want


def type_text(text: str, controller=None) -> bool:
    """Type ``text`` into the focused window; False when no keyboard backend is available."""
    if not text:
        return False
    if controller is None and sys.platform == "win32":
        return _send_input_unicode(text)
    if controller is None:
        try:
            from pynput.keyboard import Controller
        except ImportError:
            log.warning("pynput missing: cannot type dictation")
            return False
        controller = Controller()
    try:
        controller.type(text)
    except Exception:  # the target window may refuse synthetic input (elevated apps): say so, keep running
        log.warning("typing dictation failed", exc_info=True)
        return False
    return True
