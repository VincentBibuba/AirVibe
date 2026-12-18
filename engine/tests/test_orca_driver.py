import asyncio
import json
import subprocess
import threading

import pytest

from airvibe.orca_driver import (
    OrcaAgent,
    OrcaCli,
    OrcaError,
    OrcaTarget,
    OrcaTargets,
    match_target,
    split_waiting,
    spoken_names,
)
from airvibe.vibe import VibeSettings
from airvibe.vibe_hub import VibeHub


class FakeOrca:
    """Answers the orca CLI calls AirVibe makes, the way Orca 1.4 prints them with --json."""

    def __init__(self, bots=("文档 Docs", "Web Dev"), chats=()):
        self.calls: list[list[str]] = []
        self.sent: dict[str, list[str]] = {}
        self.bots = list(bots)
        self.chats = [dict(c) for c in chats]
        self.launched = 0
        self.fail: str = ""
        self.now: list[str] = []  # sessions sent to with --now
        self.pending: dict[str, str] = {}  # session -> the question it waits on (agent read)
        self.items: dict[str, list[dict]] = {}  # bot -> its Needs-you items

    def __call__(self, cmd, **kw):
        args = cmd[1:-1]  # drop the exe and --json
        self.calls.append(args)
        ok, result = True, {}
        if self.fail and args[:2] == self.fail.split():
            ok, result = False, None
        elif args[:2] == ["agent", "launch"]:
            self.launched += 1
            sid = f"new-{self.launched}"
            self.chats.append({"orcaSessionId": sid, "kind": "chat", "state": "done", "title": ""})
            result = {"outcome": {"kind": "structured", "sessionId": sid}}
        elif args[:2] == ["agent", "send"]:
            sid = args[2].split(":", 1)[1]
            self.sent.setdefault(sid, []).append(args[3])
            if "--now" in args[4:]:  # answers the open question, like Orca does
                self.now.append(sid)
                self.pending.pop(sid, None)
            result = {"status": "accepted", "receipt": {"requestId": f"req-{sid}-{len(self.sent[sid])}"}}
        elif args[:2] == ["agent", "wait"]:
            result = {"status": "done", "outcome": "success"}
        elif args[:2] == ["agent", "read"]:
            sid = args[2].split(":", 1)[1]
            last = (self.sent.get(sid) or [""])[-1]
            result = {"state": "done", "entries": [{"kind": "message", "role": "user", "text": last},
                                                   {"kind": "message", "role": "assistant", "text": f"已处理：{last}"}]}
            if sid in self.pending:
                result["entries"].append({"kind": "question", "pending": True, "text": self.pending[sid]})
        elif args[:2] == ["agent", "list"]:
            result = {"agents": self.chats}
        elif args[:2] == ["bot", "list"]:
            result = {"bots": [{"name": b} for b in self.bots]}
        elif args[:3] == ["bot", "item", "list"]:
            result = {"botName": args[4], "items": self.items.get(args[4], [])}
        elif args[:2] == ["bot", "chats"]:
            result = {"chats": [{"id": "bot-" + args[3].split()[0], "title": "Home"}]}
        out = {"ok": ok, "result": result} if ok else {"ok": False, "error": {"message": "nope"}}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(out, ensure_ascii=False).encode("utf-8"), b"")


@pytest.mark.parametrize("text,want", [
    ("文档，看看今天有没有新着", ("文档 Docs", "看看今天有没有新着")),
    ("跟文档说帮我更新一下表格", ("文档 Docs", "帮我更新一下表格")),
    ("Web Dev, run the tests", ("Web Dev", "run the tests")),
    ("@Docs 今天的巡回结果", ("文档 Docs", "今天的巡回结果")),
    ("web：看一下 CI", ("Web Dev", "看一下 CI")),
])
def test_match_target(text, want):
    names = {s: OrcaTarget("bot", b) for b in ("文档 Docs", "Web Dev") for s in spoken_names(b)}
    hit = match_target(text, names)
    assert hit and (hit[0].name, hit[1]) == want


@pytest.mark.parametrize("text", ["文档的事情怎么样了", "Documents to read today", "文档", "帮我跑一下测试"])
def test_match_target_leaves_ordinary_commands(text):
    names = {s: OrcaTarget("bot", "文档 Docs") for s in spoken_names("文档 Docs")}
    assert match_target(text, names) is None


def test_cli_reports_orca_errors():
    fake = FakeOrca()
    fake.fail = "agent send"
    with pytest.raises(OrcaError, match="nope"):
        OrcaCli("orca.exe", runner=fake).send("s1", "x")


def test_agent_opens_a_chat_then_reads_the_reply_back(tmp_path):
    fake = FakeOrca()
    events, threads = [], set()

    def emit(ev):  # the server broadcasts events with asyncio: they must come from the loop's thread
        threads.add(threading.current_thread())
        events.append(ev)

    agent = OrcaAgent(OrcaCli("orca.exe", runner=fake), emit, workspace="C:/AI", shot_dir=tmp_path)

    async def go():
        await agent.send("跑一下测试：中文「引号」。", [b"\xff\xd8jpeg"])
        await agent._follow

    asyncio.run(go())
    launch = next(c for c in fake.calls if c[:2] == ["agent", "launch"])
    assert launch[-1] == "path:C:/AI"
    sent = fake.sent["new-1"][0]
    assert sent.startswith("跑一下测试：中文「引号」。") and "[截图]" in sent
    assert len(list(tmp_path.glob("*.jpg"))) == 1
    kinds = [e["type"] for e in events]
    assert kinds[:2] == ["vibe_user", "vibe_state"] and "vibe_session" in kinds
    done = next(e for e in events if e["type"] == "vibe_done")
    assert done["ok"] and done["result"].startswith("已处理：跑一下测试")
    assert not agent.busy and agent.session_id == "new-1"
    assert threads == {threading.main_thread()}


def test_agent_says_when_the_chat_waits_for_the_user():
    fake = FakeOrca()
    fake.chats = [{"orcaSessionId": "s1", "kind": "chat", "state": "waiting", "title": "x"}]
    events = []
    cli = OrcaCli("orca.exe", runner=fake)
    cli.wait = lambda request, timeout=0: {"status": "timed_out"}
    agent = OrcaAgent(cli, events.append, target=OrcaTarget("chat", "x", "s1"))

    async def go():
        await agent.send("继续")
        await agent._follow

    asyncio.run(go())
    done = next(e for e in events if e["type"] == "vibe_done")
    assert "等你回答" in done["result"]


def test_the_line_for_running_workers_is_not_shown():
    assert split_waiting("派给了三个。\n\n[waiting for workers]") == ("派给了三个。", True)
    assert split_waiting("Started.\n**[Waiting for workers]**\n") == ("Started.", True)
    assert split_waiting("I am [waiting for workers] here") == ("I am [waiting for workers] here", False)


def follow(monkeypatch, replies):
    """Send one command to a bot whose chat then shows ``replies``, one per look; the events."""
    monkeypatch.setattr("airvibe.orca_driver.LATER_POLL_S", 0)
    left, events = list(replies), []
    cli = OrcaCli("orca.exe", runner=FakeOrca())

    def reply(session):
        out = left.pop(0)
        if isinstance(out, Exception):
            raise out
        return out

    cli.reply = reply
    agent = OrcaAgent(cli, events.append, target=OrcaTarget("chat", "x", "s1"))

    async def go():
        await agent.send("改三处")
        first = agent._follow
        await first
        if agent._follow is not first:
            await agent._follow

    asyncio.run(go())
    return agent, [e for e in events if e["type"] in ("vibe_done", "vibe_error")], left


def test_a_chat_that_waits_for_its_workers_is_followed_to_the_summary(monkeypatch):
    out = "派给了两个。\n[waiting for workers]"
    agent, done, left = follow(monkeypatch, [
        ("done", out), ("done", out), ("working", "看一下"), OrcaError("busy"), ("done", "第一个好了。\n[waiting for workers]"),
        ("done", "两个都好了。"), ("done", "别的事")])
    assert [e["result"] for e in done] == ["派给了两个。", "第一个好了。", "两个都好了。"]
    assert agent.last_result == "两个都好了。" and not agent.busy
    assert left == [("done", "别的事")]  # the summary came: what the chat says later is not AirVibe's


def test_a_chat_without_that_line_is_not_followed(monkeypatch):
    _, done, left = follow(monkeypatch, [("done", "好了。"), ("done", "别的事")])
    assert [e["result"] for e in done] == ["好了。"] and len(left) == 1


def test_a_stop_for_the_user_while_workers_run_is_said_once(monkeypatch):
    out = "派了。\n[waiting for workers]"
    _, done, _ = follow(monkeypatch, [("done", out), ("waiting", "删掉吗？"), ("waiting", "删掉吗？"), ("working", "好"),
                                      ("done", "都好了。")])
    assert [bool(e.get("needs_you")) for e in done] == [False, True, False]
    assert done[-1]["result"] == "都好了。"


def test_following_ends_when_orca_is_gone(monkeypatch):
    _, done, _ = follow(monkeypatch, [("done", "派了。\n[waiting for workers]"), *[OrcaError("Orca is not running")] * 5])
    assert done[-1]["type"] == "vibe_error" and "not running" in done[-1]["error"]


def test_targets_from_bots_and_aliases():
    fake = FakeOrca(chats=[{"orcaSessionId": "c9", "kind": "chat", "title": "Paper review for ACL"},
                           {"orcaSessionId": "t3", "kind": "terminal", "title": "deploy watcher"}])
    names = OrcaTargets(OrcaCli("orca.exe", runner=fake), {"论文": "paper review", "部署": "deploy", "钱": "文档 docs"}).names()
    assert names["文档"].kind == "bot" and names["Docs"].name == "文档 Docs"
    assert (names["论文"].kind, names["论文"].session) == ("chat", "c9")
    assert names["部署"].kind == "terminal"
    assert names["钱"] == OrcaTarget("bot", "文档 Docs")


def _hub(tmp_path, fake, events=None):
    s = VibeSettings(workdir="C:/AI", driver="orca", orca_cli="orca.exe")
    hub = VibeHub(s, (events if events is not None else []).append, state_path=tmp_path / "vibe_state.json")
    hub._orca_cli._run = fake
    return hub


def test_hub_routes_names_and_numbers_to_orca(tmp_path):
    fake = FakeOrca()
    hub = _hub(tmp_path, fake)
    assert not hub.orchestrating and hub.current == 1

    async def go():
        n1 = await hub.command("文档，看看今天有没有新着")
        await hub.agents[n1]._follow
        n2 = await hub.command("新会话，修一下 README")
        await hub.agents[n2]._follow
        again = await hub.command("文档，再看一下")
        await hub.agents[again]._follow
        return n1, n2, again

    n1, n2, again = asyncio.run(go())
    assert (n1, n2, again) == (1, 2, 1)
    assert fake.sent["bot-文档"] == ["看看今天有没有新着", "再看一下"]
    assert fake.sent["new-1"] == ["修一下 README"]
    saved = json.loads((tmp_path / "vibe_state.json").read_text(encoding="utf-8"))
    assert saved["targets"]["1"] == ["bot", "文档 Docs", ""]

    # after a restart the bot keeps its number and its chat
    hub2 = _hub(tmp_path, fake)

    async def later():
        n = await hub2.command("文档，还有吗")
        await hub2.agents[n]._follow
        return n

    assert asyncio.run(later()) == 1
    assert fake.sent["bot-文档"][-1] == "还有吗"
    assert hub2._next_free() == 3


@pytest.mark.parametrize(("setting", "agent"), [("codex", "codex"), ("claude", "claude"), ("", "claude")])
def test_a_new_chat_opens_on_the_agent_of_the_setting(setting, agent):
    fake = FakeOrca()
    hub = VibeHub(VibeSettings(workdir="C:/AI", driver="orca", orca_cli="orca.exe", orca_agent=setting), lambda ev: None)
    hub._orca_cli._run = fake

    async def go():
        n = await hub.command("二号，跑一下测试")
        await hub.agents[n]._follow
        await hub.close()

    asyncio.run(go())
    launch = next(c for c in fake.calls if c[:2] == ["agent", "launch"])
    assert launch[launch.index("--agent") + 1] == agent


def test_airvibe_driver_is_unchanged(tmp_path):
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), [].append)
    assert hub.orchestrating and hub._orca_cli is None and hub.current == 0


def test_targets_do_not_ask_orca_on_every_command_while_it_is_down():
    fake = FakeOrca()
    fake.fail = "bot list"
    targets = OrcaTargets(OrcaCli("orca.exe", runner=fake))
    assert targets.names() == {} and targets.names() == {}
    assert sum(c[:2] == ["bot", "list"] for c in fake.calls) == 1


def test_orca_hub_has_no_undo_and_agents_look_like_vibe_agents(tmp_path):
    s = VibeSettings(workdir="C:/AI", driver="orca", orca_cli="orca.exe")
    hub = VibeHub(s, [].append, undo_dir=tmp_path / "undo")
    assert hub.undo_dir is None
    assert hub._agent(1)._proc is None  # the console's history asks every agent for its process


def test_unaddressed_commands_go_to_the_hub_bot_as_session_0(tmp_path):
    fake = FakeOrca(bots=("文档 Docs", "调度 Hub"))
    s = VibeSettings(workdir="C:/AI", driver="orca", orca_cli="orca.exe", orca_hub="调度 Hub")
    hub = VibeHub(s, [].append, state_path=tmp_path / "vibe_state.json")
    hub._orca_cli._run = fake
    assert hub.zero_first and not hub.orchestrating and hub.current == 0

    async def say(h, text):
        n = await h.command(text)
        if n in h.agents and h.agents[n]._follow:
            await h.agents[n]._follow
        return n

    async def go():
        return [await say(hub, "今天有什么要做的"), await say(hub, "文档，看看新着"),
                await say(hub, "切到1号"), await say(hub, "继续"), await say(hub, "调度，帮我开个新会话查机票")]

    assert asyncio.run(go()) == [0, 1, 1, 0, 0]
    assert fake.sent["bot-调度"] == ["今天有什么要做的", "继续", "帮我开个新会话查机票"]
    assert fake.sent["bot-文档"] == ["看看新着"]

    hub2 = VibeHub(s, [].append, state_path=tmp_path / "vibe_state.json")
    hub2._orca_cli._run = fake
    assert asyncio.run(say(hub2, "还有别的吗")) == 0 and fake.sent["bot-调度"][-1] == "还有别的吗"


def test_naming_the_hub_bot_first_still_gives_session_0(tmp_path):
    fake = FakeOrca(bots=("调度 Hub",))
    s = VibeSettings(workdir="C:/AI", driver="orca", orca_cli="orca.exe", orca_hub="调度 Hub")
    hub = VibeHub(s, [].append)
    hub._orca_cli._run = fake

    async def go():
        n = await hub.command("调度，今天有什么")
        await hub.agents[n]._follow
        m = await hub.command("再看一下")
        await hub.agents[m]._follow
        return n, m

    assert asyncio.run(go()) == (0, 0)
    assert fake.sent["bot-调度"] == ["今天有什么", "再看一下"] and list(hub.agents) == [0]
