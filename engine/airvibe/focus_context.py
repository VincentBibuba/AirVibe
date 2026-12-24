"""What the user is typing into: the app, the window title and the text around the cursor.

Dictation uses it so the words it types fit where they go (the name in the line above, the language of the
document, a command in a terminal), the way Typeless sends its context with each dictation. Read through
Windows UI Automation (the accessibility tree): nothing is clicked, copied or focused, and password fields
are never read. Each read runs in its own thread with a deadline, so an app with a slow accessibility tree
only costs the context, never the dictation. Elsewhere than Windows it returns only what it can (nothing).
"""

from __future__ import annotations

import logging
import sys
import threading
from dataclasses import asdict, dataclass

log = logging.getLogger(__name__)

UIA_TEXT_PATTERN = 10014
UIA_VALUE_PATTERN = 10002
START, END = 0, 1  # TextPatternRangeEndpoint
CHARACTER = 0  # TextUnit
EM_GETSEL, WM_GETTEXT, SMTO_ABORTIFHUNG = 0xB0, 0x000D, 0x0002
SELECTED_MAX = 8000  # a longer selection is not read whole, so it is never rewritten (airvibe.rewrite)
EDIT_MAX = 1_000_000  # a classic field gives its text from the start only: a selection beyond this is not read


@dataclass
class FocusContext:
    app: str = ""  # executable name without .exe, e.g. "Code", "WindowsTerminal", "chrome"
    window: str = ""  # window title
    control: str = ""  # localized control type of the focused element ("edit", "document", ...)
    before: str = ""  # text just before the cursor
    after: str = ""  # text just after it
    selected: str = ""  # selected text, if any
    selected_cut: bool = False  # ``selected`` is not the whole selection: longer than SELECTED_MAX, or not to be read
    read_only: bool | None = None  # the field says it is read-only (None: it does not say)

    def as_dict(self) -> dict:
        return asdict(self)

    def empty(self) -> bool:
        return not (self.app or self.window or self.before or self.after or self.selected)


def _window_and_app() -> tuple[str, str]:
    import ctypes
    from ctypes import wintypes as w

    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    hwnd = u.GetForegroundWindow()
    if not hwnd:
        return "", ""
    buf = ctypes.create_unicode_buffer(512)
    u.GetWindowTextW(hwnd, buf, 512)
    title = buf.value
    pid = w.DWORD()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    app = ""
    h = k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        try:
            size = w.DWORD(1024)
            path = ctypes.create_unicode_buffer(1024)
            if k.QueryFullProcessImageNameW(h, 0, path, ctypes.byref(size)):
                app = path.value.replace("/", "\\").rsplit("\\", 1)[-1]
                app = app[:-4] if app.lower().endswith(".exe") else app
        finally:
            k.CloseHandle(h)
    return app, title


def _focused():
    """(UIA type library, the focused element or None)."""
    import comtypes
    import comtypes.client as cc

    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    except OSError:
        pass  # already initialised in this thread
    uia = cc.GetModule("UIAutomationCore.dll")
    auto = cc.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}", interface=uia.IUIAutomation)
    return uia, auto.GetFocusedElement()


def _edit_selection(hwnd: int | None, cls: str) -> tuple[int, int] | None:
    """(start, end) of the selection in a classic Windows edit field, which has no TextPattern (the old Notepad,
    many dialogs); None for any other field, or when it does not answer."""
    import ctypes
    from ctypes import wintypes as w

    if not hwnd or not (cls.lower() == "edit" or ".edit." in cls.lower()):  # ".EDIT.": Windows Forms
        return None
    u = ctypes.windll.user32
    if not u.IsWindowUnicode(w.HWND(hwnd)):
        return None  # an ANSI field counts bytes, not characters
    start, end, done = w.DWORD(), w.DWORD(), ctypes.c_size_t()
    ok = u.SendMessageTimeoutW(w.HWND(hwnd), EM_GETSEL, ctypes.byref(start), ctypes.byref(end), SMTO_ABORTIFHUNG, 300,
                               ctypes.byref(done))
    return (start.value, end.value) if ok else None


def _edit_text(hwnd: int, units: int) -> bytes:
    """The first ``units`` UTF-16 units of a classic edit field, as UTF-16: what EM_GETSEL counts in. UI Automation's
    value will not do, it stops after 4096 characters. Empty when the field does not answer."""
    import ctypes
    from ctypes import wintypes as w

    buf = ctypes.create_string_buffer(2 * (units + 1))
    got = ctypes.c_size_t()
    ok = ctypes.windll.user32.SendMessageTimeoutW(w.HWND(hwnd), WM_GETTEXT, w.WPARAM(units + 1), buf, SMTO_ABORTIFHUNG, 300,
                                                  ctypes.byref(got))
    return buf.raw[:2 * got.value] if ok else b""


def _uia_text(ctx: FocusContext, max_before: int, max_after: int) -> None:
    uia, el = _focused()
    if not el:
        return
    ctx.control = el.CurrentLocalizedControlType or ""
    if el.CurrentIsPassword:
        return  # never read a password field
    vpat = el.GetCurrentPattern(UIA_VALUE_PATTERN)
    if vpat:
        try:
            ctx.read_only = bool(vpat.QueryInterface(uia.IUIAutomationValuePattern).CurrentIsReadOnly)
        except Exception:  # noqa: BLE001 - some providers refuse the property
            ctx.read_only = None
    pat = el.GetCurrentPattern(UIA_TEXT_PATTERN)
    if pat:
        tp = pat.QueryInterface(uia.IUIAutomationTextPattern)
        sel = tp.GetSelection()
        if sel and sel.Length > 0:
            caret = sel.GetElement(0)
            raw = caret.GetText(SELECTED_MAX + 1) or ""
            ctx.selected_cut = len(raw) > SELECTED_MAX
            ctx.selected = raw[:SELECTED_MAX].strip("\r\n")
            before = caret.Clone()
            before.MoveEndpointByUnit(START, CHARACTER, -max_before)
            before.MoveEndpointByRange(END, caret, START)
            ctx.before = before.GetText(max_before) or ""
            after = caret.Clone()
            after.MoveEndpointByRange(START, caret, END)
            after.MoveEndpointByUnit(END, CHARACTER, max_after)
            ctx.after = after.GetText(max_after) or ""
            return
    if vpat:
        value = vpat.QueryInterface(uia.IUIAutomationValuePattern).CurrentValue or ""
        sel = _edit_selection(el.CurrentNativeWindowHandle, el.CurrentClassName or "")
        if sel is None:  # no caret position: the end of the field's value stands in for the text before the cursor
            ctx.before = value[-max_before:]
            return
        start, end = sel
        raw = _edit_text(el.CurrentNativeWindowHandle, end + max_after) if end <= EDIT_MAX else b""

        def part(a: int, b: int) -> str:
            return raw[2 * a:2 * b].decode("utf-16-le", "ignore")  # half an emoji at an edge is left out

        ctx.selected_cut = end - start > SELECTED_MAX or len(raw) < 2 * end
        ctx.selected = part(start, min(end, start + SELECTED_MAX)).strip("\r\n")
        ctx.before = part(max(0, start - max_before), start)
        ctx.after = part(end, end + max_after)


def capture(max_before: int = 600, max_after: int = 200, timeout_s: float = 0.8) -> FocusContext:
    """The focused app and the text around its cursor; whatever could be read within ``timeout_s``."""
    ctx = FocusContext()
    if sys.platform != "win32":
        return ctx
    try:
        ctx.app, ctx.window = _window_and_app()
    except Exception:
        log.debug("window info unavailable", exc_info=True)

    def run() -> None:
        try:
            _uia_text(ctx, max_before, max_after)
        except Exception:
            log.debug("no UI Automation text for %s", ctx.app, exc_info=True)

    t = threading.Thread(target=run, name="focus-context", daemon=True)
    t.start()
    t.join(timeout_s)
    if t.is_alive():
        log.info("UI Automation slow in %s; dictating without the text around the cursor", ctx.app)
        return FocusContext(app=ctx.app, window=ctx.window, control=ctx.control)
    return ctx


@dataclass
class FieldText:
    app: str = ""
    window: str = ""
    text: str = ""  # the focused field's whole text (up to ``max_chars``); "" for a password field


def _uia_field(out: FieldText, max_chars: int) -> None:
    uia, el = _focused()
    if not el or el.CurrentIsPassword:
        return  # never read a password field
    pat = el.GetCurrentPattern(UIA_TEXT_PATTERN)
    if pat:
        out.text = pat.QueryInterface(uia.IUIAutomationTextPattern).DocumentRange.GetText(max_chars) or ""
        return
    pat = el.GetCurrentPattern(UIA_VALUE_PATTERN)
    if pat:
        out.text = (pat.QueryInterface(uia.IUIAutomationValuePattern).CurrentValue or "")[:max_chars]


def read_field(max_chars: int = 20000, timeout_s: float = 1.0) -> FieldText:
    """The focused field's text, read again after a dictation to see what the user corrected
    (airvibe.vocab). Same rules as :func:`capture`: UI Automation only, never a password field."""
    out = FieldText()
    if sys.platform != "win32":
        return out
    try:
        out.app, out.window = _window_and_app()
    except Exception:
        log.debug("window info unavailable", exc_info=True)

    def run() -> None:
        try:
            _uia_field(out, max_chars)
        except Exception:
            log.debug("no UI Automation text for %s", out.app, exc_info=True)

    t = threading.Thread(target=run, name="focus-field", daemon=True)
    t.start()
    t.join(timeout_s)
    if t.is_alive():
        return FieldText(app=out.app, window=out.window)
    return out
