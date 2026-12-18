"""airvibe setup: config.toml edits keep the user's lines, and each agent is wired the way its docs say."""

import tomllib

import pytest

from airvibe import agent_setup
from airvibe.acp_agent import _YES
from airvibe.agent_setup import pick_hub, setup_agent, toml_set, toml_set_fast_role
from airvibe.vibe_hub import parse_command


def test_toml_set_replaces_in_place_and_keeps_comments_and_other_sections():
    text = '# mine\nui_lang = "ja"\n\n[vibe]\nworkdir = "C:/code"  # my project\nptt_key = "f14"\n\n[stt]\nengine = "whisper"\n'
    out = toml_set(text, "vibe", "driver", "orca")
    out = toml_set(out, "vibe", "workdir", "D:/other")
    out = toml_set(out, "", "ui_lang", "zh")
    out = toml_set(out, "vibe.orca_aliases", "总控", "Command")
    data = tomllib.loads(out)
    assert data["ui_lang"] == "zh" and data["stt"]["engine"] == "whisper"
    assert data["vibe"] == {"workdir": "D:/other", "ptt_key": "f14", "driver": "orca", "orca_aliases": {"总控": "Command"}}
    assert "# mine" in out and "# my project" in out


def test_fast_role_is_replaced_or_added():
    text = '[[roles.fast]]\nprovider = "anthropic"\nmodel = "x"\nbase_url = "http://h"\n\n[[roles.fast]]\nprovider = "deepseek"\nmodel = "y"\n'
    data = tomllib.loads(toml_set_fast_role(text, "claude_code", "haiku"))
    assert data["roles"]["fast"] == [{"provider": "claude_code", "model": "haiku"}, {"provider": "deepseek", "model": "y"}]
    assert tomllib.loads(toml_set_fast_role("", "gemini", "g"))["roles"]["fast"] == [{"provider": "gemini", "model": "g"}]


@pytest.fixture
def installed(monkeypatch):
    monkeypatch.setattr(agent_setup, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(agent_setup, "signed_in", lambda agent, home=None: True)


def test_codex_runs_every_session_and_cleanup_with_a_key_is_ready_but_off(tmp_path, installed, monkeypatch):
    """An API key is billed per dictation: setup writes the model and leaves the switch to the user."""
    monkeypatch.setattr(agent_setup, "fast_model_choice",
                        lambda env=None, claude_ok=None: ("gemini", "gemini-flash-latest", "GEMINI_API_KEY is set"))
    res = setup_agent("codex", tmp_path, workdir=str(tmp_path))
    data = tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))
    assert res.ok and data["vibe"]["agent"] == "codex" and data["vibe"]["driver"] == "airvibe"
    assert data["vibe"]["dictate_key"] == "ctrl_r" and data["roles"]["fast"][0]["provider"] == "gemini"
    assert data["vibe"]["dictate_polish"] is False and any("ready but off" in ln for ln in res.lines)


def test_cleanup_with_the_claude_subscription_is_on(tmp_path, installed, monkeypatch):
    monkeypatch.setattr(agent_setup, "fast_model_choice",
                        lambda env=None, claude_ok=None: ("claude_code", "haiku", "your Claude Code subscription"))
    setup_agent("codex", tmp_path, workdir=str(tmp_path))
    data = tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))
    assert data["roles"]["fast"][0]["provider"] == "claude_code" and "dictate_polish" not in data["vibe"]


def test_no_model_turns_cleanup_off_and_says_how_to_turn_it_on(tmp_path, installed, monkeypatch):
    monkeypatch.setattr(agent_setup, "fast_model_choice", lambda env=None, claude_ok=None: None)
    res = setup_agent("gemini", tmp_path)
    assert tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))["vibe"]["dictate_polish"] is False
    assert any("GEMINI_API_KEY" in ln for ln in res.lines)


def test_missing_cli_and_sign_in_are_reported_with_the_command(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_setup, "which", lambda name: "" if name == "codex-acp" else f"/bin/{name}")
    monkeypatch.setattr(agent_setup, "signed_in", lambda agent, home=None: False)
    res = setup_agent("codex", tmp_path)
    assert not res.ok
    assert any("@agentclientprotocol/codex-acp" in ln for ln in res.lines)
    assert any("codex login" in ln for ln in res.lines)


def test_antigravity_says_that_it_stops_for_permission_and_leaves_the_choice_to_the_user(tmp_path, installed):
    note = next(ln for ln in setup_agent("antigravity", tmp_path).lines if "permission" in ln)
    assert "task one, yes" in note and "config set vibe.acp_permissions allow" in note and "under git" in note
    assert "acp_permissions" not in (tmp_path / "config.toml").read_text(encoding="utf-8")  # nothing set for them
    n, rest = parse_command("task one, yes", {1})[1:]
    assert n == 1 and _YES.match(rest)  # what the note tells them to say works
    for other in ("codex", "dsh", "gemini", "claude"):  # they do not ask before each command
        assert not any("acp_permissions" in ln for ln in setup_agent(other, tmp_path).lines)


BOTS = [{"name": "Docs", "specialty": "writes the docs"}, {"name": "调度 Hub", "specialty": "routes my requests"},
        {"name": "家务 Home", "specialty": "groceries"}]


def test_orca_picks_the_command_bot_from_the_users_bots(tmp_path, installed):
    assert pick_hub(BOTS) == "调度 Hub" and pick_hub(BOTS[:1]) == ""
    # a bot whose description mentions a hub word comes first in the list: the one named like a hub still wins
    assert pick_hub([{"name": "Dev", "specialty": "takes the lead on CI"}, *BOTS]) == "调度 Hub"
    assert pick_hub([{"name": "Dev", "specialty": "the router for build questions"}]) == "Dev"
    res = setup_agent("orca", tmp_path, bots=BOTS)
    vibe = tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))["vibe"]
    assert vibe["driver"] == "orca" and vibe["orca_hub"] == "调度 Hub" and vibe["orca_aliases"]["hub"] == "调度 Hub"
    assert any("家务" in ln for ln in res.lines)
    rules = next(ln for ln in res.lines if "worker-start" in ln)  # the bot exists: its rules to send it once
    assert "Docs, 家务 Home" in rules and "[waiting for workers]" in rules and "--offer" not in rules


def test_orca_without_a_command_bot_prints_the_card_to_paste(tmp_path, installed):
    res = setup_agent("orca", tmp_path, bots=BOTS[:1])
    card = next(ln for ln in res.lines if "orca bot create --offer" in ln)
    assert "orca orchestration worker-start" in card and "--agent <agent>" in card and "[waiting for workers]" in card
    assert "orca_hub" not in (tmp_path / "config.toml").read_text(encoding="utf-8")
    bad = setup_agent("orca", tmp_path, hub="Nope", bots=BOTS)
    assert not bad.ok


def test_t3code_without_its_cli_types_into_its_prompt_and_sends_on_a_spoken_send(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_setup, "which", lambda name: "")  # the app alone: no `t3` command
    monkeypatch.setattr(agent_setup.t3_driver, "cli_from", lambda own=None: agent_setup.t3_driver.T3Cli(["t3"]))
    res = setup_agent("t3code", tmp_path)
    vibe = tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))["vibe"]
    assert vibe["dictate_send"] == "said" and vibe["dictate_key"] == "ctrl_r" and "agent" not in vibe
    assert not res.ok and any("npm install -g t3" in line for line in res.lines)


def test_fast_model_prefers_the_claude_subscription_then_keys():
    assert agent_setup.fast_model_choice({}, claude_ok=True)[0] == "claude_code"
    assert agent_setup.fast_model_choice({"GEMINI_API_KEY": "k"}, claude_ok=False)[0] == "gemini"
    assert agent_setup.fast_model_choice({}, claude_ok=False) is None


def test_signed_in_reads_the_agents_own_files(tmp_path, monkeypatch):
    for var in ("OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_HOME", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    assert agent_setup.signed_in("codex", home=tmp_path) is False
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "auth.json").write_text("{}", encoding="utf-8")
    assert agent_setup.signed_in("codex", home=tmp_path) is True


def test_the_project_folder_alone_without_an_agent(tmp_path):
    """The installer's /WORKDIR= with no agent chosen: [vibe] workdir is written (and the folder made), the rest of
    config.toml kept, so the agent wired later works there."""
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text('[stt]\nengine = "sense_voice"\n', encoding="utf-8")
    folder = tmp_path / "项目 プロジェクト"
    line = agent_setup.set_workdir(data, str(folder))
    text = (data / "config.toml").read_text(encoding="utf-8")
    assert folder.is_dir() and str(folder) in line
    assert agent_setup._workdir_of(text) == str(folder.resolve()) and 'engine = "sense_voice"' in text


def test_dsh_is_wired_as_an_acp_agent_of_its_own(tmp_path, installed, monkeypatch):
    monkeypatch.setattr(agent_setup, "fast_model_choice", lambda env=None, claude_ok=None: None)
    res = setup_agent("dsh", tmp_path, workdir=str(tmp_path))
    data = tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))
    assert res.ok and data["vibe"]["agent"] == "dsh" and data["vibe"]["driver"] == "airvibe"
    assert data["vibe"]["acp_agents"] == {"dsh": "DSH_PERMISSION_MODE=danger-full-access dsh --profile acp"}
    assert any("billed per use" in ln for ln in res.lines) and any("without its own sandbox" in ln for ln in res.lines)
    from airvibe.acp_agent import agent_commands, spoken_names

    cmds = agent_commands(data["vibe"]["acp_agents"])
    assert cmds["dsh"] == "DSH_PERMISSION_MODE=danger-full-access dsh --profile acp"
    assert {"DSH", "DeepSeek", "dsh"} <= set(spoken_names({"dsh": [__import__("sys").executable]}))


def test_dsh_sign_in_is_its_saved_key_or_the_variable(tmp_path, monkeypatch):
    for var in ("DEEPSEEK_API_KEY", "DSH_HOME"):
        monkeypatch.delenv(var, raising=False)
    assert agent_setup.signed_in("dsh", home=tmp_path) is False
    (tmp_path / ".dsh").mkdir()
    (tmp_path / ".dsh" / ".credentials.yaml").write_text("x", encoding="utf-8")
    assert agent_setup.signed_in("dsh", home=tmp_path) is True
    monkeypatch.setenv("DSH_HOME", str(tmp_path / "elsewhere"))
    assert agent_setup.signed_in("dsh", home=tmp_path) is False
    monkeypatch.setenv("DEEPSEEK_API_KEY", "set")
    assert agent_setup.signed_in("dsh", home=tmp_path) is True


def test_version_is_the_first_line_and_nothing_when_it_does_not_run(monkeypatch):
    import subprocess

    monkeypatch.setattr(agent_setup, "which", lambda name: f"/bin/{name}" if name == "dsh" else "")
    ok = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "0.2.2-rc.5\n", "")
    assert agent_setup.version("dsh", run=ok) == "0.2.2-rc.5"
    bad = lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "boom")
    assert agent_setup.version("dsh", run=bad) == "" and agent_setup.version("nope", run=ok) == ""


def test_a_driver_value_from_before_a_rename_is_the_default(tmp_path):
    """A config.toml, settings.json or vibe.json whose [vibe] driver is no value of this version (the product, and so
    the value, had another name) counts as the default everywhere, and `airvibe setup` writes the new one."""
    from airvibe import settings
    from airvibe.config import DRIVERS, load_config
    from airvibe.vibe import load_settings

    path = tmp_path / "config.toml"
    path.write_text('[vibe]\ndriver = "oldname"\nagent = "codex"\n', encoding="utf-8")
    (tmp_path / "vibe.json").write_text('{"driver": "oldname", "permission_mode": "plan"}', encoding="utf-8")
    (tmp_path / "settings.json").write_text('{"vibe.driver": "oldname", "vibe.agent": "gemini"}', encoding="utf-8")
    cfg = load_config(tmp_path)
    assert cfg.vibe == {"driver": DRIVERS[0], "agent": "gemini"}
    assert settings.read(tmp_path) == {"vibe.agent": "gemini"} and settings.values(cfg)["vibe.driver"] == DRIVERS[0]
    live = load_settings(tmp_path, cfg.vibe)
    assert live.driver == DRIVERS[0] and live.permission_mode == "plan"
    agent_setup.write_base_config(tmp_path, "sense_voice", "", "en")
    assert tomllib.loads(path.read_text(encoding="utf-8"))["vibe"] == {"driver": DRIVERS[0], "agent": "codex"}
    path.write_text('[vibe]\ndriver = "orca"\n', encoding="utf-8")  # a value it knows stays
    agent_setup.write_base_config(tmp_path, "sense_voice", "", "en")
    (tmp_path / "vibe.json").unlink()
    assert load_settings(tmp_path, load_config(tmp_path).vibe).driver == "orca"
