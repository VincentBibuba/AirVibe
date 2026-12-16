import asyncio
import threading

import pytest
from test_orca_driver import FakeOrca

from airvibe.orca_voice import Ask, Pick, item_asks, parse_orca_query, parse_pick, status_text
from airvibe.vibe import VibeSettings
from airvibe.vibe_hub import VibeHub


@pytest.mark.parametrize("text,want", [
    ("有什么要我决定的", "decide"), ("有没有需要我拍板的事？", "decide"), ("现在有什么要我回答的吗", "decide"),
    ("谁在等我", "decide"), ("決めることある？", "decide"), ("判断待ちは？", "decide"),
    ("anything for me to decide?", "decide"), ("What needs me", "decide"),
    ("现在都在干嘛", "status"), ("大家在忙什么呢", "status"), ("现在什么情况", "status"), ("今どうなってる？", "status"),
    ("みんな何してる", "status"), ("status", "status"), ("What's going on?", "status"),
    ("先不管", "defer"), ("後で", "defer"), ("skip", "defer"),
    ("现在帮我跑一下测试", None), ("看看2号在干嘛", None), ("决定用 JWT", None), ("status of the build is red", None),
])
def test_orca_queries(text, want):
    assert parse_orca_query(text) == want


@pytest.mark.parametrize("text,want", [
    ("第一个选推荐的", Pick(1, recommended=True, explicit=True)),
    ("1号选第二个", Pick(1, option=2, explicit=True)),
    ("选推荐的", Pick(None, recommended=True, explicit=True)),
    ("第二个", Pick(None, option=2, explicit=True)),
    ("1番目はおすすめで", Pick(1, recommended=True)),
    ("first one, recommended", Pick(1, recommended=True)),
    ("number two, option one", Pick(2, option=1)),
    ("第二个回答：等周一", Pick(2, words="等周一", explicit=True)),
    ("1号，跑一下测试", Pick(1, words="跑一下测试")),
    ("第二个文件也改一下", Pick(2, words="文件也改一下")),
    ("用 JWT", Pick(None, words="用 JWT", explicit=False)),
])
def test_parse_pick(text, want):
    assert parse_pick(text) == want


def test_choice_maps_picks_to_option_labels():
    ask = Ask("item", "家务 Home", "周六去哪家？", "c", options=["A店", "B店"], recommended=1)
    assert ask.choice(Pick(None, recommended=True)) == "B店"
    assert ask.choice(Pick(None, option=1)) == "A店"
    assert ask.choice(Pick(None, option=3)) is None
    assert ask.choice(Pick(None, words="b店")) == "B店"
    assert ask.choice(Pick(None, words="都不去")) == "都不去"
    chat = Ask("chat", "x", "?", "c")  # Orca shows a chat's question without its options: the pick goes in words
    assert chat.choice(Pick(None, recommended=True)) == "选推荐的那个"
    assert chat.choice(Pick(None, option=2), "en") == "option 2"


def _item(number=7, uid="u7", question="周六去哪家店？", labels=("A店", "B店"), rec=1, chat="bot-家务", kind="home"):
    replies = [{"label": x, "recommended": i == rec} for i, x in enumerate(labels)]
    return {"uid": uid, "number": number, "title": "周末采购", "status": "needs_you",
            "chat": {"id": chat, "kind": kind, "title": "Home"},
            "question": {"eventId": "e9", "text": question, "gist": "", "decisions": [{"question": question, "replies": replies}]}}


def test_item_asks_reads_orca_decisions_and_prose():
    [a] = item_asks("家务 Home", _item())
    assert (a.kind, a.who, a.item, a.options, a.recommended, a.session, a.home) == \
        ("item", "家务 Home", 7, ["A店", "B店"], 1, "bot-家务", True)
    prose = {"uid": "u1", "number": 1, "title": "t", "chat": {"id": "c"}, "question": {"gist": "Merge without review?"}}
    assert item_asks("Web Dev", prose)[0].question == "Merge without review?"


def test_status_text_is_short():
    rows = [{"orcaSessionId": "1", "state": "working", "workspace": "Web Dev", "title": "Web Dev"},
            {"orcaSessionId": "2", "state": "blocked", "workspace": "AI", "title": "修登录页"},
            {"orcaSessionId": "3", "state": "done", "workspace": "家务 Home", "title": "家务 Home"},
            {"orcaSessionId": "4", "state": "done", "workspace": "AI", "title": "x"}]
    text = status_text(rows, {"Web Dev", "家务 Home"}, "zh")
    assert text == "1 个在干活：Web Dev。1 个在等你：修登录页。其余 2 个空闲。"
    assert status_text([], set(), "en") == "No chats are open in Orca"


def _orca_hub(tmp_path, fake, hub_bot="调度 Hub"):
    events, spoken, threads = [], [], set()

    def emit(ev):  # events go to the overlay with asyncio: they must come from the loop's thread
        threads.add(threading.current_thread())
        events.append(ev)

    s = VibeSettings(workdir="C:/AI", driver="orca", orca_cli="orca.exe", orca_hub=hub_bot)
    hub = VibeHub(s, emit, state_path=tmp_path / "vibe_state.json", speak_fn=lambda text, lang: spoken.append(text))
    hub.talk.announce = True  # 播报 on: questions and answers are read
    hub._orca_cli._run = fake
    return hub, events, spoken, threads


async def _say(hub, text):
    n = await hub.command(text)
    if n in hub.agents and hub.agents[n]._follow:
        await hub.agents[n]._follow
    return n


def test_a_waiting_chat_is_read_out_and_the_next_command_answers_it(tmp_path):
    fake = FakeOrca(bots=("调度 Hub", "家务 Home"))
    chat = {"orcaSessionId": "c1", "kind": "chat", "state": "working", "title": "修登录页", "workspace": "AI", "updatedAt": 1}
    fake.chats = [chat]
    hub, events, spoken, threads = _orca_hub(tmp_path, fake)

    async def go():
        await hub.orca_poll()  # nothing waits yet
        chat.update(state="blocked", updatedAt=2)
        fake.pending["c1"] = "登录用 JWT 还是 session？"
        await hub.orca_poll()
        asked = [e for e in events if e["type"] == "vibe_ask"]
        assert len(asked) == 1 and asked[0]["question"] == "登录用 JWT 还是 session？"
        assert spoken[-1] == "修登录页在问：登录用 JWT 还是 session？直接说答案就会发给它"
        n = asked[0]["agent"]
        assert hub.status[n]["asking"] and hub.answer_to.session == "c1"
        await hub.orca_poll()  # still waiting: not read out twice
        assert len([e for e in events if e["type"] == "vibe_ask"]) == 1

        assert await _say(hub, "用 JWT") == n
        assert fake.sent["c1"] == ["用 JWT"] and fake.now == ["c1"]  # into the open turn, not queued behind it
        # with 播报 on the chat's digest may follow ("1号完成了。…")
        assert hub.answer_to is None and "已回复修登录页：用 JWT" in spoken[-2:]
        await hub.orca_poll()  # Orca's list still says waiting for a while: answered, not asked again
        assert len([e for e in events if e["type"] == "vibe_ask"]) == 1
        assert await _say(hub, "今天有什么要做的") == 0  # back to the hub bot
        chat.update(state="done", updatedAt=3)
        await hub.orca_poll()
        assert "asking" not in hub.status[n]

    asyncio.run(go())
    assert fake.sent["bot-调度"] == ["今天有什么要做的"]
    assert threads == {threading.main_thread()}
    board = [e for e in events if e["type"] == "vibe_orca"][-1]["agents"]
    assert board[0]["name"] == "修登录页" and board[0]["state"] == "done"
    assert all(e.get("driver") == "orca" for e in events if e["type"] == "vibe_board")


def test_the_board_carries_each_chats_whole_title_and_reply(tmp_path):
    fake = FakeOrca(bots=("调度 Hub",))
    chat = {"orcaSessionId": "w1", "kind": "chat", "state": "working", "repo": "airvibe", "workspace": "Docs polish",
            "title": "Repo: airvibe (example/app). Read README first, then fix the docs page",
            "lastAssistantMessage": "完成。<br>**PR** 在 [这里](https://example.com)", "updatedAt": 1796303478756}
    fake.chats = [chat]
    hub, events, _, _ = _orca_hub(tmp_path, fake)

    async def go():
        await hub.orca_poll()
        chat["updatedAt"] = 1796303499000  # still working, nothing else moved: no new board
        await hub.orca_poll()

    asyncio.run(go())
    boards = [e for e in events if e["type"] == "vibe_orca"]
    assert len(boards) == 1
    a = boards[0]["agents"][0]
    assert a["workspace"] == "Docs polish" and a["repo"] == "airvibe" and a["title"].startswith("Repo: airvibe")
    assert a["text"] == chat["lastAssistantMessage"] and a["updated"] == 1796303478.756
    assert a["name"] == "Repo: airvibe (e…"  # the overlay's short name is unchanged


def test_what_waited_at_startup_is_one_line_and_skip_keeps_commands_free(tmp_path):
    fake = FakeOrca(bots=("调度 Hub",))
    fake.chats = [{"orcaSessionId": "c1", "kind": "chat", "state": "waiting", "title": "a"},
                  {"orcaSessionId": "c2", "kind": "chat", "state": "blocked", "title": "b"}]
    hub, events, spoken, _ = _orca_hub(tmp_path, fake)

    async def go():
        await hub.orca_poll()
        assert [e["kind"] for e in events if e["type"] == "vibe_ask"] == ["summary"]
        assert hub.answer_to is None and spoken == ["有 2 件事在等你决定，说「有什么要我决定的」听详情"]
        fake.chats.append({"orcaSessionId": "c3", "kind": "chat", "state": "waiting", "title": "c"})
        await hub.orca_poll()
        assert hub.answer_to.session == "c3"
        await _say(hub, "先不管")
        assert hub.answer_to is None and spoken[-1].startswith("好，先放着")
        return await _say(hub, "看看新着")

    assert asyncio.run(go()) == 0
    assert fake.sent == {"bot-调度": ["看看新着"]}


def test_decisions_are_listed_picked_and_confirmed(tmp_path):
    fake = FakeOrca(bots=("调度 Hub", "家务 Home"))
    fake.chats = [{"orcaSessionId": "c1", "kind": "chat", "state": "waiting", "title": "修登录页"}]
    fake.pending["c1"] = "要不要删旧表？"
    fake.items = {"家务 Home": [_item()]}
    hub, events, spoken, _ = _orca_hub(tmp_path, fake)

    async def go():
        assert await hub.command("有什么要我决定的") is None
        listed = next(e for e in events if e["type"] == "vibe_decisions")
        assert [(d["i"], d["who"]) for d in listed["items"]] == [(1, "修登录页"), (2, "家务 Home")]
        assert "推荐 B店" in spoken[-1] and spoken[-1].startswith("有 2 件事等你决定。")
        await _say(hub, "第二个选推荐的")
        assert spoken[-1] == "已回复家务 Home：B店"
        await _say(hub, "第二个选第一个")
        assert spoken[-1] == "家务 Home的这个已经回答过了"
        await _say(hub, "1号回答：先别删")
        assert spoken[-1] == "已回复修登录页：先别删"
        await _say(hub, "第二个文件也改一下")  # starts with a number, picks nothing: an ordinary command
        await hub.orca_poll(items=True)  # the bot has not moved the item yet: it is not read out again
        return [e for e in events if e["type"] == "vibe_ask" and e.get("kind") == "question"]

    assert asyncio.run(go()) == []
    assert fake.sent["bot-家务"] == ["[语音回答 #7「周末采购」] 周六去哪家店？ → B店"]
    assert fake.sent["c1"] == ["先别删"] and fake.now == ["c1"]
    assert fake.sent["bot-调度"] == ["第二个文件也改一下"]


def test_a_chat_question_takes_option_words_and_keeps_whole_answers(tmp_path):
    fake = FakeOrca(bots=("调度 Hub",))
    fake.chats = [{"orcaSessionId": "c1", "kind": "chat", "state": "working", "title": "迁移"}]
    hub = _orca_hub(tmp_path, fake)[0]

    async def go():
        await hub.orca_poll()
        for q in ("删旧表吗？", "用哪个备份？"):
            fake.chats[0]["state"] = "blocked"
            fake.pending["c1"] = q
            hub._answered.clear()
            await hub.orca_poll()
            await _say(hub, "选推荐的" if q == "删旧表吗？" else "第二个备份先别动")
            fake.chats[0]["state"] = "working"
            await hub.orca_poll()

    asyncio.run(go())
    assert fake.sent["c1"] == ["选推荐的", "第二个备份先别动"]  # said as is: the agent knows its own options


def test_a_number_without_a_pick_is_still_a_session_command(tmp_path):
    fake = FakeOrca(bots=("调度 Hub", "家务 Home"))
    fake.items = {"家务 Home": [_item()]}
    hub = _orca_hub(tmp_path, fake)[0]

    async def go():
        await hub.command("有什么要我决定的")
        n = await _say(hub, "新会话，跑一下测试")
        assert await _say(hub, f"{n}号，再跑一次") == n
        return n

    n = asyncio.run(go())
    assert fake.sent["new-1"] == ["跑一下测试", "再跑一次"] and n >= 1
    assert "bot-家务" not in fake.sent


def test_status_is_spoken_from_agent_list(tmp_path):
    fake = FakeOrca(bots=("调度 Hub", "家务 Home"))
    fake.chats = [{"orcaSessionId": "h", "kind": "chat", "state": "working", "title": "调度 Hub", "workspace": "调度 Hub"},
                  {"orcaSessionId": "l", "kind": "chat", "state": "done", "title": "家务 Home", "workspace": "家务 Home"}]
    hub, events, spoken, _ = _orca_hub(tmp_path, fake)
    assert asyncio.run(hub.command("现在都在干嘛")) is None
    assert spoken == ["1 个在干活：调度 Hub。其余 1 个空闲。"]
    assert next(e for e in events if e["type"] == "vibe_status")["text"] == spoken[0]
    assert not fake.sent


def test_airvibe_driver_has_no_orca_watch(tmp_path):
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), [].append, speak_fn=lambda *a: None)
    hub.start_watch()
    assert hub._watch is None and not hub.orca


def test_an_answer_is_followed_although_orca_still_lists_the_chat_as_waiting(tmp_path):
    """Seen with Orca 1.4: after an AskUserQuestion is answered with --now, ``agent list`` says "waiting" for
    another 20 s or more. The answer's turn must not end as "waits for you" on that; its reply is read back."""
    from airvibe.orca_driver import OrcaAgent, OrcaCli, OrcaTarget

    fake = FakeOrca()
    fake.chats = [{"orcaSessionId": "c1", "kind": "chat", "state": "waiting", "title": "x"}]
    cli = OrcaCli("orca.exe", runner=fake)
    waits = iter([{"status": "timed_out"}, {"status": "timed_out"}, {"status": "done", "outcome": "success"}])
    cli.wait = lambda request, timeout=0: next(waits)
    events = []
    agent = OrcaAgent(cli, events.append, target=OrcaTarget("chat", "x", "c1"))

    async def go():
        await agent.send("JWT", now=True)
        await agent._follow

    asyncio.run(go())
    done = next(e for e in events if e["type"] == "vibe_done")
    assert done["result"] == "已处理：JWT" and "needs_you" not in done and fake.now == ["c1"]


def test_a_new_question_after_an_answer_is_read_out(tmp_path):
    fake = FakeOrca(bots=("调度 Hub",))
    fake.chats = [{"orcaSessionId": "c1", "kind": "chat", "state": "working", "title": "迁移"}]
    hub, events, _, _ = _orca_hub(tmp_path, fake)
    hub.ANSWERED_S = 0  # past the grace time: the question decides

    async def go():
        await hub.orca_poll()
        fake.chats[0]["state"] = "blocked"
        fake.pending["c1"] = "删旧表吗？"
        await hub.orca_poll()
        await _say(hub, "先别删")
        await hub.orca_poll()  # still listed as blocked, no question pending: the same stop, not read out
        fake.pending["c1"] = "那要备份吗？"
        await hub.orca_poll()
        return [e["question"] for e in events if e["type"] == "vibe_ask"]

    assert asyncio.run(go()) == ["删旧表吗？", "那要备份吗？"]


def test_a_bot_home_chat_that_asks_keeps_the_bot_s_session_number(tmp_path):
    fake = FakeOrca(bots=("调度 Hub", "家务 Home"))
    fake.chats = [{"orcaSessionId": "bot-调度", "kind": "chat", "state": "done", "title": "调度 Hub", "workspace": "调度 Hub"}]
    hub, events, _, _ = _orca_hub(tmp_path, fake)

    async def go():
        await hub.orca_poll()
        fake.chats[0]["state"] = "waiting"
        fake.pending["bot-调度"] = "交给文档还是家务？"
        await hub.orca_poll()
        return await _say(hub, "家务")

    assert asyncio.run(go()) == 0  # the hub bot is session 0, also when it asks
    assert next(e for e in events if e["type"] == "vibe_ask")["agent"] == 0
    assert fake.sent["bot-调度"] == ["家务"] and fake.now == ["bot-调度"]
