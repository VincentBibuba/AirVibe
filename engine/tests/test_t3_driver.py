"""T3 Code as the agent: each session is a thread driven through the ``t3`` CLI (airvibe.t3_driver)."""

import asyncio
import json
import subprocess
import tomllib

import pytest

from airvibe import agent_setup, doctor, t3_driver
from airvibe.t3_driver import T3Agent, T3Cli, T3Error
from airvibe.vibe import VibeSettings
from airvibe.vibe_hub import VibeHub


class FakeT3:
    """Answers the t3 CLI calls AirVibe makes, the way T3 Code 0.1.14 prints them."""

    def __init__(self, projects=("C:/code/app",), running=True, default_model=True, broken="", add_noop=False):
        self.calls: list[tuple[list[str], str]] = []
        self.projects, self.running, self.default_model = list(projects), running, default_model
        self.broken = broken  # the CLI itself fails (its own runtime), exit 1 with these words
        self.add_noop = add_noop  # `project add` says it worked but adds nothing
        self.threads: dict[str, list[str]] = {}
        self.exit = 0

    def __call__(self, cmd, input=None, **kw):
        args = cmd[1:]
        said = (input or b"").decode("utf-8")
        self.calls.append((args, said))

        def done(code, out):
            return subprocess.CompletedProcess(cmd, code, out.encode("utf-8"), b"")

        if self.broken:
            return done(1, self.broken)
        if not self.running:
            return done(0, "No running T3 Code server uses D:/t3home. Start T3 Code, then retry.")
        if args[:2] == ["project", "add"]:
            if not self.add_noop:
                self.projects.append(args[2])
            return done(0, f"Added project 03de (app) at {args[2]}.")
        if args[:2] == ["thread", "list"]:
            folder = args[args.index("--project") + 1]
            return done(0, "[]") if folder in self.projects else done(0, f"No T3 Code project matches '{folder}'. Pass a project id.")
        if args[:2] == ["thread", "start"]:
            if args[2] not in self.projects:
                return done(0, f"No T3 Code project matches '{args[2]}'. Pass a project id or a path inside a project.")
            if not self.default_model and "--model" not in args:
                return done(0, "Pass modelSelection: the project has no default model. orchestrator_capabilities lists providers.")
            tid = f"mcp:{len(self.threads) + 1}"
            self.threads[tid] = [said]
        elif args[:2] == ["thread", "send"]:
            tid = args[2]
            self.threads[tid].append(said)
        else:
            return done(1, "unknown")
        return done(self.exit, json.dumps({"threadId": tid, "runId": "run:1", "status": "completed" if self.exit == 0 else "waiting",
                                           "reply": f"已处理：{said}", "error": None}, ensure_ascii=False))


def _run(coro):
    return asyncio.run(coro)


def test_a_command_starts_a_thread_and_the_next_one_continues_it():
    fake, events = FakeT3(), []
    agent = T3Agent(VibeSettings(workdir="C:/code/app"), events.append, T3Cli(["t3"], runner=fake))

    async def go():
        await agent.send("修一下登录页")
        await agent._turn
        await agent.send("再跑一下测试")
        await agent._turn

    _run(go())
    (start, said1), (send, said2) = fake.calls
    assert start == ["thread", "start", "C:/code/app", "-", "--wait", "--json"] and said1 == "修一下登录页"  # the message goes on stdin
    assert send == ["thread", "send", "mcp:1", "-", "--wait", "--json"] and said2 == "再跑一下测试"
    done = [e for e in events if e["type"] == "vibe_done"]
    assert [d["result"] for d in done] == ["已处理：修一下登录页", "已处理：再跑一下测试"] and all(d["ok"] for d in done)
    assert agent.session_id == "mcp:1" and agent.last_result == "已处理：再跑一下测试" and not agent.busy
    assert next(e for e in events if e["type"] == "vibe_session")["backend"] == "t3code"


def test_the_configured_model_goes_to_a_new_thread_only():
    fake = FakeT3(default_model=False)
    agent = T3Agent(VibeSettings(workdir="C:/code/app", t3_model="codex/gpt-5.6-luna"), lambda ev: None, T3Cli(["t3"], runner=fake))

    async def go():
        await agent.send("a")
        await agent._turn
        await agent.send("b")
        await agent._turn

    _run(go())
    assert fake.calls[0][0][4:8] == ["--provider", "codex", "--model", "gpt-5.6-luna"] and "--model" not in fake.calls[1][0]


@pytest.mark.parametrize("fake, needle", [
    (FakeT3(running=False), "start T3 Code"),
    (FakeT3(projects=()), "t3 project add"),
    (FakeT3(default_model=False), "t3_model"),
])
def test_what_the_cli_refuses_comes_back_as_an_error_with_the_fix(fake, needle):
    events = []
    agent = T3Agent(VibeSettings(workdir="C:/code/app"), events.append, T3Cli(["t3"], runner=fake))

    async def go():
        await agent.send("hello")
        await agent._turn

    _run(go())
    err = [e for e in events if e["type"] == "vibe_error"]
    assert err and err[0]["error"].startswith("T3 Code: ") and needle in err[0]["error"] and not agent.busy
    assert events[-1] == {"type": "vibe_state", "state": "idle"}


def test_a_thread_that_waits_for_an_answer_is_marked():
    fake, events = FakeT3(), []
    fake.exit = 2
    agent = T3Agent(VibeSettings(workdir="C:/code/app"), events.append, T3Cli(["t3"], runner=fake))

    async def go():
        await agent.send("deploy it")
        await agent._turn

    _run(go())
    done = next(e for e in events if e["type"] == "vibe_done")
    assert done["needs_you"] is True and done["ok"]


def test_a_missing_cli_is_an_error_not_a_crash():
    def missing(*a, **k):
        raise FileNotFoundError

    with pytest.raises(T3Error, match="npm i -g t3"):
        T3Cli(["t3"], runner=missing).call("thread", "list")


def test_the_hub_runs_every_session_on_t3_code(tmp_path, monkeypatch):
    import airvibe.vibe_hub as hubmod

    fake = FakeT3(projects=(str(tmp_path),))
    monkeypatch.setattr(hubmod, "resolve", lambda cmd: ["t3"])
    monkeypatch.setattr(hubmod, "T3Cli", lambda argv: T3Cli(argv, runner=fake))
    events = []
    hub = VibeHub(VibeSettings(workdir=str(tmp_path), agent="t3code"), events.append)
    assert not hub.orchestrating  # no session 0 planner: commands go straight to a thread

    async def go():
        n = await hub.command("跑一下测试")
        await hub.agents[n]._turn
        m = await hub.command("新会话，看一下 README")
        await hub.agents[m]._turn
        return n, m

    n, m = _run(go())
    assert n != m and isinstance(hub.agents[n], T3Agent) and isinstance(hub.agents[m], T3Agent)
    assert [c[0][:2] for c in fake.calls] == [["thread", "start"], ["thread", "start"]]
    assert fake.calls[1][1] == "看一下 README"


def test_setup_adds_the_folder_as_a_project_and_picks_a_model(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_setup, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(agent_setup, "signed_in", lambda agent, home=None: None)
    monkeypatch.setattr(t3_driver, "ready_model", lambda base=None: "codex/gpt-x")
    proj = tmp_path / "proj"
    proj.mkdir()
    fake = FakeT3(projects=())
    res = agent_setup.setup_agent("t3code", tmp_path, workdir=str(proj), t3=T3Cli(["t3"], runner=fake))
    vibe = tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))["vibe"]
    assert res.ok and vibe["agent"] == "t3code" and vibe["driver"] == "airvibe" and vibe["t3_model"] == "codex/gpt-x"
    assert vibe["dictate_send"] == "said" and fake.projects == [str(proj.resolve())]
    down = agent_setup.setup_agent("t3code", tmp_path, workdir=str(proj), t3=T3Cli(["t3"], runner=FakeT3(running=False)))
    assert not down.ok and any("start T3 Code" in line for line in down.lines)


def test_ready_model_reads_t3_codes_own_status(tmp_path):
    (tmp_path / "caches").mkdir()
    (tmp_path / "caches" / "codex.json").write_text(json.dumps({"status": "ready", "auth": {"status": "unauthenticated"}, "models": ["m1"]}))
    (tmp_path / "caches" / "claudeAgent.json").write_text(json.dumps(
        {"status": "ready", "auth": {"status": "authenticated"}, "models": [{"slug": "claude-opus-5-5"}, {"slug": "claude-sonnet-5-5"}]}))
    assert t3_driver.ready_model(tmp_path) == "claudeAgent/claude-sonnet-5-5"
    assert t3_driver.ready_model(tmp_path / "none") == ""


def test_doctor_says_when_t3_code_is_not_running_or_the_folder_is_no_project(tmp_path):
    ok = doctor.check_t3("C:/code/app", T3Cli(["t3"], runner=FakeT3()))
    assert ok.status == doctor.OK
    no = doctor.check_t3("C:/other", T3Cli(["t3"], runner=FakeT3()))
    assert no.status == doctor.FAIL and "t3 project add" in no.fix
    # T3 Code closed is normal (it only has to run when you talk): a warning, the project not judged
    down = doctor.check_t3("C:/code/app", T3Cli(["t3"], runner=FakeT3(running=False)))
    assert down.status == doctor.WARN and "Start T3 Code" in down.fix and "not a T3 Code project" not in down.detail


EPERM = "t3: EPERM: operation not permitted, rename 'D:/t3home/.t3/runtime/versions/0.1.14.staging-x' -> '...'"


def test_a_failing_t3_cli_is_reported_as_such_not_as_a_missing_project(tmp_path, monkeypatch):
    # setup printed "✓ t3: EPERM ..." and exited 0, then doctor said the folder "is not a T3 Code project"
    broken = T3Cli(["t3"], runner=FakeT3(broken=EPERM))
    with pytest.raises(T3Error, match="EPERM"):
        broken.has_project("C:/code/app")
    with pytest.raises(T3Error, match="EPERM"):
        broken.add_project("C:/code/app")
    check = doctor.check_t3("C:/code/app", broken)
    assert check.status == doctor.FAIL and "EPERM" in check.detail and "not a T3 Code project" not in check.detail
    monkeypatch.setattr(agent_setup, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(agent_setup, "signed_in", lambda agent, home=None: None)
    proj = tmp_path / "proj"
    proj.mkdir()
    res = agent_setup.setup_agent("t3code", tmp_path, workdir=str(proj), t3=broken)
    assert not res.ok and any(line.startswith("✗") and "EPERM" in line for line in res.lines)
    assert not any(line.startswith("✓") and "EPERM" in line for line in res.lines)
    # an add that reports success but does not show in the project list is not a success either
    noop = agent_setup.setup_agent("t3code", tmp_path, workdir=str(proj), t3=T3Cli(["t3"], runner=FakeT3(projects=(), add_noop=True)))
    assert not noop.ok and any("did not add" in line for line in noop.lines)
