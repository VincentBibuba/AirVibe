"""airvibe doctor: each failure comes with one fix; a taken port and a missing config are caught."""

import socket

from airvibe import agent_setup, doctor
from airvibe.config import Config, SttConfig, TargetConfig


def test_missing_config_says_run_setup(tmp_path):
    c = doctor.check_config(Config(data_dir=tmp_path))
    assert c.status == doctor.FAIL and c.fix == "Run: airvibe setup"


def test_a_taken_port_is_a_failure_with_another_port(tmp_path):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    port = s.getsockname()[1]
    try:
        c = doctor.check_port(Config(data_dir=tmp_path), port)
    finally:
        s.close()
    assert c.status == doctor.FAIL and str(port + 7) in c.fix


def test_missing_agent_and_sign_in(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_setup, "which", lambda name: "")
    monkeypatch.setattr(agent_setup, "signed_in", lambda agent, home=None: False)
    checks = doctor.check_agent(Config(data_dir=tmp_path, vibe={"agent": "codex"}))
    assert [c.status for c in checks] == [doctor.FAIL, doctor.FAIL]
    assert "npm install -g" in checks[0].fix and "codex login" in checks[1].fix


def test_signed_out_agent_is_a_warning_when_none_was_chosen(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_setup, "which", lambda name: "claude.exe")
    monkeypatch.setattr(agent_setup, "signed_in", lambda agent, home=None: False)
    # setup -Agent none writes no [vibe] agent key: the default agent is only a guess
    none = doctor.check_agent(Config(data_dir=tmp_path, vibe={}))
    assert [c.status for c in none] == [doctor.OK, doctor.WARN]
    # a chosen Claude Code (setup writes agent = "" for it) still fails when it is not signed in
    chosen = doctor.check_agent(Config(data_dir=tmp_path, vibe={"agent": ""}))
    assert chosen[-1].status == doctor.FAIL and "claude" in chosen[-1].fix


def test_orca_command_bot_must_exist(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_setup, "which", lambda name: "orca.exe")
    monkeypatch.setattr(agent_setup, "orca_bots", lambda cli=None: [{"name": "Docs"}])
    checks = doctor.check_agent(Config(data_dir=tmp_path, vibe={"driver": "orca", "orca_hub": "Hub"}))
    assert checks[-1].status == doctor.FAIL and "airvibe setup --agent orca" in checks[-1].fix


def test_orca_is_asked_through_the_configured_cli(tmp_path, monkeypatch):
    own = tmp_path / "orca.cmd"
    own.write_text("", encoding="utf-8")
    monkeypatch.setattr(agent_setup, "which", lambda name: "")  # not on PATH: only [vibe] orca_cli names it
    asked = []
    monkeypatch.setattr(agent_setup, "orca_bots", lambda cli=None: asked.append(cli.exe) or [{"name": "Hub"}])
    checks = doctor.check_agent(Config(data_dir=tmp_path, vibe={"driver": "orca", "orca_hub": "Hub", "orca_cli": str(own)}))
    assert asked == [str(own)] and [c.status for c in checks] == [doctor.OK, doctor.OK]


def test_api_key_model_without_its_variable(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    cfg = Config(data_dir=tmp_path, roles={"fast": [TargetConfig("gemini", "gemini-flash-latest")]})
    c = doctor.check_fast_model(cfg)
    assert c.status == doctor.FAIL and "GEMINI_API_KEY" in c.fix


def test_gpu_engine_without_a_gpu_is_a_warning(tmp_path):
    checks = doctor.check_speech(Config(data_dir=tmp_path, stt=SttConfig(engine="sense_voice", model=str(tmp_path))),
                                 gpu_probe=lambda: None)
    assert checks[0].name == "GPU" and checks[0].status == doctor.OK
    gpu = doctor.check_speech(Config(data_dir=tmp_path), gpu_probe=lambda: None)[0]
    assert gpu.status == doctor.WARN and "airvibe setup" in gpu.fix


def test_report_exit_code(capsys):
    assert doctor.report([doctor.Check("a", doctor.OK, "fine")]) == 0
    assert doctor.report([doctor.Check("b", doctor.FAIL, "broken", "do this")]) == 1
    assert "fix: do this" in capsys.readouterr().out


def test_dsh_is_checked_on_path_with_its_version_and_key(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_setup, "which", lambda name: "C:/npm/dsh.cmd" if name == "dsh" else "")
    monkeypatch.setattr(agent_setup, "version", lambda exe, run=None: "0.2.2-rc.5")
    monkeypatch.setattr(agent_setup, "signed_in", lambda agent, home=None: agent == "dsh")
    vibe = {"agent": "dsh", "acp_agents": {"dsh": "dsh --profile acp"}}
    checks = doctor.check_agent(Config(data_dir=tmp_path, vibe=vibe))
    assert [(c.name, c.status) for c in checks] == [("DeepSeek Harness (DSH)", doctor.OK)]
    assert checks[0].detail == "C:/npm/dsh.cmd (version 0.2.2-rc.5)"
    monkeypatch.setattr(agent_setup, "which", lambda name: "")
    monkeypatch.setattr(agent_setup, "signed_in", lambda agent, home=None: False)
    missing = doctor.check_agent(Config(data_dir=tmp_path, vibe=vibe))
    assert [c.status for c in missing] == [doctor.FAIL, doctor.FAIL]
    assert "@deepseek-ai/dsh" in missing[0].fix and "dsh web" in missing[1].fix
