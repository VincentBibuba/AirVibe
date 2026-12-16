import json
import os
import time

from airvibe.vibe_history import SessionLog, find_transcript, resume_command, transcript_cwd


def make_transcript(projects, sid, cwd, mtime=None):
    d = projects / "c--work-proj"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{sid}.jsonl"
    p.write_text(json.dumps({"type": "queue-operation"}) + "\n" + json.dumps({"type": "user", "cwd": cwd}) + "\n",
                 encoding="utf-8")
    if mtime:
        os.utime(p, (mtime, mtime))
    return p


def test_sessions_are_listed_newest_first_with_their_task_and_directory(tmp_path):
    projects = tmp_path / "projects"
    make_transcript(projects, "aaa-111", "C:/work/proj", mtime=time.time() - 3600)
    make_transcript(projects, "bbb-222", "C:/work/proj/.claude/worktrees/vibe-2", mtime=time.time())
    log = SessionLog(tmp_path / "vibe_sessions.json", projects=projects)
    # the command comes first, Claude Code says the session id after
    log.note({"type": "vibe_user", "agent": 1, "text": "给登录页加一个记住我的选项。然后跑测试"})
    log.note({"type": "vibe_session", "agent": 1, "id": "aaa-111", "cwd": "C:/work/proj"})
    log.note({"type": "vibe_user", "agent": 1, "text": "好了，继续"})  # a follow-up keeps the name
    log.note({"type": "vibe_session", "agent": 2, "id": "bbb-222", "cwd": "C:/work/proj"})
    log.note({"type": "vibe_user", "agent": 2, "text": "[report from #1] (done) task: x"})  # not a task
    rows = log.listing(live={"bbb-222"})
    assert [r["id"] for r in rows] == ["bbb-222", "aaa-111"]
    assert rows[1]["task"] == "给登录页加一个记住我的选项" and rows[1]["live"] is False
    assert rows[0]["cwd"] == "C:/work/proj/.claude/worktrees/vibe-2" and rows[0]["live"] is True  # the worktree
    # kept across restarts
    again = SessionLog(tmp_path / "vibe_sessions.json", projects=projects)
    assert {r["id"] for r in again.listing()} == {"aaa-111", "bbb-222"}


def test_transcript_lookup_refuses_paths(tmp_path):
    make_transcript(tmp_path, "abc", "C:/x")
    assert find_transcript("abc", tmp_path) is not None
    assert find_transcript("../abc", tmp_path) is None and find_transcript("", tmp_path) is None
    assert transcript_cwd(find_transcript("abc", tmp_path)) == "C:/x"


def test_resume_command_runs_claude_resume_in_the_directory():
    cmd = resume_command("abc-123", "C:/work/proj", claude="claude")
    line = " ".join(cmd)  # Windows Terminal, cmd, Terminal.app or x-terminal-emulator depending on the OS
    assert "claude --resume abc-123" in line and "C:/work/proj" in line
