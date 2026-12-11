"""Is the window in front a game? The app asks (``GET /foreground``) to let clicks pass through the overlay
while one is, so a click that lands on the overlay never takes the player out of the game.

"A game" is a guess from outside: the foreground window covers its whole monitor (exclusive or borderless
full screen; a maximized window with a title bar does not count) and its program is not one that is used full
screen for other things: a browser, an editor, a terminal, an agent app, office, a video chat or a remote desktop
(:data:`NOT_GAMES`, plus ``[overlay] not_games``). Only the window's rectangle, style, class and program name are
read; never its title or content, and nothing is sent to it. Elsewhere than Windows nothing is known.

The user's own list (``[overlay] click_through_apps``) turns click-through on whenever one of its programs is in
front, full screen or not (``listed``). To fill that list the settings window asks for the programs that have a
visible window now (:func:`windows`, ``GET /foreground/windows``): there, and only there, the window titles are read,
to tell the programs apart; nothing is kept and nothing is sent to them.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

# Programs that are not games even when they fill the screen: lower case, without ".exe".
NOT_GAMES = frozenset({
    # browsers
    "chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc", "iexplore", "chromium", "zen", "librewolf",
    "waterfox", "floorp", "thorium", "msedgewebview2",
    # editors and IDEs
    "code", "cursor", "windsurf", "devenv", "notepad", "notepad++", "sublime_text", "idea64", "pycharm64",
    "webstorm64", "clion64", "goland64", "rider64", "phpstorm64", "rubymine64", "datagrip64", "rustrover64",
    "studio64", "fleet", "zed", "gvim", "nvim-qt", "neovide", "emacs", "obsidian", "typora",
    # terminals
    "windowsterminal", "wt", "cmd", "powershell", "pwsh", "conhost", "openconsole", "alacritty", "wezterm-gui",
    "kitty", "mintty", "hyper", "tabby", "warp", "putty", "mobaxterm",
    # agent apps, and AirVibe itself (its screen-area layer)
    "orca", "claude", "chatgpt", "codex", "electron", "airvibe",
    # office and PDF
    "winword", "excel", "powerpnt", "onenote", "outlook", "wps", "wpp", "et", "acrobat", "acrord32", "sumatrapdf",
    "foxitpdfreader",
    # video chat and messaging
    "zoom", "teams", "ms-teams", "msteams", "webex", "webexmta", "ciscocollabhost", "atmgr", "slack", "skype",
    "lark", "feishu", "wechat", "weixin", "dingtalk", "wemeetapp", "line", "telegram", "whatsapp",
    # remote desktops and virtual machines
    "mstsc", "rustdesk", "anydesk", "teamviewer", "vmconnect", "vmware", "vmplayer", "virtualboxvm",
    # the Windows shell
    "explorer", "searchhost", "startmenuexperiencehost", "shellexperiencehost", "lockapp", "logonui", "dwm",
    "textinputhost", "snippingtool", "screenclippinghost",
})
# The desktop and the task switcher cover the monitor too.
SHELL_CLASSES = frozenset({"Progman", "WorkerW", "Shell_TrayWnd", "XamlExplorerHostIslandWindow", "MultitaskingViewFrame"})


@dataclass
class Window:
    """What is read from the foreground window."""

    exe: str = ""  # "mygame.exe"; "" when the process may not be asked (still a full-screen window)
    cls: str = ""  # window class
    rect: tuple = (0, 0, 0, 0)  # left, top, right, bottom
    monitor: tuple = (0, 0, 0, 0)  # the whole monitor it is on, taskbar included
    caption: bool = False  # it has a title bar
    zoomed: bool = False  # it is maximized


def name(exe: str) -> str:
    exe = str(exe or "").strip().lower().replace("\\", "/").rsplit("/", 1)[-1]
    return exe.removesuffix(".exe")


def fullscreen(w: Window) -> bool:
    """The window covers its whole monitor and is not just maximized (with the taskbar hidden a maximized
    window covers the monitor too, but it keeps its title bar)."""
    left, top, right, bottom = w.rect
    m_left, m_top, m_right, m_bottom = w.monitor
    if m_right <= m_left or m_bottom <= m_top or w.cls in SHELL_CLASSES:
        return False
    covers = left <= m_left and top <= m_top and right >= m_right and bottom >= m_bottom
    return covers and not (w.zoomed and w.caption)


def look(w: Window | None, not_games=()) -> dict:
    """``known`` is False when there is no foreground window to read right now (between two windows, a locked
    screen, not Windows): whoever asks keeps what it knew."""
    if w is None:
        return {"known": False, "game": False, "fullscreen": False, "exe": ""}
    full = fullscreen(w)
    game = False  # this build has no such guess: only the user's programs switch click-through on
    return {"known": True, "game": game, "fullscreen": full, "exe": w.exe}


def apps(cfg) -> list[str]:
    """``[overlay] click_through_apps``: programs that switch click-through on while they are in front."""
    return [name(n) for n in (getattr(cfg, "overlay", None) or {}).get("click_through_apps") or [] if name(n)]


def manual_on(cfg) -> bool:
    """``[overlay] click_through``: click-through switched on by hand, kept across restarts; the app writes it."""
    return bool((getattr(cfg, "overlay", None) or {}).get("click_through", False))


def auto_on(cfg) -> bool:
    """``[overlay] game_click_through``: the rule's switch, on unless it was switched off."""
    return False  # this build: only the user's programs (click_through_apps)


def not_games(cfg) -> list[str]:
    """``[overlay] not_games``: the user's own additions to :data:`NOT_GAMES`."""
    return [str(n) for n in (getattr(cfg, "overlay", None) or {}).get("not_games") or [] if str(n).strip()]


def state(cfg, probe_fn=None) -> dict:
    """What ``GET /foreground`` answers: :func:`look` plus ``auto``, the rule's switch, and ``listed``: the program in
    front is on the user's list."""
    seen = look((probe_fn or probe)(), not_games(cfg))
    listed = bool(seen["known"] and seen["exe"] and name(seen["exe"]) in apps(cfg))
    return {**seen, "auto": auto_on(cfg), "listed": listed}


def windows(list_fn=None) -> list[dict]:
    """The programs with a visible window now, for the settings window's picker: ``{"exe": "mygame", "title": ...}``,
    one per program (its first window's title), by name; AirVibe and the Windows shell left out. Nothing elsewhere."""
    out: dict[str, str] = {}
    for exe, title in (list_fn or _visible)():
        n = name(exe)
        if n and n not in out and n not in {"airvibe", "electron", "explorer", "applicationframehost", "textinputhost",
                                              "searchhost", "startmenuexperiencehost", "shellexperiencehost", "lockapp"}:
            out[n] = str(title or "").strip()
    return [{"exe": n, "title": out[n]} for n in sorted(out)]


def _exe_of(hwnd) -> str:
    import ctypes
    from ctypes import wintypes as w

    u, k = _libs()
    pid = w.DWORD()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = w.DWORD(1024)
        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.replace("\\", "/").rsplit("/", 1)[-1]
        return ""
    finally:
        k.CloseHandle(h)


def _visible() -> list[tuple[str, str]]:
    """(program, title) of every top-level window a user would call a window: visible, not cloaked (another virtual
    desktop, a suspended store app), not owned, not a tool window, with a title. Read only; nothing is sent to them."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes as w

    u, _ = _libs()
    dwm = ctypes.WinDLL("dwmapi")
    found: list[tuple[str, str]] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd, _lparam):
        if not u.IsWindowVisible(hwnd) or u.GetWindow(hwnd, 4):  # GW_OWNER
            return True
        if u.GetWindowLongW(hwnd, -20) & 0x80:  # GWL_EXSTYLE, WS_EX_TOOLWINDOW
            return True
        cloaked = w.DWORD()
        if not dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) and cloaked.value:
            return True  # DWMWA_CLOAKED
        n = u.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        found.append((_exe_of(hwnd), buf.value))
        return True

    u.EnumWindows(each, 0)
    return found


def probe() -> Window | None:
    """The foreground window, or None when there is none (or not on Windows)."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes as w

    u, _ = _libs()
    hwnd = u.GetForegroundWindow()
    if not hwnd or u.IsIconic(hwnd):
        return None
    rect = w.RECT()
    if not u.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]

    info = MonitorInfo()
    info.cbSize = ctypes.sizeof(MonitorInfo)
    monitor = u.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    if not monitor or not u.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return None
    cls = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(hwnd, cls, 256)
    style = u.GetWindowLongW(hwnd, -16) & 0xFFFFFFFF  # GWL_STYLE
    exe = _exe_of(hwnd)
    m = info.rcMonitor
    return Window(exe=exe, cls=cls.value, rect=(rect.left, rect.top, rect.right, rect.bottom),
                  monitor=(m.left, m.top, m.right, m.bottom),
                  caption=style & 0x00C00000 == 0x00C00000, zoomed=bool(u.IsZoomed(hwnd)))  # WS_CAPTION


_LIBS = None


def _libs():
    """user32 and kernel32 as this module's own instances: the argument types set here are not seen by the other
    modules that call the same functions through ``ctypes.windll``."""
    global _LIBS
    if _LIBS:
        return _LIBS
    import ctypes
    from ctypes import wintypes as w

    u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    u.GetForegroundWindow.restype = w.HWND
    for fn in (u.IsIconic, u.IsZoomed, u.IsWindowVisible, u.GetWindowTextLengthW):
        fn.argtypes = [w.HWND]
    u.GetWindow.restype = w.HWND
    u.GetWindow.argtypes = [w.HWND, w.UINT]
    u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    u.GetWindowRect.argtypes = [w.HWND, ctypes.c_void_p]
    u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    u.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]
    u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.c_void_p]
    u.MonitorFromWindow.restype = w.HANDLE
    u.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
    u.GetMonitorInfoW.argtypes = [w.HANDLE, ctypes.c_void_p]
    k.OpenProcess.restype = w.HANDLE
    k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
    k.CloseHandle.argtypes = [w.HANDLE]
    _LIBS = (u, k)
    return _LIBS
