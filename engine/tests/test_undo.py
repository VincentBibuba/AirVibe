import json
import subprocess
import sys
import time

import pytest

from airvibe.undo import hook_settings, last_change, record, restore
from airvibe.vibe import VibeSettings
from airvibe.vibe_hub import VibeHub, parse_undo


def edit(undo_dir, sid, path, new_text, now):
    record(undo_dir, {"session_id": sid, "tool_name": "Write", "tool_input": {"file_path": str(path)}}, now=now)
    path.write_text(new_text, encoding="utf-8")


def test_restore_puts_back_the_last_step_only(tmp_path):
    undo, work = tmp_path / "undo", tmp_path / "work"
    work.mkdir()
    a, b = work / "a.py", work / "new.py"
    a.write_text("v1", encoding="utf-8")
    edit(undo, "s1", a, "v2", now=100)  # an earlier step
    edit(undo, "s1", a, "v3", now=200)  # the last step edits a twice and creates b
    edit(undo, "s1", a, "v4", now=210)
    edit(undo, "s1", b, "new", now=220)
    assert last_change(undo, "s1", 150) == 220
    done = restore(undo, "s1", since=150)
    assert sorted(done) == [(str(a), "restored"), (str(b), "removed")]
    assert a.read_text(encoding="utf-8") == "v2" and not b.exists()  # the state before the last step
    assert restore(undo, "s1", since=150) == []  # nothing left to undo for that step
    assert restore(undo, "s1", since=0) == [(str(a), "restored")] and a.read_text(encoding="utf-8") == "v1"


def test_the_hook_backs_up_through_the_command_line(tmp_path):
    undo, f = tmp_path / "undo", tmp_path / "x.txt"
    f.write_text("before", encoding="utf-8")
    cmd = json.loads(hook_settings(undo))["hooks"]["PreToolUse"][0]
    assert cmd["matcher"] == "Edit|Write|MultiEdit|NotebookEdit"
    event = {"session_id": "s9", "tool_name": "Edit", "tool_input": {"file_path": str(f)}, "cwd": str(tmp_path)}
    r = subprocess.run([sys.executable, "-m", "airvibe.undo", str(undo)], input=json.dumps(event), text=True,
                       capture_output=True, timeout=60, check=False)
    assert r.returncode == 0
    f.write_text("after", encoding="utf-8")
    assert restore(undo, "s9", since=0) == [(str(f), "restored")] and f.read_text(encoding="utf-8") == "before"


def test_bad_session_ids_are_ignored(tmp_path):
    record(tmp_path, {"session_id": "../x", "tool_input": {"file_path": str(tmp_path / "a")}})
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("text,want", [
    ("撤销上一步", (True, None)), ("1号，撤销", (True, 1)), ("二号 撤回刚才的修改", (True, 2)),
    ("元に戻して", (True, None)), ("undo that", (True, None)),
    # as the speech engine mishears it ("撤销上诉。" went to the agent, which reverted everything)
    ("撤销上诉。", (True, None)), ("撤消上一部", (True, None)), ("撤回上一步", (True, None)), ("2号，撤销上步", (True, 2)),
    ("撤销上诉的请求写进文档", None), ("撤销上一步的提交", None),
    ("12号，撤销", (True, 12)), ("task two, undo", (True, 2)), ("session twelve, undo that", (True, 12)),
    ("12番、元に戻して", (True, 12)), ("タスク2、元に戻して", (True, 2)), ("13号，撤销", None),
    ("撤销上一步的提交并重新推送", None), ("undo the migration in db.py", None), ("还原默认配置", None),
])
def test_parse_undo(text, want):
    assert parse_undo(text, known={1, 2, 12}) == want


async def test_undo_picks_the_session_that_changed_files_last_and_tells_it(tmp_path):
    undo, events = tmp_path / "undo", []
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), events.append, undo_dir=undo)
    a1, a2 = hub._agent(1), hub._agent(2)
    assert "--settings" not in str(a1.extra_settings) and "PreToolUse" in a1.extra_settings
    now = time.time()
    a1.session_id, a1.turn_started_at = "s-one", now - 60
    a2.session_id, a2.turn_started_at = "s-two", now - 30
    f1, f2 = tmp_path / "one.txt", tmp_path / "two.txt"
    f1.write_text("1", encoding="utf-8")
    f2.write_text("2", encoding="utf-8")
    edit(undo, "s-one", f1, "1b", now=now - 50)
    edit(undo, "s-two", f2, "2b", now=now - 20)  # the latest change
    assert await hub.command("撤销上一步") is None
    assert f2.read_text(encoding="utf-8") == "2" and f1.read_text(encoding="utf-8") == "1b"
    ev = next(e for e in events if e["type"] == "vibe_undo")
    assert ev["agent"] == 2 and "恢复 1 个文件" in ev["text"]
    assert a2.note.startswith("[note] The user undid") and not a1.note
    await hub.command("1号，撤销")
    assert f1.read_text(encoding="utf-8") == "1"
    await hub.close()


@pytest.mark.parametrize("lang,words", [("zh", "git"), ("zh-Hant", "命令列"), ("ja", "git"), ("en", "shell commands")])
async def test_nothing_to_undo_says_shell_changes_need_git(tmp_path, lang, words):
    """A step that changed files only through shell commands (Bash) leaves no backup: say so, in the UI language."""
    events = []
    hub = VibeHub(VibeSettings(workdir=str(tmp_path)), events.append, undo_dir=tmp_path / "undo", lang=lang)
    a1 = hub._agent(1)
    a1.session_id, a1.turn_started_at = "s-one", time.time() - 10
    assert await hub.command("撤销上一步") is None
    ev = next(e for e in events if e["type"] == "vibe_undo")
    assert ev["files"] == [] and words in ev["text"] and "git" in ev["text"]
    await hub.close()
