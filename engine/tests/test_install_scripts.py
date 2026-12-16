"""install.ps1 / install.sh (the installers for AI agents): flags, exit codes and the JSON line,
run as a dry run against a copy of the engine package in a temp folder. Nothing is installed."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from airvibe import install_report

ENGINE = Path(__file__).resolve().parents[1]
REPO = ENGINE.parent
HOME = REPO
pytestmark = pytest.mark.skipif(HOME is None, reason="no install scripts in this tree")


TITLE = DIRNAME = "AirVibe"


def _tree(tmp_path: Path) -> Path:
    """The script next to a copy of the engine package (dry runs read only airvibe.install_report and what it needs)."""
    shutil.copytree(ENGINE / "airvibe", tmp_path / "engine" / "airvibe", ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("install.ps1", "install.sh", "setup.ps1", "uninstall.ps1", "uninstall.sh"):
        shutil.copy(HOME / name, tmp_path / name)
    return tmp_path


def _run(tmp_path: Path, *flags: str, env_more: dict | None = None) -> tuple[int, dict]:
    root = _tree(tmp_path)
    env = {**os.environ, "AIRVIBE_REPORT_PYTHON": sys.executable, "AIRVIBE_DATA": str(tmp_path / "data"), **(env_more or {})}
    if sys.platform == "win32":
        shell = shutil.which("powershell") or shutil.which("pwsh")
        if not shell:
            pytest.skip("no PowerShell")
        argv = [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(root / "install.ps1"), *flags]
    else:
        argv = ["bash", str(root / "install.sh"), *flags]
    r = subprocess.run(argv, check=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=env, timeout=120)
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith(install_report.MARK + " ")]
    assert lines, r.stdout + r.stderr
    return r.returncode, json.loads(lines[-1][len(install_report.MARK) + 1:])


def test_dry_run_describes_the_machine_and_the_plan_and_changes_nothing(tmp_path):
    code, res = _run(tmp_path, "--yes", "--dry-run", "--languages", "en", "--backend", "none")
    assert code == 0 and res["ok"] and res["dry_run"]
    m = res["machine"]
    assert m["os"] in ("windows", "macos", "linux") and m["cpu_threads"] > 0 and "drives" in m and "tools" in m
    assert res["plan"]["engine"] in ("qwen3_asr_gpu", "funasr_nano_gpu", "whisper", "funasr_nano", "sense_voice")
    assert res["plan"]["backend"] == "none" and any(a["agent"] == "copilot" for a in res["plan"]["agents"])
    assert not (tmp_path / "engine" / ".venv").exists() and not (tmp_path / "data").exists()


@pytest.mark.parametrize(("flags", "what"), [(("--colour", "red"), "unknown flag"),
                                             (("--engine", "parakeet"), "--engine must be"),
                                             (("--backend",), "needs a value")])
def test_bad_flags_exit_2_with_a_reason(tmp_path, flags, what):
    code, res = _run(tmp_path, *flags)
    assert code == 2 and not res["ok"] and res["stage"] == "flags" and what in res["error"]


def test_the_plan_names_the_tier_and_the_reason_and_a_small_pc_gets_a_small_model(tmp_path):
    """an 8 GB computer without a GPU downloads only a small CPU model; the JSON line says the tier and why."""
    code, res = _run(tmp_path, "--dry-run", "--languages", "zh,ja,en", env_more={"AIRVIBE_FAKE_RAM_GB": "7.7,3.1",
                                                                                "CUDA_VISIBLE_DEVICES": ""})
    plan = res["plan"]
    assert code == 0 and res["machine"]["ram_gb"] == 7.7 and plan["languages"] == ["zh", "ja", "en"]
    if res["machine"]["gpu"] is None:  # this PC's GPU cannot be hidden from nvidia-smi
        assert plan["tier"] == "cpu-8gb" and plan["engine"] == "sense_voice" and plan["model_gb"] < 0.5
    assert plan["tier"] and "7.7 GB of RAM" in plan["reason"] and plan["engine_ram_gb"] > 0


def test_below_the_minimum_exits_6_and_says_why(tmp_path):
    code, res = _run(tmp_path, "--dry-run", "--languages=en", env_more={"AIRVIBE_FAKE_RAM_GB": "4"})
    assert code == 6 and not res["ok"] and res["stage"] == "machine" and res["plan"]["tier"] == "unsupported"
    assert "not supported" in res["error"] and "GB of RAM" in res["error"]


@pytest.mark.parametrize("bad", ["zh;rm", "mixed,", "ZH"])
def test_languages_must_be_codes(tmp_path, bad):
    code, res = _run(tmp_path, "--dry-run", f"--languages={bad}")
    assert code == 2 and "must be mixed or language codes" in res["error"]


def test_both_spellings_of_a_flag_work(tmp_path):
    code, res = _run(tmp_path, "--dry-run", "--engine=sense_voice", "--languages=zh")
    assert code == 0 and res["plan"]["engine"] == "sense_voice"


def test_report_after_a_failed_step_keeps_its_code_and_skips_the_selftest(tmp_path, monkeypatch, capsys):
    from airvibe import doctor

    monkeypatch.setenv("AIRVIBE_DATA", str(tmp_path))
    # no agent was chosen: the default agent's checks are listed apart, not as problems or next steps
    monkeypatch.setattr(doctor, "check_agent", lambda cfg: [doctor.Check("Claude Code", doctor.FAIL, "claude not found",
                                                                         "Install: npm install -g ...")])
    code = install_report.main(["--code", "4", "--stage", "model", "--backend", "none", "--backend-status", "none",
                                "--app", "skipped (--no-app)", "--no-selftest"])
    res = json.loads(capsys.readouterr().out.strip().splitlines()[-1].split(" ", 1)[1])
    assert code == 4 and not res["ok"] and res["stage"] == "model" and "selftest" not in res
    assert "configured" in res and "doctor" in res and res["next"]
    assert [p["name"] for p in res["doctor"]["agent_not_wired"]] == ["Claude Code"]
    assert all(p["name"] != "Claude Code" for p in res["doctor"]["fail"]) and not any("Claude Code" in n for n in res["next"])


# ---------------------------------------------------------------- the launcher with a non-ASCII data folder (M4)
CJK_DIR = "测试 データ & 100%"  # Chinese, Japanese, a space, & and %: each breaks a naive .cmd


def _check_launcher():
    import importlib.util

    spec = importlib.util.spec_from_file_location("check_launcher", HOME / "tools" / "check_launcher.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.skipif(sys.platform != "win32", reason="AirVibe.cmd is the Windows launcher")
def test_the_windows_launcher_keeps_a_chinese_japanese_data_folder(tmp_path):
    root = _tree(tmp_path / "clone")
    data = tmp_path / CJK_DIR / "data"
    shell = shutil.which("powershell") or shutil.which("pwsh")
    r = subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(root / "setup.ps1"),
                        "-LauncherOnly", "-DataDir", str(data), "-Port", "8779"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120, check=False)
    launcher = root / "AirVibe.cmd"
    assert r.returncode == 0 and launcher.exists(), r.stdout + r.stderr
    assert _check_launcher().problems(launcher, str(data)) == []
    assert 'set "AIRVIBE_PORT=8779"' in launcher.read_text(encoding="utf-8")
    assert "electron.cmd" not in launcher.read_text(encoding="utf-8")  # no console window left open
    assert not (root / "engine" / ".venv").exists()  # -LauncherOnly installs nothing
    # the shortcut to double-click runs electron.exe itself (no console flashes up) with the same settings
    lnk = root / "AirVibe.lnk"
    read = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:KV_LNK); "
            "[Console]::OutputEncoding = [Text.Encoding]::UTF8; $s.TargetPath; $s.Arguments; $s.WorkingDirectory")
    r = subprocess.run([shell, "-NoProfile", "-Command", read], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env={**os.environ, "KV_LNK": str(lnk)}, timeout=60, check=False)
    target, args, cwd = (r.stdout.splitlines() + ["", "", ""])[:3]
    assert lnk.exists() and target.endswith("electron.exe") and cwd == str(root / "app"), r.stdout + r.stderr
    assert f'"--airvibe-data={data}"' in args and "--airvibe-port=8779" in args, args


def test_the_check_finds_an_ascii_launcher(tmp_path):
    """What setup.ps1 wrote before (ASCII, no chcp): the letters became question marks."""
    bad = tmp_path / "AirVibe.cmd"
    bad.write_bytes(b"@echo off\r\nset AIRVIBE_DATA=D:\\?? ???\\data\r\n")
    found = _check_launcher().problems(bad, "D:\\测试 データ\\data")
    assert any("chcp" in p for p in found) and any("lost letters" in p for p in found)


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="install.sh runs on macOS / Linux")
def test_the_mac_launcher_quotes_spaces_and_cjk(tmp_path):
    root = _tree(tmp_path / "clone")
    data = tmp_path / CJK_DIR / "data"
    r = subprocess.run(["bash", str(root / "install.sh"), "--launcher-only", "--data-dir", str(data), "--port", "8779"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False)
    launcher = root / "AirVibe.command"
    assert r.returncode == 0 and launcher.exists(), r.stdout + r.stderr
    # bash itself reads the arguments back: `open` is a function that prints them, one per line
    nl = chr(10)
    probe = "open() { printf '%s" + chr(92) + "n' \"$@\"; }" + nl + launcher.read_text(encoding="utf-8").split(nl, 1)[1]
    out = subprocess.run(["bash", "-c", probe], capture_output=True, text=True, encoding="utf-8", timeout=30,
                         check=False).stdout.splitlines()
    assert f"--airvibe-data={data}" in out and "--airvibe-port=8779" in out


# ---------------------------------------------------------------- dry run with uv but no Python 3.11 to 3.13 (S1)
def test_dry_run_without_a_python_for_the_summary_is_not_ok(tmp_path):
    fake = tmp_path / "fakebin"
    fake.mkdir()
    if sys.platform == "win32":
        (fake / "uv.cmd").write_text("@echo error: No interpreter found 1>&2\r\n@exit /b 2\r\n", encoding="ascii")
    else:
        (fake / "uv").write_text("#!/bin/sh\necho 'error: No interpreter found' >&2\nexit 2\n", encoding="ascii")
        (fake / "uv").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "AIRVIBE_REPORT_PYTHON"}
    env["PATH"] = str(fake) + os.pathsep + env["PATH"]
    root = _tree(tmp_path / "t")
    if sys.platform == "win32":
        argv = [shutil.which("powershell") or "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                str(root / "install.ps1"), "--yes", "--dry-run"]
    else:
        argv = ["bash", str(root / "install.sh"), "--yes", "--dry-run"]
    r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120,
                       check=False)
    line = [ln for ln in r.stdout.splitlines() if ln.startswith(install_report.MARK + " ")][-1]
    res = json.loads(line[len(install_report.MARK) + 1:])
    assert r.returncode == 3 and res["ok"] is False and res["stage"] == "python", r.stdout
    assert "Python 3.11 to 3.13" in res["error"] and "without --dry-run" in res["fix"]


# ---------------------------------------------------------------- uninstall, with a temp home folder (S7)
def _home(tmp_path: Path) -> tuple[dict, Path, Path]:
    home = tmp_path / "home"
    data = tmp_path / "data"
    (data / "models").mkdir(parents=True)
    (data / "settings.json").write_text("{}", encoding="utf-8")
    (data / "airvibe-data.txt").write_text("x", encoding="utf-8")  # made by setup.ps1 / install.sh
    ours = home / ".claude" / "skills" / "airvibe"
    ours.mkdir(parents=True)
    (ours / "SKILL.md").write_text("x", encoding="utf-8")
    (ours / ".installed-by-airvibe").write_text("x", encoding="utf-8")
    theirs = home / ".agents" / "skills" / "airvibe"  # a skill of the same name that AirVibe did not install
    theirs.mkdir(parents=True)
    (theirs / "SKILL.md").write_text("mine", encoding="utf-8")
    hub = home / ".cache" / "huggingface" / "hub"
    for m in ("models--Qwen--Qwen3-ASR-1.7B", "models--someone--other-model"):
        (hub / m).mkdir(parents=True)
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "LOCALAPPDATA": str(home / "Local"),
           "APPDATA": str(home / "Roaming"), "XDG_CONFIG_HOME": str(home / ".config"), "AIRVIBE_DATA": str(data),
           "AIRVIBE_UNINSTALL_NO_REGISTRY": "1"}
    env.pop("HF_HOME", None)
    return env, home, data


def _uninstall(root: Path, env: dict, *flags: str) -> tuple[int, dict]:
    if sys.platform == "win32":
        argv = [shutil.which("powershell") or "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                str(root / "uninstall.ps1"), *flags]
    else:
        argv = ["bash", str(root / "uninstall.sh"), *flags]
    r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120,
                       check=False)
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("AIRVIBE_UNINSTALL_RESULT ")]
    assert line, r.stdout + r.stderr
    return r.returncode, json.loads(line[-1].split(" ", 1)[1])


def test_uninstall_dry_run_lists_and_changes_nothing(tmp_path):
    env, home, data = _home(tmp_path)
    root = _tree(tmp_path / "clone")
    code, res = _uninstall(root, env, "--dry-run")
    assert code == 0 and res["ok"] and res["dry_run"] and not res["removed"]
    assert any(p.endswith("airvibe") and ".claude" in p for p in res["would_remove"])
    assert any(p == str(data) for p in res["would_remove"])
    assert data.exists() and (home / ".claude" / "skills" / "airvibe").exists()
    assert any("Qwen3-ASR" in m for m in res["manual"]) and any("uv" in m for m in res["manual"])


def test_uninstall_removes_what_airvibe_installed_and_keeps_the_rest(tmp_path):
    env, home, data = _home(tmp_path)
    root = _tree(tmp_path / "clone")
    code, res = _uninstall(root, env, "--yes")
    assert code == 0 and res["ok"] and not data.exists()
    assert not (home / ".claude" / "skills" / "airvibe").exists()
    assert (home / ".agents" / "skills" / "airvibe" / "SKILL.md").read_text(encoding="utf-8") == "mine"
    hub = home / ".cache" / "huggingface" / "hub"
    assert (hub / "models--Qwen--Qwen3-ASR-1.7B").exists()  # models only with --models
    code, res = _uninstall(root, env, "--yes", "--models")
    assert code == 0 and not (hub / "models--Qwen--Qwen3-ASR-1.7B").exists()
    assert (hub / "models--someone--other-model").exists()  # never another tool's model


def test_uninstall_keep_data_and_bad_flags(tmp_path):
    env, home, data = _home(tmp_path)
    root = _tree(tmp_path / "clone")
    code, _ = _uninstall(root, env, "--yes", "--keep-data")
    assert code == 0 and (data / "settings.json").exists() and not (home / ".claude" / "skills" / "airvibe").exists()
    assert _uninstall(root, env, "--colour")[0] == 2


def test_uninstall_keeps_the_users_files_in_the_data_folder(tmp_path):
    """a data folder that also held the user's own files was removed whole; now only what AirVibe made goes,
    and the folder stays while anything else is in it."""
    env, _, data = _home(tmp_path)
    (data / "runtime" / "venv").mkdir(parents=True)
    for name in ("config.toml", "dictation_log.jsonl", "vibe_sessions.json", "setup.log", "airvibe-data.txt"):
        (data / name).write_text("x", encoding="utf-8")
    (data / "thesis").mkdir()
    (data / "thesis" / "thesis.docx").write_text("mine", encoding="utf-8")
    (data / "holiday.jpg").write_text("mine", encoding="utf-8")
    root = _tree(tmp_path / "clone")
    code, res = _uninstall(root, env, "--dry-run")
    assert code == 0 and str(data) in res["would_remove"]
    assert any("holiday.jpg" in k and "thesis" in k for k in res["kept"]), res
    code, res = _uninstall(root, env, "--yes")
    assert code == 0 and res["ok"], res
    assert sorted(p.name for p in data.iterdir()) == ["holiday.jpg", "thesis"]
    assert (data / "thesis" / "thesis.docx").read_text(encoding="utf-8") == "mine"
    assert str(data) not in res["removed"] and any(str(data) in r for r in res["removed"])


@pytest.mark.parametrize("bad", ["C:", "C:\\", "C:x"] if sys.platform == "win32" else ["/", "relative/dir"])
def test_uninstall_refuses_a_data_folder_that_is_not_a_full_path(tmp_path, bad):
    env, _, data = _home(tmp_path)
    root = _tree(tmp_path / "clone")
    code, res = _uninstall(root, env, "--dry-run", "--data-dir", bad)
    assert code == 0 and bad not in res["would_remove"], res
    assert any("not a full folder path" in k for k in res["kept"]), res
    assert (data / "settings.json").exists()


def _launcher(root: Path, data: Path, hf: Path) -> None:
    """The launcher setup.ps1 -DataDir / install.sh --data-dir writes next to the scripts."""
    if sys.platform == "win32":
        lines = ["@echo off", "chcp 65001 >nul", f'set "AIRVIBE_DATA={data}"', f'set "HF_HOME={hf}"', 'cd /d "%~dp0app"']
        (root / "AirVibe.cmd").write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
    else:
        def word(s):
            return "'" + str(s).replace("'", "'\"'\"'") + "'"

        (root / "AirVibe.command").write_text(
            "#!/bin/bash\ncd \"$(dirname \"$0\")\"\nopen -n -a \"$PWD/app/node_modules/electron/dist/Electron.app\" "
            f"--args \"$PWD/app\" --airvibe-data={word(data)} --hf-home={word(hf)}\n", encoding="utf-8")


def test_uninstall_reads_a_launcher_written_under_another_product_name(tmp_path):
    """The variable and the flag start with the product's name; a launcher from before a rename still names the folder."""
    env, _, _ = _home(tmp_path)
    env.pop("AIRVIBE_DATA")
    big = tmp_path / "data folder"
    big.mkdir()
    (big / "airvibe-data.txt").write_text("x", encoding="utf-8")
    root = _tree(tmp_path / "clone")
    _launcher(root, big, big / "cache" / "huggingface")
    path = root / ("AirVibe.cmd" if sys.platform == "win32" else "AirVibe.command")
    old = path.read_text(encoding="utf-8").replace("AIRVIBE_DATA", "OTHER_DATA").replace("--airvibe-data", "--other-data")
    path.write_text(old, encoding="utf-8", newline="")
    code, res = _uninstall(root, env, "--dry-run")
    assert code == 0 and str(big) in res["would_remove"], res


@pytest.mark.skipif(sys.platform != "win32", reason="start with Windows")
def test_setup_gives_this_copys_start_with_windows_entry_the_new_arguments(tmp_path):
    """An entry an older version wrote (its flags had the product's old name) starts this install with its folder and
    port; another copy's entry is left alone. In a registry key of the test's own, not the real Run key."""
    import winreg

    root = _tree(tmp_path / "clone")
    data = tmp_path / "data"
    exe = root / "app" / "node_modules" / "electron" / "dist" / "electron.exe"
    sub = f"Software{chr(92)}AirVibeTests-{os.getpid()}"
    other = rf"{tmp_path}\clone2\app\node_modules\electron\dist\electron.exe x --other-port=1"
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, sub) as k:
            winreg.SetValueEx(k, "AirVibe", 0, winreg.REG_SZ, rf"{exe} {root}\app --other-data=D:\old --other-port=1")
            winreg.SetValueEx(k, "Another", 0, winreg.REG_SZ, other)
        r = subprocess.run([shutil.which("powershell") or "pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(root / "setup.ps1"), "-LauncherOnly", "-DataDir", str(data), "-Port", "8779"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, check=False,
                           env={**os.environ, "AIRVIBE_RUN_KEY": "HKCU:\\" + sub})
        assert r.returncode == 0, r.stdout + r.stderr
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub) as k:
            assert winreg.QueryValueEx(k, "AirVibe")[0] == f'"{exe}" "{root}\\app" "--airvibe-data={data}" --airvibe-port=8779'
            assert winreg.QueryValueEx(k, "Another")[0] == other
    finally:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)


def test_uninstall_finds_the_data_folder_the_launcher_names(tmp_path):
    """installed with -DataDir, the data folder (9.6 GB in the audit: models, uv's cache and Python)
    was neither removed nor mentioned, because only AIRVIBE_DATA and the default were looked at."""
    env, _, _ = _home(tmp_path)
    env.pop("AIRVIBE_DATA")
    big = tmp_path / ("数据 It's here" if sys.platform != "win32" else "数据 データ")  # spaces, CJK, a quote
    hf = big / "cache" / "huggingface"
    (hf / "hub" / "models--Qwen--Qwen3-ASR-1.7B").mkdir(parents=True)
    (big / "python").mkdir()
    (big / "airvibe-data.txt").write_text("x", encoding="utf-8")
    root = _tree(tmp_path / "clone")
    _launcher(root, big, hf)
    code, res = _uninstall(root, env, "--dry-run")
    assert code == 0 and str(big) in res["would_remove"], res
    assert not any("Qwen3-ASR" in m for m in res["manual"])  # its model cache goes with the data folder
    code, res = _uninstall(root, env, "--yes", "--keep-data")
    assert big.exists() and any(str(big) in m and "AirVibe" in m for m in res["manual"]), res
    _launcher(root, big, hf)  # install.sh's launcher was removed with the rest
    code, res = _uninstall(root, env, "--yes")
    assert code == 0 and str(big) in res["removed"] and not big.exists()


def test_uninstall_says_what_of_uv_stays(tmp_path):
    """cn-laptop test: with -DataDir, uv's Python and cache were in the data folder and went with it, but the uninstall
    said "uv, its Python and its cache stay". Now it names what really stays: the uv program (where it is), and its
    Python and cache only when they are not in the data folder."""
    env, _, data = _home(tmp_path)
    fake = tmp_path / "bin"
    fake.mkdir()
    uv = fake / ("uv.cmd" if sys.platform == "win32" else "uv")
    uv.write_text("@exit /b 0\r\n" if sys.platform == "win32" else "#!/bin/sh\nexit 0\n", encoding="ascii")
    uv.chmod(0o755)
    env["PATH"] = str(fake) + os.pathsep + env["PATH"]
    root = _tree(tmp_path / "clone")
    code, res = _uninstall(root, env, "--dry-run")
    line = [m for m in res["manual"] if m.startswith("uv")]
    assert code == 0 and len(line) == 1 and "uv python uninstall" in line[0] and str(uv) in line[0], res
    (data / "python").mkdir()
    (data / "cache" / "uv").mkdir(parents=True)
    code, res = _uninstall(root, env, "--dry-run")
    line = [m for m in res["manual"] if m.startswith("uv")]
    assert code == 0 and len(line) == 1 and line[0].startswith("uv itself stays: " + str(uv)), res
    assert "go with it" in line[0] and "uv python uninstall" not in line[0]


def _files(folder: Path) -> list[str]:
    return sorted(str(p.relative_to(folder)).replace("\\", "/") for p in folder.rglob("*") if p.is_file())


def test_uninstall_of_a_folder_that_is_not_airvibes_keeps_its_generic_names(tmp_path):
    """an older source install wrote straight into the user's folder (no marker). Only names AirVibe alone
    uses go; the user's models, cache, python, settings.json, *.jsonl and *.log stay, and are listed."""
    env, _, data = _home(tmp_path)
    (data / "airvibe-data.txt").unlink()
    (data / "settings.json").unlink()
    mine = ["models/llm/weights.gguf", "cache/pip/x.whl", "python/train.py", "dataset.jsonl", "train.log",
            "settings.json", "config.toml", "notes/a.md"]
    ours = ["api-token", "engine-path", "dictation_log.jsonl", "vibe_state.json", "setup.log", "install-result.json",
            "engine.log"]
    for name in mine + ours:
        (data / name).parent.mkdir(parents=True, exist_ok=True)
        (data / name).write_text("x", encoding="utf-8")
    root = _tree(tmp_path / "clone")
    code, res = _uninstall(root, env, "--yes")
    assert code == 0 and res["ok"], res
    assert _files(data) == sorted(mine), res
    assert any("models" in k and "dataset.jsonl" in k and "not" in k for k in res["kept"]), res


def test_uninstall_of_airvibes_own_folder_keeps_a_users_jsonl(tmp_path):
    """in AirVibe's own (marked) folder the generic names go, but *.jsonl only by name: a my-data.jsonl
    the user put there stays."""
    env, _, data = _home(tmp_path)
    for name in ("cache/huggingface/x", "dictation_log.jsonl", "my-data.jsonl", "setup.log"):
        (data / name).parent.mkdir(parents=True, exist_ok=True)
        (data / name).write_text("x", encoding="utf-8")
    root = _tree(tmp_path / "clone")
    code, res = _uninstall(root, env, "--yes")
    assert code == 0 and res["ok"], res
    assert _files(data) == ["my-data.jsonl"]


@pytest.mark.parametrize("extra, gone", [("", True), ("thesis.docx", False)])
def test_uninstall_of_an_older_install_by_its_config_header(tmp_path, extra, gone):
    """An older install's folder without the marker is AirVibe's when config.toml starts with its header and nothing
    but AirVibe's names sit next to it; one file of the user's there makes it not AirVibe's."""
    env, _, data = _home(tmp_path)
    (data / "airvibe-data.txt").unlink()
    (data / "config.toml").write_text(f"# {TITLE} settings. The settings window writes settings.json\n", encoding="utf-8")
    (data / "models" / "m.onnx").write_text("x", encoding="utf-8")
    if extra:
        (data / extra).write_text("mine", encoding="utf-8")
    root = _tree(tmp_path / "clone")
    code, res = _uninstall(root, env, "--yes")
    assert code == 0 and res["ok"], res
    if gone:
        assert not data.exists(), _files(data)
    else:
        assert (data / extra).exists() and (data / "models" / "m.onnx").exists() and (data / "config.toml").exists()


def _setup_launcher(root: Path, data: Path) -> subprocess.CompletedProcess:
    shell = shutil.which("powershell") or shutil.which("pwsh")
    return subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(root / "setup.ps1"),
                           "-LauncherOnly", "-DataDir", str(data)], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=120, check=False)


def _launcher_data(root: Path) -> str:
    text = (root / "AirVibe.cmd").read_text(encoding="utf-8")
    return next(line for line in text.splitlines() if line.startswith('set "AIRVIBE_DATA='))[len('set "AIRVIBE_DATA='):-1]


@pytest.mark.skipif(sys.platform != "win32", reason="setup.ps1 is the Windows setup")
def test_setup_datadir_of_the_users_folder_then_uninstall_keeps_every_file(tmp_path):
    """setup.ps1 -DataDir pointing at a folder with the user's models/x and a.jsonl puts AirVibe's data in
    an AirVibe folder inside it, marked at once; uninstalling with the data leaves both files."""
    env, _, _ = _home(tmp_path)
    env.pop("AIRVIBE_DATA")
    mine = tmp_path / "AI"
    for name in ("models/x", "a.jsonl"):
        (mine / name).parent.mkdir(parents=True, exist_ok=True)
        (mine / name).write_text("mine", encoding="utf-8")
    root = _tree(tmp_path / "clone")
    r = _setup_launcher(root, mine)
    used = mine / DIRNAME
    assert r.returncode == 0 and _launcher_data(root) == str(used), r.stdout + r.stderr
    assert (used / "airvibe-data.txt").exists() and not (mine / "airvibe-data.txt").exists()
    for name in ("api-token", "dictation_log.jsonl", "settings.json"):  # what the engine then writes
        (used / name).write_text("x", encoding="utf-8")
    (used / "models").mkdir()
    code, res = _uninstall(root, env, "--yes")
    assert code == 0 and res["ok"], res
    assert _files(mine) == ["a.jsonl", "models/x"] and not used.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="setup.ps1 is the Windows setup")
def test_setup_datadir_when_the_airvibe_folder_inside_is_the_users_too(tmp_path):
    """an AirVibe folder inside that already holds the user's files is not taken over: AirVibe-data is
    used; with that taken too the setup stops with exit code 2 and writes nothing."""
    mine = tmp_path / "stuff"
    (mine / DIRNAME / "models").mkdir(parents=True)
    (mine / DIRNAME / "models" / "mine.bin").write_text("mine", encoding="utf-8")
    (mine / "a.txt").write_text("mine", encoding="utf-8")
    root = _tree(tmp_path / "clone")
    r = _setup_launcher(root, mine)
    assert r.returncode == 0 and _launcher_data(root) == str(mine / f"{DIRNAME}-data"), r.stdout + r.stderr
    (mine / f"{DIRNAME}-data" / "airvibe-data.txt").unlink()
    (mine / f"{DIRNAME}-data" / "b.txt").write_text("mine", encoding="utf-8")
    (root / "AirVibe.cmd").unlink()
    r = _setup_launcher(root, mine)
    assert r.returncode == 2 and not (root / "AirVibe.cmd").exists(), r.stdout
    assert not any(p.name == "airvibe-data.txt" for p in mine.rglob("*"))


def test_uninstall_stops_this_copys_running_program_first(tmp_path):
    """with the engine running from the clone, its files could not be removed (exit 1). A program started from
    the clone is listed by --dry-run and stopped by --yes before the removal."""
    env, _, _ = _home(tmp_path)
    root = _tree(tmp_path / "clone")
    (root / "app").mkdir()
    if sys.platform == "win32":
        exe = root / "app" / "ping.exe"
        shutil.copy(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "PING.EXE", exe)
        argv = [str(exe), "-n", "120", "127.0.0.1"]
    else:
        script = root / "app" / "run.sh"
        script.write_text("sleep 120\n", encoding="utf-8")
        argv = ["bash", str(script)]
    p = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        code, res = _uninstall(root, env, "--dry-run")
        assert code == 0 and any(str(p.pid) in w for w in res["would_stop"]), res
        assert p.poll() is None
        code, res = _uninstall(root, env, "--yes")
        assert code == 0 and res["ok"] and any(str(p.pid) in s for s in res["stopped"]), res
        assert p.wait(timeout=20) is not None
    finally:
        if p.poll() is None:
            p.kill()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows permissions")
def test_setup_limits_the_data_folder_to_this_user_and_system(tmp_path):
    """a data folder outside the user profile inherited "Authenticated Users: modify" from the drive, so other
    accounts could read the API token and the dictation log. setup.ps1 turns inheritance off and grants only the user
    and SYSTEM."""
    data = tmp_path / "D-drive" / "AirVibe"
    root = _tree(tmp_path / "clone")
    r = _setup_launcher(root, data)
    assert r.returncode == 0, r.stdout + r.stderr
    shell = shutil.which("powershell") or shutil.which("pwsh")
    read = ("$a = Get-Acl -LiteralPath $env:KV_DIR; $a.AreAccessRulesProtected; "
            "$a.Access | ForEach-Object { $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value }")
    out = subprocess.run([shell, "-NoProfile", "-Command", read], capture_output=True, text=True,
                         env={**os.environ, "KV_DIR": str(data)}, timeout=60, check=False).stdout.split()
    me = subprocess.run([shell, "-NoProfile", "-Command", "[Security.Principal.WindowsIdentity]::GetCurrent().User.Value"],
                        capture_output=True, text=True, timeout=60, check=False).stdout.strip()
    assert out[0] == "True" and set(out[1:]) == {me, "S-1-5-18"}, out


def test_every_agent_airvibe_setup_wires_is_a_choice_of_every_install_script():
    """`airvibe setup --agent` and the scripts' -Agent / --backend lists name the same agents (dsh too)."""
    import re

    from airvibe.agent_setup import AGENTS

    ps1 = re.search(r"ValidateSet\(([^)]*)\)\]\s*\[string\]\$Agent", (HOME / "setup.ps1").read_text(encoding="utf-8"))
    inst = re.search(r"backend = ('auto', [^;]*);", (HOME / "install.ps1").read_text(encoding="utf-8"))
    sh = re.search(r'--backend\) one_of "\$value" ([a-z0-9 ]*)', (HOME / "install.sh").read_text(encoding="utf-8"))
    for found in (ps1, inst, sh):
        assert found, "the agent list moved"
        names = set(re.findall(r"[a-z0-9]+", found.group(1))) - {"auto", "none", "value"}
        assert names == set(AGENTS), found.group(0)


def test_dsh_is_a_backend_of_the_dry_run(tmp_path):
    code, res = _run(tmp_path, "--yes", "--dry-run", "--languages", "en", "--backend", "dsh")
    assert code == 0 and res["plan"]["backend"] == "dsh"
