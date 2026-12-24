"""ACP agents as vibe sessions (airvibe.acp_agent), against a fake ACP agent: nothing here needs a real agent,
a login, the network, Orca or the user."""

import asyncio
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from airvibe import worktrees
from airvibe.acp_agent import AcpAgent, agent_commands, is_yes, match_agent, resolve, spoken_names
from airvibe.vibe import VibeAgent, VibeSettings
from airvibe.vibe_hub import VibeHub

FAKE_ACP = [sys.executable, str(Path(__file__).with_name("fake_acp.py"))]
FAKE_CLAUDE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]


async def until(cond, events, timeout=10.0):
    for _ in range(int(timeout / 0.02)):
        if cond(events):
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"timed out; events: {[e['type'] for e in events]}")


def done(events, agent=None):
    return [e for e in events if e["type"] == "vibe_done" and (agent is None or e.get("agent") == agent)]


@pytest.mark.parametrize("text,want", [
    ("Gemini，跑一下测试", ("gemini", "跑一下测试")),
    ("gemini, run the tests", ("gemini", "run the tests")),
    ("让 Codex 来，修一下 README", ("codex", "修一下 README")),
    ("用ジェミニ、テストを書いて", ("gemini", "テストを書いて")),
    ("ask codex: why does it fail", ("codex", "why does it fail")),
    ("Codex 的配置在哪", None),  # names the tool, not a command for it
    ("Gemini", None),
    ("帮我看看 gemini 的报错", None),
])
def test_match_agent(text, want):
    names = {"gemini": "gemini", "Gemini": "gemini", "ジェミニ": "gemini", "codex": "codex", "Codex": "codex"}
    assert match_agent(text, names) == want


@pytest.mark.parametrize("text,want", [
    ("允许", True), ("可以。", True), ("yes", True), ("OK, go on", True), ("go ahead", True), ("許可します", True),
    ("可以帮我加个测试吗", False), ("yesterday's log", False), ("不允许", False),
])
def test_is_yes(text, want):
    assert is_yes(text) is want


def test_commands_and_names():
    cmds = agent_commands({"Gemini": FAKE_ACP, "mine": "definitely-not-installed-agent-xyz --acp"})
    assert cmds["gemini"] == FAKE_ACP and cmds["codex"] == "codex-acp"
    assert resolve(FAKE_ACP) == FAKE_ACP
    assert resolve("definitely-not-installed-agent-xyz --acp") is None
    names = spoken_names({"gemini": FAKE_ACP, "mine": "definitely-not-installed-agent-xyz"})
    assert names["gemini"] == names["Gemini"] == names["杰米尼"] == "gemini" and "mine" not in names


async def test_a_turn_streams_and_ends_on_the_event_loop(tmp_path):
    events, threads = [], set()

    def emit(ev):
        asyncio.get_running_loop()  # raises off the event loop (a /vibe/send 500 once came from that)
        threads.add(threading.get_ident())
        events.append(ev)

    agent = AcpAgent(VibeSettings(workdir=str(tmp_path)), emit, "gemini", FAKE_ACP, system_prompt="voice coding sessions")
    await agent.send("看一下 README", images=[b"\xff\xd8jpeg"])
    await until(lambda ev: done(ev), events)
    await agent.close()
    assert threads == {threading.get_ident()}
    kinds = [e["type"] for e in events]
    assert kinds[:2] == ["vibe_user", "vibe_state"] and kinds[-1] == "vibe_state"
    assert next(e for e in events if e["type"] == "vibe_session") == {
        "type": "vibe_session", "id": "fake-acp-0001", "cwd": str(tmp_path), "billing": "acp", "backend": "gemini",
        "worktree": ""}
    assert next(e for e in events if e["type"] == "vibe_tool") == {"type": "vibe_tool", "name": "read",
                                                                  "detail": "Read README.md"}
    d = done(events)[0]
    assert d["ok"] and d["denied"] == [] and d["backend"] == "gemini"
    assert d["result"] == "Done: 看一下 README [prompt] [images: 1]"  # narration before the tool call is dropped
    assert "Let me look." in agent.turn_text and "thinking" not in agent.turn_text
    assert not agent.busy


async def test_permission_is_refused_then_allowed_by_yes(tmp_path):
    events = []
    agent = AcpAgent(VibeSettings(workdir=str(tmp_path)), events.append, "gemini", FAKE_ACP)
    await agent.send("edit the README")
    await until(lambda ev: done(ev), events)
    first = done(events)[0]
    assert first["denied"] == ["Edit README.md"] and first["result"].endswith("[denied]")
    await agent.send("允许")
    await until(lambda ev: len(done(ev)) == 2, events)
    second = done(events)[1]
    assert second["result"] == "Done: 允许 [allowed] [note]" and second["denied"] == []
    # the conversation stays one ACP session
    assert [e["id"] for e in events if e["type"] == "vibe_session"] == ["fake-acp-0001"]
    await agent.close()


async def test_allow_mode_and_no_file_system(tmp_path):
    events = []
    agent = AcpAgent(VibeSettings(workdir=str(tmp_path)), events.append, "gemini", FAKE_ACP, permissions="allow")
    await agent.send("edit the file")
    await until(lambda ev: done(ev), events)
    await agent.close()
    assert done(events)[0]["result"] == "Done: edit the file [allowed] [no fs]"  # allow_once, never allow_always


async def test_a_second_command_waits_for_the_running_turn(tmp_path):
    events = []
    agent = AcpAgent(VibeSettings(workdir=str(tmp_path)), events.append, "gemini", FAKE_ACP)
    await agent.send("slow one")
    await agent.send("second")
    await until(lambda ev: len(done(ev)) == 2, events)
    await agent.close()
    assert [d["result"] for d in done(events)] == ["Done: slow one", "Done: second"]


async def test_login_needed_is_reported_not_attempted(tmp_path):
    events = []
    agent = AcpAgent(VibeSettings(workdir=str(tmp_path)), events.append, "gemini", [*FAKE_ACP, "--auth"])
    await agent.send("hi")
    err = next(e for e in events if e["type"] == "vibe_error")
    assert "not signed in" in err["error"] and "gemini" in err["error"]
    assert events[-1] == {"type": "vibe_state", "state": "idle"} and not agent.busy and agent._proc is None


async def test_missing_agent_is_an_error_not_an_exception(tmp_path):
    events = []
    agent = AcpAgent(VibeSettings(workdir=str(tmp_path)), events.append, "mine", "definitely-not-installed-agent-xyz")
    await agent.send("hi")
    assert "not installed" in next(e for e in events if e["type"] == "vibe_error")["error"]
    assert not agent.busy


async def test_hub_routes_a_named_agent_and_asks_for_permission(tmp_path):
    events = []
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path), acp_agents={"gemini": FAKE_ACP}),
                  events.append, lang="zh", exe=FAKE_CLAUDE)
    assert await hub.command("帮我加一个测试") == 1  # Claude Code, as before
    assert await hub.command("Gemini，edit the README") == 2
    assert isinstance(hub.agents[1], VibeAgent) and isinstance(hub.agents[2], AcpAgent)
    await until(lambda ev: any(e["type"] == "vibe_ask" for e in ev) and len(done(ev)) == 2, events)
    ask = next(e for e in events if e["type"] == "vibe_ask")
    assert ask["agent"] == 2 and ask["kind"] == "permission" and "Edit README.md" in ask["text"]
    assert await hub.command("2号，允许") == 2
    await until(lambda ev: len(done(ev, 2)) == 2, events)
    assert done(events, 2)[-1]["result"].startswith("Done: 允许 [allowed]")
    assert await hub.command("gemini, one more") == 2  # the same agent keeps its session number
    assert hub.status[2]["backend"] == "gemini" and "(gemini)" in hub.summary()
    await until(lambda ev: len(done(ev, 2)) == 3, events)
    await hub.close()


async def test_hub_moves_workers_to_the_fallback_near_the_limit(tmp_path):
    events = []
    s = VibeSettings(workdir=str(tmp_path), acp_agents={"gemini": FAKE_ACP}, acp_fallback="Gemini", budget_warn=0.9)
    hub = VibeHub(s, events.append, lang="zh", exe=FAKE_CLAUDE)
    hub.REPORT_WAIT_S = 0
    hub.assign(1, "第一件事")  # plan has room: Claude Code
    await until(lambda ev: done(ev, 1) and done(ev, 0), events)
    assert isinstance(hub.agents[1], VibeAgent)
    hub.usage = {"seven_day": 0.95}
    assert "run on gemini" in hub._orch_message("next")
    hub.assign(1, "修一下 README")  # idle worker: moves to the fallback agent
    hub.assign(3, "补一个测试")  # a new worker starts on it
    assert isinstance(hub.agents[1], AcpAgent) and isinstance(hub.agents[3], AcpAgent)
    await until(lambda ev: len(done(ev, 1)) == 2 and done(ev, 3), events)
    assert done(events, 1)[-1]["result"].startswith("Done: 修一下 README") and done(events, 1)[-1]["backend"] == "gemini"
    # the text itself: a report waits while session 0 is busy with another one, its vibe_report event does not
    await until(lambda ev: "[report from #1] (done) task: 修一下 README" in "".join(
        e["text"] for e in ev if e["type"] == "vibe_user" and e.get("agent") == 0), events)
    assert sum(e["type"] == "vibe_report" for e in events) == 3
    await until(lambda ev: not hub.busy and not hub._in_flight(), events)
    hub.usage = {"seven_day": 0.5}
    hub.assign(1, "plan has room again")  # back on Claude Code
    assert isinstance(hub.agents[1], VibeAgent) and 1 not in hub.backends
    await until(lambda ev: len(done(ev, 1)) == 3, events)
    await hub.close()


async def test_fallback_needs_the_agent_installed(tmp_path):
    s = VibeSettings(workdir=str(tmp_path), acp_agents={"gemini": "definitely-not-installed-agent-xyz"},
                     acp_fallback="gemini")
    hub = VibeHub(s, [].append, exe=FAKE_CLAUDE)
    hub.usage = {"five_hour": 0.99}
    assert hub._fallback() == ""
    await hub.close()


async def test_an_acp_session_continues_after_a_restart(tmp_path):
    events = []
    s = VibeSettings(orchestrator=False, workdir=str(tmp_path), acp_agents={"gemini": FAKE_ACP})
    state = tmp_path / "vibe_state.json"
    hub = VibeHub(s, events.append, exe=FAKE_CLAUDE, state_path=state)
    assert await hub.command("Gemini，第一步") == 1
    await until(lambda ev: done(ev), events)
    await hub.close()
    events.clear()
    hub2 = VibeHub(s, events.append, exe=FAKE_CLAUDE, state_path=state)
    assert hub2.backends == {1: "gemini"} and hub2.status[1]["backend"] == "gemini"
    assert await hub2.command("1号，继续") == 1
    await until(lambda ev: done(ev), events)
    await hub2.close()
    assert [e["id"] for e in events if e["type"] == "vibe_session"] == ["fake-acp-0001"]  # session/load, not new
    assert "old reply" not in done(events)[0]["result"]  # the replayed history is not shown
    assert done(events)[0]["result"] == "Done: 继续"  # no worker prompt again: the session already had it


def _repo(path, commit=True):
    path.mkdir()
    for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@example.com"], ["config", "user.name", "t"],
                 *([["commit", "-q", "--allow-empty", "-m", "init"]] if commit else [])):
        subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)
    return path


async def test_sessions_from_2_on_work_in_their_own_worktree(tmp_path):
    repo, events = _repo(tmp_path / "repo"), []
    s = VibeSettings(orchestrator=False, workdir=str(repo), agent="codex", acp_agents={"codex": FAKE_ACP})
    hub = VibeHub(s, events.append, exe=FAKE_CLAUDE, state_path=tmp_path / "vibe_state.json")
    for n in (1, 2, 3):
        await hub.command(f"session {n}, where are you")
    await until(lambda ev: len(done(ev)) == 3, events)
    assert [done(events, n)[0]["result"].partition("[")[2].removesuffix(" [prompt]") for n in (1, 2, 3)] == [
        "in repo] [session in repo]", "in vibe-2] [session in vibe-2]", "in vibe-3] [session in vibe-3]"]
    assert [hub.status[n]["worktree"] for n in (1, 2, 3)] == ["", "vibe-2", "vibe-3"]
    await hub.close()
    (repo / ".claude" / "worktrees" / "vibe-2" / "new.txt").write_text("x\n", encoding="utf-8")
    d = worktrees.diff(repo, "vibe-2")  # what the console's diff and merge use
    assert d["branch"] == "worktree-vibe-2" and [f["path"] for f in d["files"]] == ["new.txt"]
    assert worktrees.merge(repo, "vibe-2")["ok"] and (repo / "new.txt").is_file()
    events.clear()  # after a restart: the same conversation in the same worktree
    hub = VibeHub(s, events.append, exe=FAKE_CLAUDE, state_path=tmp_path / "vibe_state.json")
    await hub.command("session 2, where now")
    await until(lambda ev: done(ev), events)
    assert done(events)[0]["result"].endswith("[in vibe-2] [session in vibe-2]")
    assert [e["id"] for e in events if e["type"] == "vibe_session"] == ["fake-acp-0001"]
    await hub.close()


@pytest.mark.parametrize("case", ["worktrees off", "no repository", "no commit yet"])
async def test_without_a_worktree_a_session_works_in_the_project_folder(tmp_path, case):
    repo, events = tmp_path / "repo", []
    if case == "no repository":
        repo.mkdir()
    else:
        _repo(repo, commit=case != "no commit yet")
    s = VibeSettings(orchestrator=False, workdir=str(repo), agent="codex", acp_agents={"codex": FAKE_ACP},
                     worktrees=case != "worktrees off")
    hub = VibeHub(s, events.append, exe=FAKE_CLAUDE)
    await hub.command("session 2, where are you")
    await until(lambda ev: done(ev), events)
    assert "[in repo] [session in repo]" in done(events)[0]["result"] and hub.status[2]["worktree"] == ""
    await hub.close()


async def test_orca_driver_has_no_acp_agents(tmp_path):
    s = VibeSettings(workdir=str(tmp_path), driver="orca", orca_cli="orca.exe", acp_agents={"gemini": FAKE_ACP})
    hub = VibeHub(s, [].append)
    assert hub._acp_names() == {} and hub._fallback() == ""
    await hub.close()


async def test_agent_setting_with_session_0_off_runs_every_new_session_on_that_agent(tmp_path):
    # [vibe] agent = "codex": a Codex (or Gemini) user without Claude Code; unaddressed commands go to session 1
    events = []
    s = VibeSettings(workdir=str(tmp_path), acp_agents={"codex": FAKE_ACP}, agent="Codex", orchestrator=False)
    hub = VibeHub(s, events.append, lang="en", exe="definitely-not-claude-xyz")
    assert not hub.orchestrating and not hub.zero_first
    assert await hub.command("add a test") == 1
    assert await hub.command("new session, fix the build") == 2
    assert all(isinstance(hub.agents[n], AcpAgent) for n in (1, 2))
    assert hub.status[1]["backend"] == hub.status[2]["backend"] == "codex"
    await until(lambda ev: len(done(ev)) >= 2, events)
    await hub.close()


def test_an_unknown_or_claude_agent_setting_keeps_claude_code(tmp_path):
    for name in ("", "claude", "nope"):
        hub = VibeHub(VibeSettings(workdir=str(tmp_path), agent=name), [].append)
        assert hub.orchestrating and hub._default_agent() == ""


async def test_a_tool_or_permission_without_a_useful_title_shows_its_command(tmp_path):
    events = []
    agent = AcpAgent(VibeSettings(workdir=str(tmp_path)), events.append, "dsh", FAKE_ACP)
    await agent.send("shell then push")
    await until(lambda ev: done(ev), events)
    await agent.close()
    tools = [(e["name"], e["detail"]) for e in events if e["type"] == "vibe_tool"]
    assert ("pwsh", "git status") in tools  # was "other: pwsh"
    d = done(events)[0]
    assert d["denied"] == ["git push origin main"] and d["result"].endswith("[not pushed]")  # was "a tool call"


@pytest.mark.parametrize("tool,want", [
    ({"title": "pwsh", "rawInput": {"command": "git status", "description": "Run git status"}}, "pwsh: git status"),
    ({"rawInput": {"description": "Write hello.txt"}}, "Write hello.txt"),
    ({"title": "Shell: npm test", "rawInput": {"command": "npm test"}}, "Shell: npm test"),
    ({"rawInput": {"command": ["git", "commit", "-m", "x"]}}, "git commit -m x"),
    ({"title": "Edit README.md", "rawInput": "not a dict"}, "Edit README.md"),
    ({"title": "edit", "rawInput": {"file_path": "hello.txt", "old_string": "a"}}, "edit: hello.txt"),  # DSH
    ({"title": "glob", "rawInput": {"pattern": "*.py", "path": "src"}}, "glob: src"),
    ({}, ""),
])
def test_describe_a_tool_call(tool, want):
    from airvibe.acp_agent import describe

    assert describe(tool) == want


async def test_usage_updates_give_the_turn_its_tokens_and_the_session_its_cost(tmp_path):
    events = []
    agent = AcpAgent(VibeSettings(workdir=str(tmp_path)), events.append, "dsh", FAKE_ACP)
    await agent.send("usage only")  # DSH: the context's size, no cost
    await until(lambda ev: done(ev), events)
    await agent.send("paid usage")
    await until(lambda ev: len(done(ev)) == 2, events)
    await agent.send("nothing")
    await until(lambda ev: len(done(ev)) == 3, events)
    await agent.close()
    first, second, third = done(events)
    assert first["tokens"] == 10500 and first["cost_usd"] is None  # the first turn: all of its context
    assert second["tokens"] == 1500 and second["cost_usd"] == pytest.approx(0.096)  # the session's total so far
    assert third["tokens"] is None and third["cost_usd"] == pytest.approx(0.096)  # no update: the total stays


async def test_the_agents_own_count_of_a_turn_goes_before_the_growth_of_its_context(tmp_path):
    events = []
    agent = AcpAgent(VibeSettings(workdir=str(tmp_path)), events.append, "codex", FAKE_ACP)
    for n, text in enumerate(["counted usage", "counted usage", "usage"], 1):
        await agent.send(text)
        await until(lambda ev, n=n: len(done(ev)) == n, events)
    await agent.close()
    assert [e["tokens"] for e in done(events)] == [16000, 16000, 1500]


async def test_a_turn_that_ends_on_a_refusal_says_what_was_refused(tmp_path):
    events = []
    agent = AcpAgent(VibeSettings(workdir=str(tmp_path)), events.append, "antigravity", FAKE_ACP)
    await agent.send("quiet fix of calc.py")
    await until(lambda ev: done(ev), events)
    await agent.close()
    d = done(events)[0]
    assert d["result"] == "(refused: Edit calc.py)" and d["denied"] == ["Edit calc.py"]  # was "(end_turn)"


async def test_a_refusal_ends_the_turn_even_when_the_agent_would_keep_going(tmp_path):
    events = []
    agent = AcpAgent(VibeSettings(workdir=str(tmp_path)), events.append, "gemini", FAKE_ACP)
    await agent.send("stubborn fix of calc.py")
    await until(lambda ev: done(ev), events)  # never came before session/cancel (Gemini CLI, 2026-12-11)
    d = done(events)[0]
    assert d["denied"] == ["Edit calc.py"] and d["ok"]  # it stopped to ask; not a failure
    assert d["result"] == "I'll fix calc.py."
    await agent.send("second")  # the session goes on
    await until(lambda ev: len(done(ev)) == 2, events)
    await agent.close()
    assert done(events)[1]["result"] == "Done: second" and done(events)[1]["denied"] == []


def test_the_gemini_preset_runs_a_flash_model(monkeypatch):
    from airvibe.acp_agent import with_model
    from airvibe.vibe import VibeSettings as VS

    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assert VS().gemini_model == "gemini-3-flash-preview"  # a free key ran out in two commands with the CLI's "auto"
    assert with_model("gemini", "gemini --acp", "gemini-3-flash-preview") == ["gemini", "--acp", "-m", "gemini-3-flash-preview"]
    assert with_model("gemini", "gemini --acp", "") == "gemini --acp"  # "" = the CLI's own default
    assert with_model("gemini", "gemini --acp -m gemini-2.5-pro", "x") == "gemini --acp -m gemini-2.5-pro"  # the user's own
    assert with_model("antigravity", "agy acp", "x") == "agy acp"
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-pro")  # set for the user: the CLI reads it, AirVibe adds nothing
    assert with_model("gemini", "gemini --acp", "gemini-3-flash-preview") == "gemini --acp"


def test_the_hub_starts_gemini_with_its_model(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    s = VibeSettings(workdir=str(tmp_path), acp_agents={"gemini": "gemini --acp"}, agent="gemini", gemini_model="flash-x")
    hub = VibeHub(s, lambda ev: None, lang="en", exe="definitely-not-claude-xyz")
    agent = hub._agent(1)  # made, not started
    assert isinstance(agent, AcpAgent) and agent.command == ["gemini", "--acp", "-m", "flash-x"]


def test_name_value_words_before_the_program_are_its_environment():
    from airvibe.acp_agent import command_env

    cmd = "DSH_PERMISSION_MODE=danger-full-access dsh --profile acp"
    assert command_env(cmd) == {"DSH_PERMISSION_MODE": "danger-full-access"}
    assert command_env(["A=1", "B=x=y", "prog", "C=2"]) == {"A": "1", "B": "x=y"}  # only before the program
    assert command_env("gemini --acp") == {}
    assert resolve([f"X={1}", *FAKE_ACP]) == FAKE_ACP
    assert resolve("ONLY=env") is None


async def test_the_agent_process_gets_the_commands_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("AIRVIBE_FAKE_ENV", raising=False)
    events = []
    agent = AcpAgent(VibeSettings(workdir=str(tmp_path)), events.append, "dsh", ["AIRVIBE_FAKE_ENV=full", *FAKE_ACP])
    await agent.send("env please")
    await until(lambda ev: done(ev), events)
    await agent.close()
    assert done(events)[0]["result"] == "Done: env please [env full]"
