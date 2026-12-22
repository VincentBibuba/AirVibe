"""Programs AirVibe starts never inherit the Claude Code / Orca session that started AirVibe (airvibe.childenv)."""

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from airvibe.childenv import child_env, how_to_set, inherited

SESSION = {  # what a shell inside a Claude Code chat in Orca carries
    "ORCA_AGENT_SESSION_ID": "465e91bd", "ORCA_TERMINAL_HANDLE": "term_1", "ORCA_CLI_COMMAND": "orca.exe",
    "CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "orca", "CLAUDE_CODE_SESSION_ID": "abc", "CLAUDE_PID": "4242",
    "CLAUDE_EFFORT": "high", "CLAUDE_AGENT_SDK_VERSION": "0.2.0",
}
SETTINGS = {"PATH": "/bin", "ANTHROPIC_API_KEY": "k", "CLAUDE_CODE_GIT_BASH_PATH": "C:/Git/bin/bash.exe",
            "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CONFIG_DIR": "C:/cfg", "AIRVIBE_DATA": "D:/airvibe"}


@pytest.fixture
def launched_from_a_session(monkeypatch):
    for k, v in SESSION.items():
        monkeypatch.setenv(k, v)


def test_session_variables_are_dropped_and_settings_kept():
    env = child_env({**SESSION, **SETTINGS, "orca_pairing_code": "x"}, NO_BROWSER="true")
    assert env == {**SETTINGS, "NO_BROWSER": "true"}
    assert inherited("Claude_Code_Session_Id") and not inherited("CLAUDE_CODE_GIT_BASH_PATH")


def test_default_is_this_process(launched_from_a_session):
    env = child_env()
    assert not set(SESSION) & set(env)
    assert {k.upper() for k in env} >= {"PATH"}


def test_the_orca_cli_runs_without_them(launched_from_a_session):
    """A real process: the variables it sees (OrcaCli passes the cleaned environment)."""
    from airvibe.orca_driver import OrcaCli

    script = ("import json, os; print(json.dumps({'ok': True, 'result': {'env': "
              "[k for k in os.environ if k.upper().startswith(('ORCA_', 'CLAUDE'))]}}))")
    cli = OrcaCli("orca", runner=lambda cmd, **kw: subprocess.run([sys.executable, "-c", script], check=False, **kw))
    assert cli.call("bot", "list")["env"] == []


async def test_the_claude_code_provider_runs_without_them(launched_from_a_session, tmp_path, monkeypatch):
    from airvibe.llm.providers import ClaudeCodeProvider
    from airvibe.llm.types import ChatRequest, StreamResult

    seen = tmp_path / "env.jsonl"
    monkeypatch.setenv("AIRVIBE_FAKE_LOG", str(tmp_path / "fake.log"))
    monkeypatch.setenv("AIRVIBE_FAKE_ENV", str(seen))
    p = ClaudeCodeProvider(exe=[sys.executable, str(Path(__file__).with_name("fake_claude_provider.py"))])
    try:
        async for _ in p.stream("haiku", ChatRequest(stable=["sys"], messages=[{"role": "user", "content": "q"}]),
                                StreamResult()):
            pass
    finally:
        await p.close()
    names = json.loads(seen.read_text(encoding="utf-8").splitlines()[0])
    assert not set(SESSION) & set(names)
    assert "AIRVIBE_FAKE_LOG" in names  # the rest of the environment is passed on


class Spawned(Exception):
    pass


@pytest.fixture
def capture(monkeypatch, launched_from_a_session):
    """Every asyncio / subprocess start records its env and stops there."""
    got: list[dict] = []

    async def fake_exec(*args, **kw):
        got.append(kw.get("env"))
        raise Spawned

    def fake_sync(*args, **kw):
        got.append(kw.get("env"))
        raise Spawned

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(subprocess, "run", fake_sync)
    monkeypatch.setattr(subprocess, "Popen", fake_sync)
    return got


async def _start(what: str, tmp_path: Path) -> None:
    from airvibe.vibe import VibeSettings

    if what == "vibe":
        from airvibe.vibe import VibeAgent

        await VibeAgent(VibeSettings(workdir=str(tmp_path)), lambda ev: None, exe="claude")._ensure()
    elif what == "acp":
        from airvibe.acp_agent import AcpAgent

        await AcpAgent(VibeSettings(workdir=str(tmp_path)), lambda ev: None, "fake",
                       [sys.executable, "-c", "pass"])._ensure()
    elif what == "resume":
        from airvibe.vibe_history import open_resume

        open_resume("sid", str(tmp_path))


KINDS = ["vibe", "acp", "resume"]


@pytest.mark.parametrize("what", KINDS)
async def test_every_claude_or_agent_process_starts_clean(capture, tmp_path, what):
    with pytest.raises(Spawned):
        await _start(what, tmp_path)
    env = capture[0]
    assert env is not None and not set(SESSION) & set(env), what
    if what == "acp":
        assert env["NO_BROWSER"] == "true"


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_app_uses_the_same_rule():
    """app/src/childenv.js strips exactly what airvibe.childenv strips (the engine is spawned with it)."""
    root = Path(__file__).resolve().parents[2]
    p = subprocess.run([shutil.which("node"), str(root / "engine" / "tests" / "js" / "childenv.test.cjs")],
                       check=False, capture_output=True, text=True, encoding="utf-8", timeout=60,
                       input=json.dumps({**SESSION, **SETTINGS}))
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == child_env({**SESSION, **SETTINGS})


@pytest.mark.parametrize(("platform", "line"), [
    ("win32", "setx GEMINI_API_KEY <key>"), ("darwin", "echo 'export GEMINI_API_KEY=<key>' >> ~/.zshrc"),
    ("linux", "echo 'export GEMINI_API_KEY=<key>' >> ~/.profile")])
def test_setting_a_variable_for_good_is_told_as_this_system_does_it(monkeypatch, platform, line):
    monkeypatch.setattr(sys, "platform", platform)
    assert how_to_set("GEMINI_API_KEY") == line
