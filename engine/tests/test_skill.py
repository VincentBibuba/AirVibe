"""The Kanpe agent skill (kanpe.skill): installed for the agents found, updated when it changed, removed by
uninstall, a skill of the same name that Kanpe did not install is left alone, and the doctor reports it. Every
test uses a temp home folder."""

from pathlib import Path

import pytest

from kanpe import doctor, skill


@pytest.fixture
def src(tmp_path):
    d = tmp_path / "repo" / "skills" / "airvibe"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: airvibe\ndescription: check, tune, fix or modify Kanpe\n---\nbody\n",
                                encoding="utf-8")
    return d


def nobody(_name):
    return None


def test_installs_for_the_agents_found_only(tmp_path, src):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    lines = skill.install(home, src, which=nobody)
    assert (home / ".claude" / "skills" / "airvibe" / "SKILL.md").exists()
    assert not (home / ".agents").exists() and "installed" in lines[0]
    # Codex (or Gemini CLI) found on PATH: the shared folder too
    skill.install(home, src, which=lambda n: "/bin/codex" if n == "codex" else None)
    assert (home / ".agents" / "skills" / "airvibe" / "SKILL.md").read_text(encoding="utf-8").startswith("---")


def test_no_agent_found_installs_nothing(tmp_path, src):
    home = tmp_path / "home"
    home.mkdir()
    assert "no agent" in skill.install(home, src, which=nobody)[0]
    assert list(home.iterdir()) == []
    assert doctor.check_skill(home, src, which=nobody).status == doctor.OK


def test_update_and_status_and_doctor(tmp_path, src):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".codex").mkdir()
    skill.install(home, src, which=nobody)
    assert {r["state"] for r in skill.status(home, src, which=nobody)} == {"current"}
    assert doctor.check_skill(home, src, which=nobody).status == doctor.OK
    (src / "SKILL.md").write_text("---\nname: airvibe\ndescription: new\n---\nnew body\n", encoding="utf-8")
    assert {r["state"] for r in skill.status(home, src, which=nobody)} == {"outdated"}
    c = doctor.check_skill(home, src, which=nobody)
    assert c.status == doctor.WARN and "outdated" in c.detail and c.fix == "Run: airvibe skill install"
    lines = skill.install(home, src, which=nobody)
    assert all("updated" in ln for ln in lines)
    assert "new body" in (home / ".agents" / "skills" / "airvibe" / "SKILL.md").read_text(encoding="utf-8")


def test_uninstall_removes_only_what_kanpe_installed(tmp_path, src):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    other = home / ".agents" / "skills" / "airvibe"  # someone else's skill of the same name
    other.mkdir(parents=True)
    (other / "SKILL.md").write_text("mine", encoding="utf-8")
    lines = skill.install(home, src, which=lambda n: "/bin/codex" if n == "codex" else None)
    assert any("left as it is" in ln for ln in lines) and (other / "SKILL.md").read_text(encoding="utf-8") == "mine"
    assert skill.status(home, src, which=nobody)[1]["state"] == "foreign"
    skill.uninstall(home)
    assert not (home / ".claude" / "skills" / "airvibe").exists() and (other / "SKILL.md").exists()
    again = skill.uninstall(home)  # the public build names itself in the line
    assert len(again) == 1 and again[0].startswith("Agent skill: none installed by ")


def test_a_build_without_the_skill_says_so(tmp_path, monkeypatch):
    assert skill.source(tmp_path) is None
    monkeypatch.setattr(skill, "source", lambda root=None: None)
    assert skill.install(tmp_path, which=nobody) == ["Agent skill: not part of this build"]
    assert doctor.check_skill(tmp_path, which=nobody).detail == "not part of this build"


def test_the_skill_has_the_agent_skills_frontmatter():
    """skills/kanpe/SKILL.md of the public tree (in this repository: the public overlay)."""
    root = Path(__file__).resolve().parents[2]
    src = skill.source() or skill.source(root / "tools" / "vibe_export" / "public")
    if src is None:
        pytest.skip("no skill in this tree")
    text = (src / "SKILL.md").read_text(encoding="utf-8")
    head = text.split("---")[1]
    assert text.startswith("---\n") and "\nname: airvibe\n" in head and "\ndescription: " in head
    assert len(text.splitlines()) < 120  # short: it links into docs/agent rather than repeating it
