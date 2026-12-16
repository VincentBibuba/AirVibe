# allow-real-input: the samples below are what the check must catch; nothing here presses a key
"""tools/check_real_input.py: tests, bench scripts and tools never press real keys or move the real mouse."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import check_real_input as cri

BAD = {  # a line per API family, in the kind of file that would carry it
    "engine/tests/test_a.py": "import ctypes\nctypes.windll.user32.keybd_event(0x0D, 0, 0, 0)\n",
    "engine/tests/test_b.py": "ctypes.windll.user32.SendInput(1, arr, size)\n",
    "bench/click.py": "import win32api\nwin32api.mouse_event(2, 0, 0)\n",
    "bench/gui.py": "import pyautogui\n",
    "bench/typing_e2e.py": "from pynput.keyboard import Controller, Key\n",
    "bench/typing2_e2e.py": "from pynput import keyboard\nkb = keyboard.Controller()\n",
    "tools/press.py": "import keyboard\nkeyboard.press_and_release('ctrl+alt+k')\n",
    "tools/write.py": "keyboard.write('hello')\nkeyboard.send('enter')\n",
    "tools/win.py": "win32api.keybd_event(0x11, 0, 0, 0)\n",
    "tools/keys.ps1": "[System.Windows.Forms.SendKeys]::SendWait('{ENTER}')\n",
    "tools/wsh.ps1": "(New-Object -ComObject WScript.Shell).SendKeys('^%k')\n",
    "tools/run.cmd": '"C:\\Program Files\\AutoHotkey\\AutoHotkey.exe" press.ahk\n',
    "bench/press.ahk": "Send ^!k\n",
    "bench/pointer.py": "ctypes.windll.user32.SetCursorPos(10, 10)\n",
    "scripts/ui.sh": "xdotool key ctrl+alt+k\n",
    "app/test/paste.test.cjs": "const { uIOhook } = require('uiohook-napi');\nuIOhook.keyTap(47, [3675]);\n",
    ".github/workflows/x.yml": "      - run: powershell -c \"[System.Windows.Forms.SendKeys]::SendWait('a')\"\n",
    "app/tests/overlay.test.cjs": "const robot = require('robotjs');\n",
    "engine/airvibe/fake_keys.py": "import pyautogui\n",  # a helper by its name, wherever it lives
    "setup.ps1": "$wsh.SendKeys('y')\n",  # top of the repository
    "bench/dictate_e2e.py": "from airvibe.dictate import type_text\ntype_text('typed into the focused window')\n",
    "engine/tests/test_typing.py": "assert _send_input_unicode('abc', layout_lang=lambda: 4)\n",
}
GOOD = {
    "engine/airvibe/dictate.py": "sent = ctypes.windll.user32.SendInput(len(events), arr, size)\n",  # the product
    "app/src/main.js": "robot.keyboard.press('a'); // not a test, not a tool\n",
    "engine/tests/test_fake.py": "kb = FakeKeyboard()\nassert type_text('你好 world', kb)\npage.keyboard.press('Enter')\n",
    "engine/tests/test_slow.py": "assert _send_input_unicode('abc', send=fake, layout_lang=lambda: 4)\n",
    "engine/tests/test_listen.py": "from pynput import keyboard\nkeyboard.Listener(on_press=f)\n",
    "bench/README.md": "never use pyautogui here\n",
    "bench/node_modules/x/tests/t.py": "import pyautogui\n",
}


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def test_this_repository_is_clean():
    problems, allowed, count = cri.scan(ROOT)
    assert problems == [] and count > 20
    assert "tools/check_real_input.py" in allowed and all(allowed.values())


@pytest.mark.parametrize("rel", sorted(BAD))
def test_each_real_input_api_is_caught(tmp_path, rel):
    write(tmp_path, {rel: BAD[rel]})
    problems, allowed, _ = cri.scan(tmp_path)
    assert problems and all(p.startswith(f"{rel}:") for p in problems) and not allowed, problems


def test_product_code_fakes_listeners_and_docs_pass(tmp_path):
    write(tmp_path, GOOD)
    assert cri.scan(tmp_path)[0] == []


def test_a_marker_with_a_reason_allows_the_file_and_is_reported(tmp_path):
    write(tmp_path, {"bench/a.py": "# allow-real-input: types into the window this script opened\nimport pyautogui\n",
                     "bench/b.ps1": "<# allow-real-input: answers the installer's own prompt #>\n$w.SendKeys('y')\n",
                     "bench/c.py": "import pyautogui\n"})
    problems, allowed, _ = cri.scan(tmp_path)
    assert allowed == {"bench/a.py": "types into the window this script opened",
                       "bench/b.ps1": "answers the installer's own prompt"}
    assert len(problems) == 1 and problems[0].startswith("bench/c.py:1: pyautogui")


def test_a_marker_without_a_reason_fails(tmp_path):
    write(tmp_path, {"bench/a.py": "# allow-real-input:\nimport pyautogui\n"})
    problems, allowed, _ = cri.scan(tmp_path)
    assert problems == ["bench/a.py: allow-real-input needs a reason after the colon"] and not allowed


def test_the_command_fails_with_a_violating_file_and_passes_without_it(tmp_path):
    cmd = [sys.executable, str(ROOT / "tools" / "check_real_input.py"), str(tmp_path)]
    write(tmp_path, {"bench/ok.py": "print('fine')\n", "bench/bad.py": "import pyautogui\npyautogui.press('enter')\n"})
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
    assert r.returncode == 1 and "bench/bad.py:1: pyautogui" in r.stdout and "allow-real-input" in r.stderr
    (tmp_path / "bench" / "bad.py").unlink()
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
    assert r.returncode == 0 and "passed: 1 files" in r.stdout
