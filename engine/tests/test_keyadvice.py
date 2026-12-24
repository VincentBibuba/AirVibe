"""Keys to hold: the recommended choice per PC, what a key clashes with, and what setup and doctor say."""

# allow-real-input: AutoHotkey is only named, as a running program doctor warns about; nothing is pressed

import subprocess
import sys
import tomllib

from airvibe import doctor, keyadvice
from airvibe.agent_setup import setup_keys
from airvibe.config import Config
from airvibe.keyadvice import KeyEnv, clashes, recommend

PLAIN = KeyEnv(["00000409"])
CHINESE = KeyEnv(["00000409", "00000804"], filter_keys_hotkey=True)
JAPANESE = KeyEnv(["00000411"])


def test_shift_is_not_recommended_with_a_chinese_input_method():
    assert recommend(PLAIN) == "keyboard" and recommend(JAPANESE) == "keyboard"
    assert recommend(CHINESE) == "one" and keyadvice.CHOICES["one"][:2] == ("ctrl_r", "")


def test_clashes_of_single_keys():
    assert clashes("f14", CHINESE) == [] and clashes("ctrl_r", CHINESE) == [] and clashes("pause", CHINESE) == []
    shift = clashes("shift_r", CHINESE)
    assert "中/英" in shift[0][0] and "Filter Keys" in shift[1][0] and "8 seconds" in shift[1][0]
    assert all(fix for _, fix in shift)
    assert clashes("shift_r", PLAIN) == []
    note = clashes("shift_r", JAPANESE)  # fine with Microsoft IME: a note, nothing to fix
    assert len(note) == 1 and note[0][1] == ""
    assert "DevTools" in clashes("f12", PLAIN)[0][0] and clashes("f13", PLAIN) == []
    assert "menu bar" in clashes("alt_r", PLAIN)[0][0]
    assert "capitals" in clashes("caps_lock", PLAIN)[0][0]


def test_shortcuts_held_by_another_program_are_found_without_pressing_anything():
    asked = []

    def register(mods, vk):
        asked.append((mods, vk))
        return vk != ord("O")  # another program has Ctrl+Alt+O

    assert keyadvice.taken_shortcuts(["Ctrl+Alt+O", "Ctrl+F12", "CommandOrControl+Alt+Shift+Space", "nonsense+"], register) == ["Ctrl+Alt+O"]
    ctrl_alt = keyadvice.MOD_CONTROL | keyadvice.MOD_ALT
    assert asked == [(ctrl_alt, ord("O")), (keyadvice.MOD_CONTROL, 0x7B), (ctrl_alt | keyadvice.MOD_SHIFT, 0x20)]


def test_running_dictation_tools_are_named_with_their_keys():
    class Out:
        stdout = '"Wispr Flow.exe","1234","Console","1","90,000 K"\n"notepad.exe","5","Console","1","1 K"\n"AutoHotkey64.exe","7","Console","1","1 K"\n'

    tools = keyadvice.running_tools(lambda *a, **k: Out())
    if sys.platform == "win32":
        assert tools == ["Wispr Flow (Ctrl+Win (hold) and Ctrl+Win+Space by default)", "AutoHotkey (whatever its scripts remap)"]
    else:
        assert tools == []


def test_a_program_name_that_is_no_utf8_does_not_hide_the_others(monkeypatch):
    """The first-launch set-up runs Python in UTF-8 mode; tasklist writes the system's code page (936 in China)."""
    monkeypatch.setattr(keyadvice.sys, "platform", "win32")
    csv = '"微信.exe","1","Console","1","1 K"\n"AutoHotkey64.exe","7","Console","1","1 K"\n'.encode("gbk")

    def run(argv, **kw):  # the real decoding, of what another program writes
        del kw["creationflags"], kw["check"]
        return subprocess.run([sys.executable, "-c", f"import sys; sys.stdout.buffer.write({csv!r})"], check=False,
                              encoding="utf-8", **kw)

    assert keyadvice.running_tools(run) == ["AutoHotkey (whatever its scripts remap)"]


def test_setup_writes_the_choice_and_says_what_clashes(tmp_path):
    res = setup_keys(tmp_path, "auto", CHINESE)
    vibe = tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))["vibe"]
    assert (vibe["ptt_key"], vibe["dictate_key"]) == ("ctrl_r", "") and "Keys (one)" in res.lines[0]
    res = setup_keys(tmp_path, "keyboard", CHINESE)
    vibe = tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))["vibe"]
    assert (vibe["ptt_key"], vibe["dictate_key"]) == ("shift_r", "ctrl_r")
    assert any("中/英" in line for line in res.lines) and any("--keys mouse" in line for line in res.lines)


def test_doctor_reports_key_clashes_tools_and_taken_shortcuts(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor, "_has", lambda package: True)  # the key hook's package is not on every test machine
    monkeypatch.setattr(doctor.sys, "platform", "win32")  # these are Windows' clashes; a Mac's are in test_mac_keys.py
    env = KeyEnv(["00000804"], True, ["Typeless (Right Alt by default)"], ["Ctrl+Alt+O"])
    checks = doctor.check_hotkeys(Config(data_dir=tmp_path, vibe={"ptt_key": "shift_r", "dictate_key": "ctrl_r", "shot_key": "f12"}), env)
    text = "\n".join(f"{c.status} {c.name}: {c.detail} | {c.fix}" for c in checks)
    assert checks[0].status == doctor.OK and "ptt_key = shift_r" in checks[0].detail
    assert "中/英" in text and "Filter Keys" in text and "DevTools" in text
    assert "Typeless" in text and "Ctrl+Alt+O" in text
    assert all(c.status == doctor.WARN and c.fix for c in checks[1:])
    clean = doctor.check_hotkeys(Config(data_dir=tmp_path, vibe={"ptt_key": "f14", "dictate_key": "ctrl_r"}), KeyEnv(["00000804"]))
    assert [c.status for c in clean] == [doctor.OK]
    same = doctor.check_hotkeys(Config(data_dir=tmp_path, vibe={"ptt_key": "ctrl_r", "dictate_key": "ctrl_r"}), PLAIN)
    assert same[1].status == doctor.FAIL and "two things" in same[1].detail
    none = doctor.check_hotkeys(Config(data_dir=tmp_path, vibe={"ptt_key": "", "dictate_key": ""}), PLAIN)
    assert none[0].status == doctor.WARN and "--keys" in none[0].fix


def test_one_key_setup_suggests_a_dictation_key(tmp_path):
    res = setup_keys(tmp_path, "one", CHINESE)
    tip = [line for line in res.lines if "Dictating often" in line]
    assert tip and "vibe.dictate_key f14" in tip[0] and "Hotkeys" in tip[0]
    assert not any("Dictating often" in line for line in setup_keys(tmp_path, "keyboard", CHINESE).lines)
