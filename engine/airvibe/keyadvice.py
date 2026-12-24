"""Which key to hold while talking: a few recommended choices, and what a key would clash with on this PC.

AirVibe watches single keys with a keyboard hook and does not swallow them, so the key also does whatever
Windows, the input method or the app in front does with it. That decides what is a good key:

* ``f13`` .. ``f24``: no keyboard has them, so nothing reacts. The target for a mouse side button, a foot pedal
  or a macro key (set the button to send F14 in the mouse's own software). The best choice when there is one.
* ``ctrl_r``: on almost every keyboard, and nothing uses Right Ctrl alone. The best key of a plain keyboard.
* ``pause``: full-size keyboards; no app uses it.
* ``shift_r``: works, but a Chinese input method switches 中/英 on Shift alone, and Windows offers Filter Keys
  when right Shift is held for 8 seconds (a long command).
* not offered: Alt alone (focuses the menu bar of the app in front; AltGr on European layouts), Caps Lock
  (toggles capitals; 英数 on Japanese keyboards), F1-F12 (apps react: F5 reloads, F12 opens DevTools), the
  Windows key (opens Start).

What other tools use (checked 2026-12): Wispr Flow holds Ctrl+Win (Fn on a Mac) and recommends a mouse side
button sending F13; Typeless toggles on Right Alt (Fn on a Mac); Superwhisper toggles on Option+Space; Windows
voice typing is Win+H; Claude Code's /voice holds Space inside its own prompt. docs/en/keys.md has the table.

On a Mac the app holds the keys (Accessibility permission) and the choices change: every Mac keyboard has
Right Option and Right Command and nothing reacts to them alone; Right Control and Pause are missing on most; F1-F12
are brightness, volume and media keys unless Fn is held; Caps Lock, Fn / Globe and Control+Space switch the input
source; macOS Dictation can be set to start on Command or Control pressed twice.

``airvibe setup --keys <choice>`` writes a choice; ``airvibe doctor`` reports the clashes of the keys in use.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass, field

# choice -> (talk key, dictation key, one line for the person choosing). "" = no key for that.
CHOICES: dict[str, tuple[str, str, str]] = {
    "keyboard": ("shift_r", "ctrl_r", "Right Shift talks to the agent, Right Ctrl dictates: any keyboard"),
    "mouse": ("f14", "ctrl_r", ("F14 talks (a mouse side button, pedal or macro key set to send F14), Right Ctrl "
                               "dictates: nothing else reacts to F14")),
    "pause": ("pause", "ctrl_r", "Pause talks, Right Ctrl dictates: full-size keyboards"),
    "one": ("ctrl_r", "", ("Right Ctrl talks; say \"type: ...\" / \"输入：...\" to dictate: one key, for laptops "
                          "with a Chinese input method")),
}
# macOS: Right Option talks (nothing uses it alone), Right Command dictates; no Pause and no Right Control on most
MAC_CHOICES: dict[str, tuple[str, str, str]] = {
    "keyboard": ("alt_r", "cmd_r", "Right Option talks to the agent, Right Command dictates: every Mac keyboard"),
    "mouse": ("f14", "cmd_r", ("F14 talks (a mouse side button or macro key set to send F14), Right Command "
                               "dictates: nothing else reacts to F14")),
    "one": ("alt_r", "", "Right Option talks; say \"type: ...\" / \"输入：...\" to dictate: one key"),
}
MAC_NAMES = {"alt_r": "Right Option", "alt": "Option", "alt_l": "Left Option", "cmd_r": "Right Command",
             "cmd": "Command", "ctrl": "Control", "ctrl_r": "Right Control", "ctrl_l": "Left Control", "fn": "Fn / Globe"}
NAMES = {"shift_r": "Right Shift", "ctrl_r": "Right Ctrl", "alt_r": "Right Alt", "alt_gr": "AltGr", "f14": "F14",
         "f13": "F13", "pause": "Pause", "caps_lock": "Caps Lock", "shift": "Shift", "ctrl": "Ctrl", "alt": "Alt",
         "cmd": "the Windows key", "cmd_r": "the right Windows key", "shift_l": "Left Shift", "ctrl_l": "Left Ctrl",
         "alt_l": "Left Alt", "space": "Space"}
CHINESE_LAYOUTS, JAPANESE_LAYOUTS = ("0804", "0404", "0c04", "1004", "1404"), ("0411",)
FKF_HOTKEYACTIVE = 0x4  # HKCU\Control Panel\Accessibility\Keyboard Response\Flags
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
ERROR_HOTKEY_ALREADY_REGISTERED = 1409
# the app's own global shortcuts (app/src/main.js), plus [hotkeys] from the settings
APP_SHORTCUTS = ("Ctrl+Alt+Space", "Ctrl+Alt+Shift+Space", "Ctrl+Alt+O", "Ctrl+Alt+S", "Ctrl+Alt+H", "Ctrl+Alt+M")
# other programs that hold keys with a hook of their own: process name (lower case, no .exe) -> (name, its keys)
OTHER_TOOLS = {
    "wispr flow": ("Wispr Flow", "Ctrl+Win (hold) and Ctrl+Win+Space by default"),
    "typeless": ("Typeless", "Right Alt by default"),
    "superwhisper": ("Superwhisper", "Alt+Space by default"),
    "autohotkey": ("AutoHotkey", "whatever its scripts remap"), "autohotkey64": ("AutoHotkey", "whatever its scripts remap"),
    "autohotkeyux": ("AutoHotkey", "whatever its scripts remap"),
    "powertoys.keyboardmanagerengine": ("PowerToys Keyboard Manager", "the keys it remaps"),
}


def name(key: str, mac: bool | None = None) -> str:
    mac = sys.platform == "darwin" if mac is None else mac
    if mac and key in MAC_NAMES:
        return MAC_NAMES[key]
    return NAMES.get(key, key.upper() if key.startswith("f") and key[1:].isdigit() else key)


@dataclass
class KeyEnv:
    """What was found on this PC (all empty off Windows)."""

    layouts: list[str] = field(default_factory=list)  # installed keyboard layouts, e.g. "00000804"
    filter_keys_hotkey: bool = False  # holding right Shift for 8 s offers Filter Keys
    tools: list[str] = field(default_factory=list)  # running programs from OTHER_TOOLS (their keys)
    taken: list[str] = field(default_factory=list)  # app shortcuts another program has registered
    mac: bool = False  # a Mac: its keys and its clashes (the app holds the keys there)

    @property
    def chinese(self) -> bool:
        return any(x.lower().endswith(CHINESE_LAYOUTS) for x in self.layouts)

    @property
    def japanese(self) -> bool:
        return any(x.lower().endswith(JAPANESE_LAYOUTS) for x in self.layouts)


def mac_input_sources(run=subprocess.run) -> list[str]:
    """The Mac's input sources as the Windows layout ids the checks know: Chinese "0804", Japanese "0411"."""
    try:
        out = run(["defaults", "read", "com.apple.HIToolbox", "AppleEnabledInputSources"], capture_output=True,
                  text=True, timeout=10, check=False).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return []
    ids = []
    if any(w in out for w in ("SCIM", "TCIM", "Chinese", "Pinyin", "Zhuyin")):
        ids.append("00000804")
    if any(w in out for w in ("Kotoeri", "Japanese")):
        ids.append("00000411")
    return ids


def layouts() -> list[str]:
    if sys.platform == "darwin":
        return mac_input_sources()
    if sys.platform != "win32":
        return []
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Keyboard Layout\Preload") as k:
            out, i = [], 0
            while True:
                try:
                    out.append(str(winreg.EnumValue(k, i)[1]))
                except OSError:
                    return out
                i += 1
    except OSError:
        return []


def filter_keys_hotkey() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Accessibility\Keyboard Response") as k:
            return bool(int(winreg.QueryValueEx(k, "Flags")[0]) & FKF_HOTKEYACTIVE)
    except (OSError, ValueError):
        return False


def running_tools(run=subprocess.run) -> list[str]:
    """Programs that hold keys of their own and are running now, as "Name (its keys)"."""
    if sys.platform != "win32":
        return []
    try:
        # program names come in the system's code page: under UTF-8 mode (the first-launch set-up) a Chinese one is no UTF-8
        out = run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace", timeout=15,
                  check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return []
    seen: dict[str, str] = {}
    for line in out.splitlines():
        exe = line.split('","')[0].strip('"').lower().removesuffix(".exe")
        if exe in OTHER_TOOLS:
            seen.setdefault(OTHER_TOOLS[exe][0], OTHER_TOOLS[exe][1])
    return [f"{tool} ({keys})" for tool, keys in seen.items()]


def parse_accelerator(accel: str) -> tuple[int, int] | None:
    """"Ctrl+Alt+O" / "Ctrl+F12" -> (modifiers, virtual key) for RegisterHotKey; None when it is not one."""
    mods, vk = 0, 0
    for part in (p.strip().lower() for p in accel.split("+")):
        if part in ("ctrl", "control", "commandorcontrol", "cmdorctrl"):
            mods |= MOD_CONTROL
        elif part == "alt":
            mods |= MOD_ALT
        elif part == "shift":
            mods |= MOD_SHIFT
        elif part in ("super", "win", "meta"):
            mods |= MOD_WIN
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            vk = 0x70 + int(part[1:]) - 1
        elif part in ("space", "enter", "return", "pause"):
            vk = {"space": 0x20, "enter": 0x0D, "return": 0x0D, "pause": 0x13}[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        else:
            return None
    return (mods, vk) if vk else None


def taken_shortcuts(accels, register=None) -> list[str]:
    """The shortcuts another program has registered (RegisterHotKey refuses a second owner). Each is
    registered for an instant and released; nothing is pressed. A running AirVibe holds its own: ask before it
    starts, or expect its own shortcuts in the answer."""
    if register is None:
        if sys.platform != "win32":
            return []
        import ctypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)

        def register(mods: int, vk: int) -> bool:
            if user32.RegisterHotKey(None, 0xB00F, mods | MOD_NOREPEAT, vk):
                user32.UnregisterHotKey(None, 0xB00F)
                return True
            return ctypes.get_last_error() != ERROR_HOTKEY_ALREADY_REGISTERED

    out = []
    for accel in accels:
        parsed = parse_accelerator(accel)
        if parsed and not register(*parsed):
            out.append(accel)
    return out


def detect(accels=APP_SHORTCUTS, probe_shortcuts: bool = True) -> KeyEnv:
    return KeyEnv(layouts(), filter_keys_hotkey(), running_tools(),
                  taken_shortcuts(accels) if probe_shortcuts else [], mac=sys.platform == "darwin")


def choices(env: KeyEnv) -> dict[str, tuple[str, str, str]]:
    return MAC_CHOICES if env.mac else CHOICES


def recommend(env: KeyEnv) -> str:
    """The choice `airvibe setup` takes when nobody chooses: Shift is out with a Chinese input method; a Mac has
    Right Option and Right Command."""
    if env.mac:
        return "keyboard"
    return "one" if env.chinese else "keyboard"


def mac_clashes(key: str, env: KeyEnv, role: str) -> list[tuple[str, str]]:
    other = "airvibe setup --keys keyboard (Right Option talks, Right Command dictates) or --keys mouse (F14)"
    base = key.split("_")[0]
    if base == "shift" and (env.chinese or env.japanese):
        return [(("an input method of yours may switch languages on Shift alone (an option of the Pinyin and "
                 "Japanese inputs), which would flip on every hold"), other)]
    if key == "caps_lock":
        return [(("Caps Lock switches between ABC and your other input source on a Mac (Keyboard settings), and "
                 "toggles capitals"), other)]
    if key == "fn":
        return [(("the Fn / Globe key switches the input source, opens the emoji picker or Dictation; macOS does "
                 "not let an app hold it"), other)]
    if base == "cmd":
        return [(("macOS Dictation can be set to start on a Command key pressed twice (System Settings > Keyboard "
                 f"> Dictation > Shortcut): holding it once for a {role} is fine, a quick double tap starts that"), "")]
    if base == "ctrl":
        return [(("Control+Space switches the input source and many Mac keyboards have no Right Control; holding "
                 "Control alone is fine"), "")]
    if key.startswith("f") and key[1:].isdigit() and int(key[1:]) <= 12:
        return [((f"{key.upper()} is a brightness, volume or media key on a Mac unless Fn is held (or System "
                 "Settings > Keyboard > 'Use F1, F2, etc. keys as standard function keys' is on)"),
                 "use F13-F19 (a mouse button or macro key can send them) or Right Option")]
    if key == "space" or (len(key) == 1 and key.isalnum()):
        return [(f"{name(key, True)} is typed into the app in front while you hold it", other)]
    return []


def clashes(key: str, env: KeyEnv, role: str = "talk") -> list[tuple[str, str]]:
    """(what happens, what to do about it) for holding ``key`` alone on this PC; no fix = only worth knowing."""
    out: list[tuple[str, str]] = []
    role = {"talk": "command"}.get(role, role)
    if env.mac:
        return mac_clashes(key, env, role)
    base = key.split("_")[0]
    other = "airvibe setup --keys mouse (F14 on a mouse side button) or --keys one (Right Ctrl)"
    if base == "shift":
        if env.chinese:
            out.append(("a Chinese input method is installed: Shift alone switches 中/英, so every hold flips it",
                        f"{other}; or set the input method's 中/英 switch to Ctrl or none"))
        elif env.japanese:
            out.append((("a Japanese input method is installed: fine with Microsoft IME (Shift alone does nothing); "
                        "ATOK and Google Japanese Input can be set to switch on Shift"), ""))
        if key != "shift_l" and env.filter_keys_hotkey:
            out.append((f"Windows offers Filter Keys when right Shift is held for 8 seconds (a long {role})",
                        "Settings > Accessibility > Keyboard > Filter keys: turn off its keyboard shortcut; or " + other))
    elif base == "alt":
        out.append((("Alt alone focuses the menu bar of the app in front when it is let go (and is AltGr on "
                    "European layouts)"), other))
    elif key == "caps_lock":
        out.append(("Caps Lock also toggles capitals (and is 英数 on a Japanese keyboard)", other))
    elif base == "cmd":
        out.append(("the Windows key alone opens the Start menu", other))
    elif key == "space" or (len(key) == 1 and key.isalnum()):
        out.append((f"{name(key)} is typed into the window in front while you hold it", other))
    elif key.startswith("f") and key[1:].isdigit() and int(key[1:]) <= 12:
        what = "opens DevTools in Chrome, Edge and Electron apps" if key == "f12" else "is a shortcut in many apps"
        out.append((f"{key.upper()} still reaches the app in front, where it {what}",
                    "use F13-F24 (a mouse button or macro key can send them) or a combination such as Ctrl+F12"))
    return out


def choice_lines(env: KeyEnv) -> list[str]:
    """The choices as `airvibe setup --keys list` prints them, the recommended one marked, with their clashes."""
    best = recommend(env)
    out = []
    for i, (key, (talk, dictate, text)) in enumerate(choices(env).items(), 1):
        out.append(f"  {i}  {key:<9} {text}{'   <- recommended here' if key == best else ''}")
        for what, _ in [*clashes(talk, env), *(clashes(dictate, env, "dictation") if dictate else [])]:
            out.append(f"               ! {what}")
    return out
