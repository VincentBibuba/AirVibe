import shutil
import subprocess

import pytest

from airvibe import worktrees


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    (r / "app.py").write_text("print('v1')\n", encoding="utf-8")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "init")
    git(r, "worktree", "add", "-q", "-b", "worktree-vibe-2", str(tmp_path / "wt" / "vibe-2"))
    return r, tmp_path / "wt" / "vibe-2"


def test_diff_shows_committed_uncommitted_and_new_files(repo):
    r, wt = repo
    (wt / "app.py").write_text("print('v2')\n", encoding="utf-8")
    git(wt, "commit", "-qam", "v2")
    (wt / "app.py").write_text("print('v3')\n", encoding="utf-8")  # not committed
    (wt / "new.py").write_text("x = 1\n", encoding="utf-8")  # new
    d = worktrees.diff(r, "vibe-2")
    assert d["found"] and d["branch"] == "worktree-vibe-2" and d["base"] == "main" and d["uncommitted"]
    assert {f["path"] for f in d["files"]} == {"app.py", "new.py"}
    assert "+print('v3')" in d["patch"] and "+x = 1" in d["patch"]
    assert worktrees.diff(r, "vibe-9") == {"found": False}


def test_merge_commits_the_worktree_then_merges(repo):
    r, wt = repo
    (wt / "app.py").write_text("print('v2')\n", encoding="utf-8")
    out = worktrees.merge(r, "vibe-2", "faster start")
    assert out["ok"] and out["into"] == "main"
    assert (r / "app.py").read_text(encoding="utf-8") == "print('v2')\n"
    assert "Merge worktree-vibe-2: faster start" in git(r, "log", "-1", "--format=%s")


def test_merge_refuses_a_dirty_main_checkout_and_aborts_on_conflict(repo):
    r, wt = repo
    (r / "app.py").write_text("print('mine')\n", encoding="utf-8")
    assert "uncommitted" in worktrees.merge(r, "vibe-2")["error"]
    git(r, "commit", "-qam", "main changed it")
    (wt / "app.py").write_text("print('theirs')\n", encoding="utf-8")
    out = worktrees.merge(r, "vibe-2")
    assert not out["ok"] and out["conflicts"] == ["app.py"]
    assert (r / "app.py").read_text(encoding="utf-8") == "print('mine')\n"  # nothing changed
    assert git(r, "status", "--porcelain") == ""


def test_ensure_makes_the_worktree_once_and_keeps_it_out_of_the_main_checkout(repo):
    r, wt = repo
    assert worktrees.ensure(r, "vibe-2") == wt  # one Claude Code made is used again
    (r / "app.py").write_text("print('mine')\n", encoding="utf-8")
    git(r, "commit", "-qam", "the newest commit")
    three = worktrees.ensure(r, "vibe-3")
    assert three == r / ".claude" / "worktrees" / "vibe-3" and worktrees.find(r, "vibe-3") == (three, "worktree-vibe-3")
    assert (three / "app.py").read_text(encoding="utf-8") == "print('mine')\n"
    assert git(r, "status", "--porcelain") == ""
    (three / "note.txt").write_text("work\n", encoding="utf-8")
    assert worktrees.ensure(r, "vibe-3") == three and (three / "note.txt").is_file()
    worktrees.ensure(r, "vibe-4")
    assert (r / ".git" / "info" / "exclude").read_text(encoding="utf-8").count("worktrees") == 1


def test_ensure_again_after_its_folder_was_deleted_by_hand(repo):
    r, _ = repo
    three = worktrees.ensure(r, "vibe-3")
    (three / "app.py").write_text("print('v2')\n", encoding="utf-8")
    git(three, "commit", "-qam", "v2")
    git(r, "worktree", "lock", str(three))  # as Claude Code locks its own
    shutil.rmtree(three)
    assert worktrees.ensure(r, "vibe-3") == three
    assert (three / "app.py").read_text(encoding="utf-8") == "print('v2')\n"  # its commits are still there


def test_ensure_in_a_folder_of_the_repository_and_where_git_cannot(repo, tmp_path):
    r, _ = repo
    (r / "web").mkdir()
    assert worktrees.ensure(r / "web", "vibe-3") == r / ".claude" / "worktrees" / "vibe-3"  # web is not committed
    (r / "web" / "a.js").write_text("1\n", encoding="utf-8")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "web")
    assert worktrees.ensure(r / "web", "vibe-4") == r / ".claude" / "worktrees" / "vibe-4" / "web"
    assert worktrees.ensure(tmp_path, "vibe-3") is None  # no repository
