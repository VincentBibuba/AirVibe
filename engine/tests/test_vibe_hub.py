import asyncio
import sys
from pathlib import Path

import pytest

from airvibe.vibe import VibeSettings
from airvibe.vibe_hub import (
    VibeHub,
    first_sentence,
    parse_ask,
    parse_command,
    parse_dispatch,
    parse_ui_command,
    show_dispatch,
    task_label,
    wake_gate,
)

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]


@pytest.mark.parametrize("text,want", [
    ("2号，跑一下测试", ("to", 2, "跑一下测试")),
    ("二号 帮我看看日志", ("to", 2, "帮我看看日志")),
    ("3番、テストを実行して", ("to", 3, "テストを実行して")),
    ("Number two, run the tests", ("to", 2, "run the tests")),
    ("session 4: check logs", ("to", 4, "check logs")),
    ("新开一个会话，修一下多语言识别", ("new", None, "修一下多语言识别")),
    ("新しいセッションを開いて、READMEを直して", ("new", None, "READMEを直して")),
    ("Open a new session and fix the docs", ("new", None, "and fix the docs")),
    ("帮我跑一下pytest", ("last", None, "帮我跑一下pytest")),
    ("2021年的日志在哪里", ("last", None, "2021年的日志在哪里")),
    # switching to a fresh session (the user's own wording that used to reach Claude Code instead)
    ("切换到新的会话", ("new", None, "")),
    ("换个新会话，看一下日志", ("new", None, "看一下日志")),
    ("开个新会话", ("new", None, "")),
    ("新会话 跑一下测试", ("new", None, "跑一下测试")),
    ("新しいセッションに切り替えて", ("new", None, "")),
    ("switch to a new session", ("new", None, "")),
    ("new chat: fix the build", ("new", None, "fix the build")),
    # as the speech model heard them on the real device (2026-12-11)
    ("新绘画只回答两个字，收到", ("new", None, "只回答两个字，收到")),
    ("新开一个会画，看一下日志", ("new", None, "看一下日志")),
    ("News session, answer with just one word", ("new", None, "answer with just one word")),
    ("新绘画工具的接口在哪", ("last", None, "新绘画工具的接口在哪")),
    ("新绘画的配色改一下", ("last", None, "新绘画的配色改一下")),
    ("news feed is broken", ("last", None, "news feed is broken")),
    # going to a given session
    ("切到2号", ("to", 2, "")),
    ("回到三号会话，继续", ("to", 3, "继续")),
    ("2番に切り替えて", ("to", 2, "")),
    ("switch to session 2 and rerun it", ("to", 2, "and rerun it")),
    # closing (giving up) a session
    ("放弃当前会话", ("close", None, "")),
    ("关掉2号", ("close", 2, "")),
    ("放弃当前会话，帮我修一下README", ("close", None, "帮我修一下README")),
    ("このセッションを閉じて", ("close", None, "")),
    ("close this session", ("close", None, "")),
    # ordinary sentences that must stay commands for the current session
    ("去2021年的日志里找一下", ("last", None, "去2021年的日志里找一下")),
    ("结束之后帮我跑测试", ("last", None, "结束之后帮我跑测试")),
    ("新功能的测试写了吗", ("last", None, "新功能的测试写了吗")),
])
def test_parse_command(text, want):
    assert parse_command(text) == want


@pytest.mark.parametrize("text", [
    "2番目の関数を直して", "2番めの引数を消して", "3番線の時刻表を出して", "2番地の表示を直して",
    "2号线的数据有问题", "二号线换成红色", "2号楼的地图加载不出来", "3号机的日志看一下", "1號樓的資料",
    "2号之前要上线", "5号下午发版",
    "切换到2号线的数据", "关掉2号楼的开关",
    "session 2's log is empty", "session 2 is stuck, look at it", "number one priority is the login page",
    "No one uses this function, delete it",
])
def test_a_number_inside_another_word_or_a_date_is_not_an_address(text):
    assert parse_command(text) == ("last", None, text)


@pytest.mark.parametrize("text,want", [
    ("2号线上环境看一下", ("to", 2, "线上环境看一下")),
    ("2番テストを回して", ("to", 2, "テストを回して")),
    ("2番、目次を直して", ("to", 2, "目次を直して")),
    ("2号，楼层数据改一下", ("to", 2, "楼层数据改一下")),
    ("切到2号线上环境看一下", ("to", 2, "线上环境看一下")),
    ("number two, is the build green", ("to", 2, "is the build green")),
    ("No. 2, run the tests", ("to", 2, "run the tests")),
    ("no 2 run the tests", ("to", 2, "run the tests")),
])
def test_an_address_before_such_a_word_still_counts(text, want):
    assert parse_command(text) == want


@pytest.mark.parametrize("text,want", [
    # digits, Chinese, Japanese, English words, up to 100
    ("10号，跑测试", ("to", 10, "跑测试")), ("十号，跑测试", ("to", 10, "跑测试")), ("十二號，跑測試", ("to", 12, "跑測試")),
    ("二十三号 看一下日志", ("to", 23, "看一下日志")), ("一百号，跑测试", ("to", 100, "跑测试")),
    ("12番、テストを回して", ("to", 12, "テストを回して")), ("十二番、テストを回して", ("to", 12, "テストを回して")),
    ("二番、テストを回して", ("to", 2, "テストを回して")), ("１２番、テストを回して", ("to", 12, "テストを回して")),
    ("タスク2、テストを回して", ("to", 2, "テストを回して")), ("タスク十二、テストを回して", ("to", 12, "テストを回して")),
    ("session 12, run the tests", ("to", 12, "run the tests")), ("number twelve run the tests", ("to", 12, "run the tests")),
    ("session twenty-three: run the tests", ("to", 23, "run the tests")),
    ("number twenty three, run the tests", ("to", 23, "run the tests")), ("No. 12, run it", ("to", 12, "run it")),
    ("session one hundred, run the tests", ("to", 100, "run the tests")),
    # "task N" before a pause or the end
    ("task two, run the tests", ("to", 2, "run the tests")), ("Task 2. Run the tests", ("to", 2, "Run the tests")),
    ("task 1: fix the login page", ("to", 1, "fix the login page")), ("Task twelve", ("to", 12, "")),
    ("task zero, check the logs", ("to", 0, "check the logs")),
    # as the speech engines write them (real engine, synthetic voices, 2026-12-16)
    ("Task1, run the tests.", ("to", 1, "run the tests.")), ("Task 3. Fix the login page.", ("to", 3, "Fix the login page.")),
    ("一番テストを実行して。", ("to", 1, "テストを実行して。")), ("一番 テスト を 実行 して。", ("to", 1, "テストを実行して。")),
    ("12 番 を 見せ て。", ("view", 12, "")), ("23 番 リドム を 直 して。", ("to", 23, "リドムを直して。")),
    # switch, view, close
    ("切到十二号", ("to", 12, "")), ("12番に切り替えて", ("to", 12, "")), ("タスク2に切り替えて", ("to", 2, "")),
    ("switch to session twelve and rerun it", ("to", 12, "and rerun it")), ("go to task two", ("to", 2, "")),
    ("switch to task 2, rerun it", ("to", 2, "rerun it")),
    ("查看十二号", ("view", 12, "")), ("看看23号的执行过程", ("view", 23, "")), ("12番を見せて", ("view", 12, "")),
    ("タスク2を見せて", ("view", 2, "")), ("show session twelve", ("view", 12, "")), ("show me task two", ("view", 2, "")),
    ("关掉十二号", ("close", 12, "")), ("2番を閉じて", ("close", 2, "")), ("12番のセッションを閉じて", ("close", 12, "")),
    ("タスク2を終了して", ("close", 2, "")), ("close session twelve", ("close", 12, "")), ("close task two", ("close", 2, "")),
    ("close number 12", ("close", 12, "")),
])
def test_numbers_up_to_a_hundred_and_task_n(text, want):
    assert parse_command(text, known={0, 1, 2, 10, 12, 23, 100}) == want


@pytest.mark.parametrize("text", [
    # ten and up: only a session there is
    "12号之前上线", "13号，跑测试", "十三号上线", "13番、テストを回して", "session 13 of the log", "task 13, run it",
    "切到13号", "关掉13号", "close session 13", "查看13号", "switch to session thirteen",
    # above 100, or no number
    "101号，跑测试", "一百二十号，跑测试", "关掉一百二十号", "一二号，跑测试", "number one hundred and one, run it",
    "session one hundred one, run it", "number two hundred, run it", "session 1000, run it",
    # "task N" inside a sentence
    "task 2 is broken", "task two needs a test", "Task 2.5 is next", "close task 2 in the tracker", "go to task 2 and fix it",
    "タスク2のバグを直して", "タスク2を直して", "tasks 1, 2 and 3 are done",
    # "the most" / "the first"; versions and branches
    "一番簡単な方法で直して", "一番上を直して", "一番シンプルなコードを残して", "一番ログを吐いているプロセスを止めて",
    "2 番 目 の 関数 を 直 して。", "タスクにテストを実行して。", "一番目の関数を直して", "十二番目の項目を消して", "切换到3.12", "切换到2分支",
])
def test_not_a_session_number(text):
    assert parse_command(text, known={0, 1, 2, 10, 12, 23, 100}) == ("last", None, text)


async def test_ten_sessions_and_more_take_commands_by_number(tmp_path, monkeypatch):
    from airvibe.vibe import VibeAgent

    sent, events = [], []

    async def fake_send(self, text, images=None):
        sent.append(text)

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, lang="en", exe=FAKE)
    for i in range(1, 101):
        assert await hub.command(f"new session, job {i}") == i
    assert await hub.command("session twelve, run the tests") == 12 and sent[-1] == "run the tests"
    assert await hub.command("new session, one more") is None  # full: said, not sent
    assert "100 sessions" in events[-1]["text"] and sent[-1] == "run the tests"
    await hub.command("close task 40")
    assert await hub.command("new session, one more") == 40  # the free number
    assert await hub.command("task 40, again") == 40 and sent[-1] == "again"
    assert wake_gate("40号，跑一下测试", ["Claude"], known=hub.known) == "40号，跑一下测试"
    assert wake_gate("40号，跑一下测试", ["Claude"]) is None
    await hub.close()


@pytest.mark.parametrize(("reply", "asked"), [
    # the line seen on the overlay in the test on the real devices, 2026-12-24
    ("好了。\n[ask] `sob` 应实现什么功能？ | 两数相减（`sob(a, b)`） | 其他，请说明**",
     ("sob 应实现什么功能？", ["两数相减（sob(a, b)）", "其他，请说明"])),
    ("**[ask] Which one? | the first | the second**", ("Which one?", ["the first", "the second"])),
    ("**[ask]** Delete **all** of `*.py`? | *.py only | delete <id>", ("Delete all of *.py?", ["*.py only", "delete <id>"])),
    ("I would [ask] nothing | here", None),
    # an address and a file pattern are what is asked about
    ("[ask] 要把 https://staging.example.com/login的回调改成新的吗？ | 改 | 不改",
     ("要把 https://staging.example.com/login的回调改成新的吗？", ["改", "不改"])),
    ("[ask] Which registry? | https://registry.npmjs.org | the [mirror](http://10.0.0.2)",
     ("Which registry?", ["https://registry.npmjs.org", "the mirror"])),
    ("[ask] 可以删除 `logs/*.log` 和 `tmp/*` 吗？ | 删 | 不删", ("可以删除 logs/*.log 和 tmp/* 吗？", ["删", "不删"])),
    ("[ask] Delete build/*.map and dist/*? | `**/*.ts` | `src/**`", ("Delete build/*.map and dist/*?", ["**/*.ts", "src/**"])),
    ("[ask] Delete **build/** and **dist**? | **.env** | **src/**", ("Delete build/ and dist?", [".env", "src/"])),  # a folder in bold
    ("[ask] Delete **/node_modules and dist/**? | yes | no", ("Delete **/node_modules and dist/**?", ["yes", "no"])),  # two patterns
    ("[ask] Is **src/**/*.ts** right?", ("Is src/**/*.ts right?", [])),
    ("[ask] Use **npm**/yarn or **pnpm**/**bun** for this? | **on**/off | no", ("Use npm/yarn or pnpm/bun for this?", ["on/off", "no"])),
    ("[ask] Merge **main**/dev into **release** now?", ("Merge main/dev into release now?", [])),
    ("[ask] Delete src/**, test/** and **/tmp/**?", ("Delete src/**, test/** and **/tmp/**?", [])),
])
def test_a_question_is_shown_without_markdown(reply, asked):
    assert parse_ask(reply) == asked


@pytest.mark.parametrize("reply, spoken", [
    ("[ask] webhook 发到 https://a.example.com/x，还是发到 https://b.example.com？ | 第一个 | 第二个",
     "1号在问：webhook 发到 a.example.com，还是发到 b.example.com？（第一个 / 第二个）。"),
    ("[ask] Which registry? | https://registry.npmjs.org | the mirror", "1号在问：Which registry?（registry.npmjs.org / the mirror）。"),
])
async def test_a_question_about_an_address_is_read_with_its_site(tmp_path, reply, spoken):
    from airvibe.talk import speakable

    read = []
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), lambda e: None, lang="zh", exe=FAKE,
                  speak_fn=lambda text, lang: read.append(speakable(text)))
    hub.talk.announce = True
    hub._agent(1).last_result = reply
    hub._on_event(1, {"type": "vibe_done", "result": reply, "ok": True})
    assert read[-1] == spoken
    await hub.close()


def test_first_sentence():
    assert first_sentence("测试全部通过了。另外我还改了 README。") == "测试全部通过了。"
    assert first_sentence("All 56 tests pass. I also updated the docs.") == "All 56 tests pass."


@pytest.mark.parametrize("reply, line", [
    ("I added `delete <id>` to `notes.py`: it archives the note.", "I added delete <id> to notes.py: it archives the note."),
    ("给 `notes.py` 加了 `delete <编号>` 命令，**测试通过**了。别的没动。", "给 notes.py 加了 delete <编号> 命令，测试通过了。"),
    ("`a -> b`, `f(x)`, `items[0]`, #2, C# and `2 * 3 * 4` in `*.py` stay.", "a -> b, f(x), items[0], #2, C# and 2 * 3 * 4 in *.py stay."),
    ("> **Done**: see [the notes](docs/notes.md) and https://example.com/x now", "Done: see the notes and now"),
    ("## Result\n- *all* good", "Result\nall good"),
    ("已部署到 https://a.example.com/x，测试通过。别的没动。", "已部署到 ，测试通过。"),
    ("**`a.py`** and `**/*.ts` pass.", "a.py and **/*.ts pass."),
    ("Updated **.env** and **/etc/hosts**.", "Updated .env and /etc/hosts."),
])
def test_the_short_line_loses_only_markdowns_marks(reply, line):
    """The demo of 2026-12-24: the row said "delete <id to notes.py", the reply "delete <id> to notes.py"."""
    assert first_sentence(reply, 140) == line


async def test_two_sessions_are_routed_and_digests_spoken(tmp_path):
    events, spoken = [], []
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, lang="zh", exe=FAKE,
                  speak_fn=lambda text, lang: spoken.append(text))
    hub.talk.announce = True  # 播报 on: the digests are read
    assert await hub.command("帮我加一个测试") == 1
    assert await hub.command("新开一个会话，改一下文档") == 2
    assert await hub.command("1号，再跑一次") == 1
    for _ in range(300):
        if sum(e["type"] == "vibe_done" for e in events) >= 3:
            break
        await asyncio.sleep(0.02)
    await hub.close()
    done = [e for e in events if e["type"] == "vibe_done"]
    assert sorted(e["agent"] for e in done) == [1, 1, 2]
    assert any(e["agent"] == 2 and e["result"] == "Done: 改一下文档" for e in done)
    assert spoken and all(s.startswith(("1号完成了", "2号完成了")) for s in spoken)
    board = [e for e in events if e["type"] == "vibe_board"][-1]
    assert {a["agent"] for a in board["agents"]} == {1, 2} and board["current"] == 1
    # each session keeps a short label of its task; a bare follow-up ("再跑一次") does not replace it
    assert {a["agent"]: a["task"] for a in board["agents"]} == {1: "帮我加一个测试", 2: "改一下文档"}
    # when each finished: the overlay lists only the most recently finished sessions (overlay_done_max)
    assert all(a["ended"] > 0 for a in board["agents"])


async def test_screenshots_wait_for_the_next_command(tmp_path):
    events = []
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, exe=FAKE)
    hub.add_shot(b"\xff\xd8one")
    hub.add_shot(b"\xff\xd8two")
    assert [e["count"] for e in events if e["type"] == "vibe_shots"] == [1, 2]
    # an overlay command or a bare switch does not take them
    assert await hub.command("缩小浮窗") is None
    assert await hub.command("切到2号") == 2
    assert len(hub.shots) == 2
    assert await hub.command("1号，这个报错怎么回事") == 1
    assert hub.shots == []
    # the next command goes without them
    await hub.command("再看一下日志")
    for _ in range(300):
        if sum(e["type"] == "vibe_done" for e in events) >= 2:
            break
        await asyncio.sleep(0.02)
    await hub.close()
    done = [e["result"] for e in events if e["type"] == "vibe_done"]
    assert done == ["Done: 这个报错怎么回事 [images: 2]", "Done: 再看一下日志"]
    users = [e for e in events if e["type"] == "vibe_user"]
    assert users[0]["images"] == 2 and "images" not in users[1]
    assert [e["count"] for e in events if e["type"] == "vibe_shots"][-1] == 0


def test_screenshots_keep_the_newest_few(tmp_path):
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), lambda ev: None, exe=FAKE)
    for i in range(VibeHub.MAX_SHOTS + 2):
        hub.add_shot(bytes([i]))
    assert hub.shots == [bytes([i]) for i in range(2, VibeHub.MAX_SHOTS + 2)]
    hub.clear_shots()
    assert hub.shots == []


def test_task_label():
    assert task_label("然后增加一个词典。很多词都是语音识别有问题。") == "增加一个词典"
    assert task_label("帮我弄一下Grafana的监控面板，那边好像有更新") == "帮我弄一下Grafana的监控面板，那边好像有更新"[:24] + "…"
    assert task_label("Fix the build! Then run tests.") == "Fix the build"
    assert task_label("  好了，继续。 ") == "继续"  # too short to replace a session's label


def test_parallel_sessions_get_their_own_worktree_in_a_git_repo(tmp_path):
    (tmp_path / ".git").mkdir()
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), lambda ev: None, exe=FAKE)
    assert hub._agent(1).worktree == ""
    assert hub._agent(2).worktree == "vibe-2"
    assert hub.status[2]["worktree"] == "vibe-2"
    plain = VibeHub(VibeSettings(workdir=str(tmp_path / "x"), worktrees=False), lambda ev: None, exe=FAKE)
    assert plain._agent(2).worktree == ""


def test_no_worktree_outside_git(tmp_path):
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), lambda ev: None, exe=FAKE)
    assert hub._agent(2).worktree == ""


@pytest.mark.parametrize("text, want", [
    ("Claude，跑一下测试", "跑一下测试"),
    ("hey Claude, run the tests", "run the tests"),
    ("クロード、READMEを直して", "READMEを直して"),
    ("嘿 克劳德 看一下日志", "看一下日志"),
    ("2号，跑一下测试", "2号，跑一下测试"),        # a session address needs no wake word
    ("new session fix the build", "new session fix the build"),
    ("左边有人，小心", None),                      # talking to teammates
    ("Cloudflare is down again", None),            # not the wake word "Cloud"
    ("我想让 Claude 跑一下测试", "我想让跑一下测试"),     # wake word in the middle
    ("帮我看一下日志，克劳德", "帮我看一下日志"),          # ... or at the end
    ("then ask Claude to run the tests", "then ask to run the tests"),
    ("Claude", ""),                                 # only the wake word: wake up and wait
    ("克劳德。", ""),
    ("the cloud bill went up", None),               # "Cloud" counts only at the start
])
def test_wake_gate(text, want):
    from airvibe.vibe import DEFAULT_WAKE_WORDS

    assert wake_gate(text, DEFAULT_WAKE_WORDS) == want


def test_wake_gate_follow_up_and_disabled():
    assert wake_gate("再跑一次", ["Claude"], recent=True) == "再跑一次"
    assert wake_gate("再跑一次", []) == "再跑一次"


async def test_give_up_a_session_open_a_new_one_and_go_back(tmp_path):
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), lambda ev: None, exe=FAKE)
    hub._agent(1)
    hub._agent(2)
    hub.current = 2
    await hub.command("放弃当前会话")
    assert sorted(hub.agents) == [1] and hub.current == 1
    await hub.command("切换到新的会话")
    assert sorted(hub.agents) == [1, 2] and hub.current == 2
    await hub.command("切到1号")
    assert hub.current == 1
    await hub.close()


async def test_give_up_and_hand_the_rest_to_a_fresh_session(tmp_path, monkeypatch):
    from airvibe.vibe import VibeAgent

    sent = []

    async def fake_send(self, text, images=None):
        sent.append((self.worktree, text))

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), lambda ev: None, exe=FAKE)
    await hub.command("看一下日志")  # session 1 is in use
    await hub.command("放弃当前会话，帮我修一下README")
    assert sorted(hub.agents) == [1] and hub.current == 1  # a fresh session 1
    assert sent[-1][1] == "帮我修一下README"
    await hub.close()


@pytest.mark.parametrize("text,want", [
    ("切换vibe模式", {"ui": "mode", "mode": "vibe"}),
    ("切换外部模式。", {"ui": "mode", "mode": "vibe"}),  # how "vibe" is often heard
    ("switch to vibe mode", {"ui": "mode", "mode": "vibe"}),
    ("缩小浮窗", {"ui": "mini"}),
    ("简单化浮窗", {"ui": "mini"}),
    ("把浮窗缩小一下", {"ui": "mini"}),
    ("缩小", {"ui": "mini"}),
    ("minimize the overlay", {"ui": "mini"}),
    ("展开浮窗", {"ui": "expand"}),
    ("恢复浮窗", {"ui": "expand"}),
    ("隐藏浮窗", {"ui": "hide"}),
    ("显示浮窗", {"ui": "show"}),
])
def test_parse_ui_command(text, want):
    assert parse_ui_command(text) == want


@pytest.mark.parametrize("text", [
    "简化一下",              # "simplify it": code work
    "还原一下",              # "revert it"
    "缩小这张图片",
    "2号，缩小浮窗的代码写好了吗",
    "Compact一下。",
])
def test_ui_command_leaves_other_commands_alone(text):
    assert parse_ui_command(text) is None


async def test_overlay_command_does_not_reach_a_session(tmp_path):
    events = []
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, exe=FAKE)
    assert await hub.command("切换vibe模式") is None
    assert not hub.agents
    assert events[0] == {"type": "vibe_ui", "text": "切换vibe模式", "ui": "mode", "mode": "vibe"}
    await hub.close()


# ---- session 0, the orchestrator ----

@pytest.mark.parametrize("text,want", [
    ("查看1号", ("view", 1, "")),
    ("进入1号查看", ("view", 1, "")),
    ("看看2号的执行过程", ("view", 2, "")),
    ("查看一号的具体推理过程。", ("view", 1, "")),
    ("看一下2号在干什么", ("view", 2, "")),
    ("进入二号会话", ("view", 2, "")),
    ("回到主控", ("view", 0, "")),
    ("查看0号", ("view", 0, "")),
    ("1番を見せて", ("view", 1, "")),
    ("show session 2", ("view", 2, "")),
    ("零号，你自己跑一下测试", ("to", 0, "你自己跑一下测试")),
    ("0号，看一下日志", ("to", 0, "看一下日志")),
    # a command that mentions a session stays a command
    ("看一下1号的报错", ("last", None, "看一下1号的报错")),
    ("查看1号改的代码有没有问题", ("last", None, "查看1号改的代码有没有问题")),
])
def test_parse_view_and_session_zero(text, want):
    assert parse_command(text) == want


def test_dispatch_blocks():
    reply = '好的。\n<dispatch to="1">改 README 的安装步骤</dispatch>\n<dispatch to="2">\n补测试\n</dispatch>'
    assert parse_dispatch(reply) == [(1, "改 README 的安装步骤"), (2, "补测试")]
    assert show_dispatch(reply) == "好的。\n→ **1号**：改 README 的安装步骤\n→ **2号**：补测试"
    # while streaming: an unfinished block already reads as an assignment, a half tag is hidden
    assert show_dispatch('好的。<dispatch to="1">改 READ') == "好的。→ **1号**：改 READ"
    assert show_dispatch("好的。<disp") == "好的。"
    assert parse_dispatch('<dispatch to="1">改 READ') == []


async def test_orchestrator_hands_out_work_and_gets_reports(tmp_path):
    events = []
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), events.append, exe=FAKE)
    # the fake Claude Code echoes the message, so session 0 "replies" with these dispatch blocks
    cmd = '修两个地方 <dispatch to="1">改一下文档</dispatch><dispatch to="2">补一个测试</dispatch>'
    assert await hub.command(cmd) == 0

    def settled():
        done = [e for e in events if e["type"] == "vibe_done"]
        reports = [e for e in events if e["type"] == "vibe_user" and e["agent"] == 0 and e["text"].startswith("[report")]
        got = sum(e["text"].count("[report from") for e in reports)
        return got >= 2 and sum(e["agent"] == 0 for e in done) >= 1 + len(reports) and not hub.busy

    for _ in range(500):
        if settled():
            break
        await asyncio.sleep(0.02)
    await hub.close()
    done = [e for e in events if e["type"] == "vibe_done"]
    assert {e["result"] for e in done if e["agent"] in (1, 2)} == {"Done: 改一下文档", "Done: 补一个测试"}
    first = next(e for e in done if e["agent"] == 0)
    assert "<dispatch" not in first["result"] and "→ **1号**：改一下文档" in first["result"]
    assert "[status] #1 idle; next new session: #2\n" in first["result"]  # session 0 is told what the workers are doing
    reports = " ".join(e["text"] for e in events if e["type"] == "vibe_user" and e["agent"] == 0)
    assert "[report from #1] (done) task: 改一下文档" in reports and "[report from #2] (done)" in reports
    # the user stays on session 0 all along; the workers show on the board
    boards = [e for e in events if e["type"] == "vibe_board"]
    assert all(b["current"] == 0 for b in boards) and {a["agent"] for a in boards[-1]["agents"]} == {0, 1, 2}
    assert all(a["queued"] == 0 and a["assigned"] == 0 for a in boards[-1]["agents"])  # nothing left over
    # the console draws the hand-offs: who got which task, and who reported back
    dispatches = [(e["from"], e["to"], e["task"], e["queued"]) for e in events if e["type"] == "vibe_dispatch"]
    assert dispatches == [(0, 1, "改一下文档", False), (0, 2, "补一个测试", False)]
    assert sorted((e["from"], e["ok"]) for e in events if e["type"] == "vibe_report") == [(1, True), (2, True)]


async def test_view_changes_only_what_the_overlay_shows(tmp_path, monkeypatch):
    from airvibe.vibe import VibeAgent

    sent = []

    async def fake_send(self, text, images=None):
        sent.append((self.worktree, self.wrap(text) if self.wrap else text))

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), lambda ev: None, exe=FAKE)
    assert hub.current == 0
    assert await hub.command("进入1号查看") == 1 and hub.current == 1 and not sent
    assert await hub.command("切到2号") == 2 and hub.current == 2 and not sent
    # a command without a session goes to the orchestrator and the overlay follows it
    assert await hub.command("再跑一次测试") == 0 and hub.current == 0
    assert sent[-1][1].endswith("\n再跑一次测试") and "[do it yourself]" not in sent[-1][1]
    # naming session 0 (or saying "do it yourself") makes it do the work itself
    assert await hub.command("0号，看一下日志") == 0
    assert "[do it yourself]" in sent[-1][1] and sent[-1][1].endswith("0号，看一下日志")
    await hub.command("这个你自己来改")
    assert "[do it yourself]" in sent[-1][1]
    # addressing a worker still goes straight to it
    assert await hub.command("2号，跑一下lint") == 2
    assert sent[-1][1] == "跑一下lint"
    await hub.close()


async def test_a_busy_worker_queues_the_next_task(tmp_path, monkeypatch):
    from airvibe.vibe import VibeAgent

    sent = []

    async def fake_send(self, text, images=None):
        self.busy = True
        sent.append(text)

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), lambda ev: None, exe=FAKE)
    hub.REPORT_WAIT_S = 0
    hub.assign(1, "第一件")
    hub.assign(1, "第二件")
    await asyncio.sleep(0.05)
    assert sent == ["第一件"] and hub.queued[1] == ["第二件"]
    hub.agents[1].busy = False
    hub.agents[1].last_result = "第一件做完了"
    hub._on_event(1, {"type": "vibe_done", "result": "第一件做完了", "ok": True})
    await asyncio.sleep(0.05)
    assert len(sent) == 3 and "第二件" in sent[1:]  # the next task starts, and the result goes to session 0
    report = next(s for s in sent[1:] if s != "第二件")
    assert "[report from #1] (done) task: 第一件" in report and "第一件做完了" in report
    await hub.close()


async def test_dispatch_survives_a_second_reply_from_a_stop_hook(tmp_path, monkeypatch):
    from airvibe.vibe import VibeAgent

    sent = []

    async def fake_send(self, text, images=None):
        self.busy = True
        sent.append((self.worktree, text))

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    events = []
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), events.append, exe=FAKE)
    orch = hub._agent(0)
    # the blocks came in the first reply; a Stop hook asked for more and the final reply has none
    orch.turn_text = 'OK\n<dispatch to="1">count files A</dispatch>\n<dispatch to="2">count files B</dispatch>\nsent out\n'
    orch.last_result = "sent out"
    hub._on_event(0, {"type": "vibe_done", "result": "sent out", "ok": True})
    await asyncio.sleep(0.05)
    assert sorted(t for _, t in sent) == ["count files A", "count files B"]
    shown = next(e for e in events if e["type"] == "vibe_done")["result"]
    assert shown.startswith("sent out") and "→ **1号**：count files A" in shown and "→ **2号**：count files B" in shown
    await hub.close()


async def test_subscription_limits_and_tokens_are_reported(tmp_path):
    events = []
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, exe=FAKE)
    await hub.command("run the tests")
    for _ in range(300):
        if any(e["type"] == "vibe_done" for e in events):
            break
        await asyncio.sleep(0.02)
    await hub.close()
    assert next(e for e in events if e["type"] == "vibe_session")["billing"] == "subscription"
    limits = next(e for e in events if e["type"] == "vibe_limits")
    assert limits["windows"]["seven_day"]["utilization"] == 0.89 and limits["windows"]["five_hour"]["resets_at"] == 1796209200
    assert limits["agent"] == 1
    assert next(e for e in events if e["type"] == "vibe_done")["tokens"] == 135


async def test_near_the_usage_limit_one_worker_then_nothing_new(tmp_path, monkeypatch):
    from airvibe.vibe import VibeAgent

    sent, events = [], []

    async def fake_send(self, text, images=None):
        self.busy = True
        sent.append((self.worktree, text))

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), events.append, exe=FAKE)
    hub._on_event(0, {"type": "vibe_limits", "windows": {"five_hour": {"utilization": 0.2}, "seven_day": {"utilization": 0.92}}})
    assert "[budget] plan usage seven-day at 92%" in hub._orch_message("做两件事")
    hub.assign(1, "第一件")
    await asyncio.sleep(0.05)
    hub.assign(2, "第二件")  # tight: waits behind 1 instead of running in parallel
    await asyncio.sleep(0.05)
    assert [t for _, t in sent] == ["第一件"] and hub.queued.get(1) == ["第二件"] and not hub.queued.get(2)
    hub._on_event(0, {"type": "vibe_limits", "windows": {"seven_day": {"utilization": 0.985}}})
    assert "do not dispatch anything new" in hub._orch_message("再做一件")
    hub.assign(2, "第三件")
    await asyncio.sleep(0.05)
    assert [t for _, t in sent] == ["第一件"] and "第三件" not in str(hub.queued)
    assert any(e["type"] == "vibe_error" and "暂停派新活" in e["error"] for e in events)
    await hub.close()


async def test_a_worker_question_reaches_the_user_and_holds_the_report(tmp_path, monkeypatch):
    from airvibe.vibe import VibeAgent

    sent, events, msgs = [], [], []

    async def fake_send(self, text, images=None):
        self.busy = True
        sent.append(text)

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), events.append, exe=FAKE, notify=lambda t: msgs.append(t) or True)
    hub.REPORT_WAIT_S = 0
    hub.assign(1, "给设置页加导出")
    await asyncio.sleep(0.05)
    w = hub.agents[1]
    assert "[ask]" in w.system_prompt and "1号" in w.system_prompt
    w.busy, w.last_result = False, "导出按钮做好了。\n[ask] 导出成 CSV 还是 Excel？ | CSV | Excel"
    hub._on_event(1, {"type": "vibe_done", "result": w.last_result, "ok": True})
    ask = next(e for e in events if e["type"] == "vibe_ask")
    assert ask["question"] == "导出成 CSV 还是 Excel？" and ask["options"] == ["CSV", "Excel"] and ask["agent"] == 1
    assert msgs == ["AirVibe · 1号在问：导出成 CSV 还是 Excel？（CSV / Excel）"]  # to the phone, once
    assert not hub.reports and hub.assigned[1] == ["给设置页加导出"]  # not reported as done
    assert hub.status[1]["asking"]
    # the user answers "1号，CSV": the worker carries on, and its next result is the report
    await hub.command("1号，CSV")
    assert sent[-1] == "CSV" and "asking" not in hub.status[1]
    w.busy, w.last_result = False, "改成 CSV 导出了，测试通过。"
    hub._on_event(1, {"type": "vibe_done", "result": w.last_result, "ok": True})
    await asyncio.sleep(0.05)
    assert any("[report from #1] (done)" in s for s in sent)
    await hub.close()


async def test_a_question_of_session_0_reaches_the_user_like_a_session_s(tmp_path, monkeypatch):
    """Session 0 on Claude Code asked before it handed the work out: the overlay said "done" and showed no notice."""
    from airvibe.vibe import VibeAgent

    sent, events = [], []

    async def fake_send(self, text, images=None):
        self.busy = True
        sent.append(text)

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), events.append, exe=FAKE, lang="en")
    hub.REPORT_WAIT_S = 0
    zero = hub._agent(0)
    assert "[ask]" in zero.system_prompt
    zero.last_result = ('<dispatch to="1">Fix the date test</dispatch>\n'
                        "[ask] What happens to a deleted note? | Remove it | Keep it in a trash")
    hub._on_event(0, {"type": "vibe_done", "result": zero.last_result, "ok": True})
    ask = next(e for e in events if e["type"] == "vibe_ask")
    assert ask["agent"] == 0 and ask["options"] == ["Remove it", "Keep it in a trash"]
    assert hub.status[0]["asking"] and hub.waiting.keys == ["agent:0"]
    await asyncio.sleep(0.05)
    assert sent == ["Fix the date test"]  # what does not depend on the answer goes on
    # a session's report meanwhile does not answer it
    hub.agents[1].busy, hub.agents[1].last_result = False, "Fixed."
    hub._on_event(1, {"type": "vibe_done", "result": "Fixed.", "ok": True})
    await asyncio.sleep(0.05)
    hub._on_event(0, {"type": "vibe_user", "text": sent[-1]})
    zero.busy, zero.last_result = False, "Session 1 fixed the date test."
    hub._on_event(0, {"type": "vibe_done", "result": zero.last_result, "ok": True})
    assert hub.status[0]["asking"] and hub.waiting.keys == ["agent:0"]
    # an answer that names no session is session 0's
    assert await hub.command("The second option.") == 0
    hub._on_event(0, {"type": "vibe_user", "text": "The second option."})
    assert "asking" not in hub.status[0] and not hub.waiting.keys
    # what permissions refused session 0 on Claude Code stays its own affair
    zero.busy, zero.last_result = False, "Session 1 does it."
    hub._on_event(0, {"type": "vibe_done", "result": zero.last_result, "ok": True, "denied": ["Bash: rm x"]})
    assert len([e for e in events if e["type"] == "vibe_ask"]) == 1
    await hub.close()


async def test_an_answer_that_names_no_session_goes_in_through_session_0(tmp_path, monkeypatch):
    """Session 0 passed "the third option" on to the session that asked, where it waited behind the question for ever."""
    from airvibe.vibe import VibeAgent

    sent, events = [], []

    async def fake_send(self, text, images=None):
        self.busy = True
        sent.append(text)
        self.emit({"type": "vibe_user", "text": text})

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), events.append, exe=FAKE, lang="en")
    hub.REPORT_WAIT_S = 0

    def ends(n: int, text: str) -> None:
        hub._agent(n).busy, hub._agent(n).last_result = False, text
        hub._on_event(n, {"type": "vibe_done", "result": text, "ok": True})

    hub.assign(1, "Add a delete command")
    await asyncio.sleep(0.05)
    ends(1, "[ask] What happens to a deleted note? | Remove it | Trash | Archive")
    assert await hub.command("The third option.") == 0
    ends(0, '<dispatch to="1" answer>The third option.</dispatch>')
    await asyncio.sleep(0.05)
    assert sent[-1] == "The third option." and not hub.queued.get(1)
    assert "asking" not in hub.status[1] and not hub.waiting.keys
    assert hub.status[1]["task"] == "Add a delete command"  # the row keeps its name
    done = [e for e in events if e["type"] == "vibe_done" and e["agent"] == 0][-1]
    assert done["result"] == "→ **#1**: The third option."
    ends(1, "Done, notes are archived.")  # the task it had is reported once
    await asyncio.sleep(0.05)
    assert [e["task"] for e in events if e["type"] == "vibe_report"] == ["Add a delete command"]
    # a new task for a session that waits still waits for the answer; one marked so for a session that asked nothing starts
    ends(0, "Session 1 is done.")
    hub.assign(2, "Rename the app")
    await asyncio.sleep(0.05)
    ends(2, "[ask] Which name? | Notes | Memo")
    ends(0, '<dispatch to="2">Write the README</dispatch><dispatch to="3" answer="yes">Fix the tests</dispatch>')
    await asyncio.sleep(0.05)
    assert hub.queued[2] == ["Write the README"] and sent[-1] == "Fix the tests" and hub.assigned[3] == ["Fix the tests"]
    # said with the number it keeps the name too; a long one is a new task
    await hub.command("task two, the second one, please")
    assert hub.status[2]["task"] == "Rename the app"
    await hub.close()


@pytest.mark.parametrize("task_first", [True, False])
async def test_the_answer_reaches_the_question_though_a_new_task_stands_before_it(tmp_path, monkeypatch, task_first):
    """The task went in as the answer, and the answer waited behind the question as a new task."""
    from airvibe.vibe import VibeAgent

    sent = []

    async def fake_send(self, text, images=None):
        self.busy = True
        sent.append((self is hub.agents.get(1), text))
        self.emit({"type": "vibe_user", "text": text})

    monkeypatch.setattr(VibeAgent, "send", fake_send)
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), lambda e: None, exe=FAKE, lang="zh")

    def ends(n: int, text: str) -> None:
        hub._agent(n).busy, hub._agent(n).last_result = False, text
        hub._on_event(n, {"type": "vibe_done", "result": text, "ok": True})

    hub.assign(1, "给设置页加导出")
    await asyncio.sleep(0.05)
    ends(1, "[ask] 导出成 CSV 还是 Excel？ | CSV | Excel")
    await hub.command("README 也写一下，导出用 Excel")
    order = []
    monkeypatch.setattr(hub, "assign", lambda n, task, assign=hub.assign: (order.append(hub.status[1].get("asking")), assign(n, task)))
    blocks = ['<dispatch to="1">写 README，说明导出功能</dispatch>', '<dispatch to="1" answer>用 Excel</dispatch>']
    ends(0, "\n".join(blocks if task_first else reversed(blocks)))
    await asyncio.sleep(0.05)
    assert sent[-1] == (True, "用 Excel")
    assert hub.queued[1] == ["写 README，说明导出功能"]
    assert order == [None]  # the question is answered before the task goes in, which may move the session to another agent
    await hub.close()


async def test_permission_stops_are_told_but_the_task_still_reports(tmp_path):
    events = []
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, exe=FAKE)
    hub._agent(1)
    hub._on_event(1, {"type": "vibe_done", "result": "没能删掉旧文件。", "ok": True, "denied": ["Bash: rm -rf build"]})
    ask = next(e for e in events if e["type"] == "vibe_ask")
    assert ask["kind"] == "permission" and "rm -rf build" in ask["text"]
    assert "asking" not in hub.status[1]
    await hub.close()


def test_summary_for_a_phone_chat(tmp_path):
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), lambda ev: None, exe=FAKE)
    hub._agent(0)
    hub._agent(1)
    hub._agent(2)
    hub.status[0].update(state="idle", task="修 README 和补测试", summary="1号改完了，2号在问问题。", ok=True)
    hub.status[1].update(state="working", task="补导出测试", tool="Bash: pytest -q")
    hub.status[2].update(state="idle", task="给设置页加导出", asking="导出成 CSV 还是 Excel？")
    hub.queued[1] = ["下一件"]
    hub.usage = {"seven_day": 0.92, "five_hour": 0.16}
    text = hub.summary()
    assert text.splitlines() == [
        "0号 主控：空闲 · 修 README 和补测试 · 1号改完了，2号在问问题。",
        "1号：执行中 · 补导出测试 · › Bash: pytest -q · 排队 1",
        "2号：等你回答：导出成 CSV 还是 Excel？ · 给设置页加导出",
        "额度：5h 16% · 7d 92%",
    ]


def test_usage_warning_is_said_once_and_limits_can_be_off(tmp_path):
    events, msgs = [], []
    hub = VibeHub(VibeSettings(workdir=str(tmp_path), budget_tight=0, budget_stop=0), events.append, exe=FAKE,
                  notify=lambda t: msgs.append(t) or True)
    for u in (0.85, 0.91, 0.95):
        hub._on_event(0, {"type": "vibe_limits", "windows": {"seven_day": {"utilization": u}}})
    warns = [e for e in events if e["type"] == "vibe_budget"]
    assert len(warns) == 1 and warns[0]["pct"] == 0.91 and msgs == ["AirVibe · " + warns[0]["text"]]
    assert "[budget]" not in hub._orch_message("x")  # warn only: nothing held back
    hub._on_event(0, {"type": "vibe_limits", "windows": {"seven_day": {"utilization": 0.10}}})  # reset next week
    hub._on_event(0, {"type": "vibe_limits", "windows": {"seven_day": {"utilization": 0.92}}})
    assert len([e for e in events if e["type"] == "vibe_budget"]) == 2


async def test_without_a_project_folder_the_agent_works_in_documents_and_is_told_once(tmp_path, monkeypatch):
    """with no folder chosen the agent worked in the folder the engine started in (the installed app's
    folder from the Start menu). It works in <Documents>/<app name> now, and the first command says so."""
    import os

    from airvibe import vibe
    from airvibe.config import APP_DIR

    monkeypatch.setattr(vibe, "_documents", lambda: tmp_path / "Documents")
    monkeypatch.chdir(tmp_path)  # where the engine "started"
    events = []
    hub = VibeHub(VibeSettings(orchestrator=False), events.append, lang="zh", exe=FAKE)
    await hub.command("新建一个文件 hello.txt")
    await hub.command("再跑一次")
    for _ in range(300):
        if sum(e["type"] == "vibe_done" for e in events) >= 2:
            break
        await asyncio.sleep(0.02)
    await hub.close()
    folder = tmp_path / "Documents" / APP_DIR
    assert folder.is_dir() and hub.settings.cwd == str(folder) != os.getcwd()
    notes = [e for e in events if e["type"] == "vibe_talk_notice"]
    assert len(notes) == 1 and notes[0]["code"] == "workdir" and str(folder) in notes[0]["text"]
    assert notes[0]["text"].startswith("还没选项目文件夹")


async def test_a_chosen_project_folder_is_used_without_a_note(tmp_path):
    events = []
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, exe=FAKE)
    await hub.command("跑一下测试")
    await hub.close()
    assert hub.settings.cwd == str(tmp_path)
    assert not [e for e in events if e["type"] == "vibe_talk_notice"]


def test_the_installed_app_and_windows_are_never_the_agents_folder(tmp_path, monkeypatch):
    from airvibe import vibe

    app = tmp_path / "AirVibe"
    (app / "resources" / "engine").mkdir(parents=True)
    monkeypatch.setattr(vibe, "_app_dirs", lambda: [app, tmp_path / "Windows"])
    for chosen in (app, app / "resources" / "engine", tmp_path / "Windows" / "System32"):
        s = VibeSettings(workdir=str(chosen))
        assert vibe.unsafe_workdir(str(chosen)) and s.cwd == vibe.default_workdir()
        assert str(chosen) in vibe.workdir_notice(s, "en") and "Pick another" in vibe.workdir_notice(s, "en")
    ok = tmp_path / "my-project"
    assert vibe.unsafe_workdir(str(ok)) == "" and VibeSettings(workdir=str(ok)).cwd == str(ok)
    assert vibe.unsafe_workdir(str(tmp_path / "AirVibe-notes")) == ""  # a sibling with the same prefix is fine


def test_an_installed_engine_knows_its_app_folder(monkeypatch, tmp_path):
    from airvibe import vibe

    fake = tmp_path / "prog" / "resources" / "engine" / "airvibe" / "vibe.py"
    monkeypatch.setattr(vibe, "__file__", str(fake))
    assert tmp_path / "prog" in [d for d in vibe._app_dirs()]


@pytest.mark.parametrize("reply", ["Not logged in · Please run /login",
                                   "Failed to authenticate: OAuth session expired and could not be refreshed"])
@pytest.mark.parametrize(("lang", "words"), [("zh", "设置里换一个 Agent"), ("ja", "別の Agent"), ("en", "another agent")])
async def test_claude_code_not_signed_in_is_a_failure_told_in_the_ui_language(tmp_path, reply, lang, words):
    events = []
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, exe=FAKE, lang=lang)
    hub._agent(0).last_result = reply
    hub._on_event(0, {"type": "vibe_done", "result": reply, "ok": True})
    done = next(e for e in events if e["type"] == "vibe_done")
    assert done["ok"] is False and "/login" in done["result"] and words in done["result"] and reply in done["result"]
    assert hub.status[0]["ok"] is False and hub.agents[0].last_result == done["result"]
    await hub.close()


def test_sign_in_errors_are_api_errors_but_a_reply_about_logins_is_not():
    from airvibe.llm.types import api_error, sign_in_error

    assert sign_in_error("Not logged in · Please run /login") and api_error("Not logged in · Please run /login")
    assert sign_in_error("Failed to authenticate: OAuth session expired and could not be refreshed")
    assert not sign_in_error("I added a /login route and a test for the login form.")
    assert not sign_in_error("Not logged in users now see a sign-in button. " * 20)


async def test_a_question_and_a_refused_step_in_one_turn_both_reach_the_user(tmp_path):
    events = []
    hub = VibeHub(VibeSettings(orchestrator=False, workdir=str(tmp_path)), events.append, exe=FAKE, lang="zh")
    hub._agent(1).last_result = "要先推送吗？\n[ask] 推送到哪个分支？ | main | dev"
    hub._on_event(1, {"type": "vibe_done", "result": hub.agents[1].last_result, "ok": True,
                      "denied": ["git push origin main"]})
    asks = [e for e in events if e["type"] == "vibe_ask"]
    assert len(asks) == 1 and asks[0]["kind"] == "question" and asks[0]["denied"] == ["git push origin main"]
    assert "推送到哪个分支？" in asks[0]["text"] and "被权限拦下：git push origin main" in asks[0]["text"]
    assert hub.status[1]["asking"] == "推送到哪个分支？"
    await hub.close()
