"""``airvibe config``: list / get / set / reset / path / clear-dictation-log, validated by the settings schema, with
the engine running (through PUT /settings) and without it (settings.json). Nothing here reaches a real engine:
the running one is the app in a TestClient."""

import json

import pytest

from airvibe import cli, config_cli


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("AIRVIBE_DATA", str(tmp_path))
    monkeypatch.setattr(config_cli, "running", lambda cfg: False)
    return tmp_path


def run(capsys, *argv) -> tuple[int, str, str]:
    with pytest.raises(SystemExit) as e:
        cli.main(["config", *argv])
    out = capsys.readouterr()
    return e.value.code, out.out, out.err


def test_list_names_every_saved_setting_with_its_default(data, capsys):
    code, out, _ = run(capsys, "list", "--json")
    rows = {r["key"]: r for r in json.loads(out)}
    assert code == 0 and "overlay.opacity" in rows and "vibe.ptt_key" in rows
    assert not any(k.startswith("app.") for k in rows)  # the running app's states are not saved settings
    r = rows["overlay.opacity"]
    assert r["value"] == r["default"] and r["set"] is False and r["type"] == "range"
    assert rows["stt.engine"]["restart"] is True
    code, out, _ = run(capsys, "list", "--group", "hotkeys")
    assert code == 0 and "vibe.ptt_key" in out and "overlay.opacity" not in out


def test_set_get_reset_offline(data, capsys):
    code, out, _ = run(capsys, "set", "overlay.opacity", "70", "--json")
    res = json.loads(out)
    assert code == 0 and res == {**res, "ok": True, "value": 70, "applied": "file"}
    assert json.loads((data / "settings.json").read_text(encoding="utf-8"))["overlay.opacity"] == 70
    code, out, _ = run(capsys, "get", "overlay.opacity")
    assert (code, out.strip()) == (0, "70")
    code, out, _ = run(capsys, "get", "overlay.opacity", "--json")
    assert json.loads(out)["set"] is True
    code, out, _ = run(capsys, "reset", "overlay.opacity", "--json")
    res = json.loads(out)
    assert code == 0 and res["was_set"] and res["value"] == json.loads(run(capsys, "get", "overlay.opacity",
                                                                           "--json")[1])["default"]
    assert "overlay.opacity" not in json.loads((data / "settings.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(("argv", "what"), [
    (("set", "overlay.opacity", "7"), "from 30 to 100"),
    (("set", "vibe.permission_mode", "yolo"), "not one of"),
    (("set", "vibe.announce", "maybe"), "not true or false"),
    (("set", "vibe.ptt_key", "ctrl + x"), "one key name"),
    (("set", "no.such.key", "1"), "unknown setting"),
    (("get", "no.such.key"), "unknown setting"),
    (("set", "app.privacy", "on"), "state of the running app"),
])
def test_a_value_the_schema_does_not_take_exits_2_and_changes_nothing(data, capsys, argv, what):
    code, out, _ = run(capsys, *argv, "--json")
    res = json.loads(out)
    assert code == 2 and res["ok"] is False and what in res["error"]
    assert not (data / "settings.json").exists()


def test_values_by_type(data, capsys):
    run(capsys, "set", "vibe.announce", "on")
    run(capsys, "set", "vibe.wake_words", "hey airvibe, 小助手")
    run(capsys, "set", "vibe.hotwords", "pytest", "ruff")
    run(capsys, "set", "overlay.click_through_apps", '["Code.exe", "WindowsTerminal"]')
    run(capsys, "set", "vibe.talk_rate", "1.25")
    saved = json.loads((data / "settings.json").read_text(encoding="utf-8"))
    assert saved["vibe.announce"] is True and saved["vibe.wake_words"] == ["hey airvibe", "小助手"]
    assert saved["vibe.hotwords"] == ["pytest", "ruff"] and saved["vibe.talk_rate"] == 1.25
    assert saved["overlay.click_through_apps"] == ["code", "windowsterminal"]
    assert run(capsys, "set", "vibe.hotwords", "[]")[0] == 0
    assert json.loads((data / "settings.json").read_text(encoding="utf-8"))["vibe.hotwords"] == []


def test_reset_of_a_session_value_clears_vibe_json_too(data, capsys):
    """[vibe] values the sessions read are kept in vibe.json as well (it wins at start): reset removes both."""
    run(capsys, "set", "vibe.permission_mode", "plan")
    assert json.loads((data / "vibe.json").read_text(encoding="utf-8"))["permission_mode"] == "plan"
    code, out, _ = run(capsys, "reset", "vibe.permission_mode", "--json")
    assert code == 0 and json.loads(out)["value"] == "auto"
    assert "permission_mode" not in json.loads((data / "vibe.json").read_text(encoding="utf-8"))


def test_path_and_clear_dictation_log(data, capsys):
    code, out, _ = run(capsys, "path", "--json")
    p = json.loads(out)
    assert code == 0 and p["data_dir"] == str(data) and p["settings_json"].endswith("settings.json")
    assert p["engine_running"] is False and p["api"].startswith("http://127.0.0.1:")
    (data / "dictation_log.jsonl").write_text('{"heard": "a"}\n{"heard": "b"}\n', encoding="utf-8")
    code, out, _ = run(capsys, "clear-dictation-log", "--json")
    assert code == 0 and json.loads(out)["removed_lines"] == 2 and not (data / "dictation_log.jsonl").exists()
    assert run(capsys, "clear-dictation-log")[0] == 0


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """A running engine: the real app in a TestClient, reached the way `airvibe config` reaches it."""
    from fastapi.testclient import TestClient

    from airvibe.api.server import create_app
    from airvibe.config import load_config

    monkeypatch.setenv("AIRVIBE_DATA", str(tmp_path))
    app = create_app(load_config(tmp_path), engine_factory=lambda: None)
    with TestClient(app) as client:
        token = (tmp_path / "api-token").read_text(encoding="utf-8").strip()
        calls = []

        def api(cfg, method, path, body=None, timeout=5.0):
            calls.append((method, path, body))
            r = client.request(method, path, json=body, headers={"x-airvibe-token": token})
            if r.status_code >= 400:
                import io
                import urllib.error

                raise urllib.error.HTTPError(path, r.status_code, "", {}, io.BytesIO(r.content))
            return r.json()

        monkeypatch.setattr(config_cli, "running", lambda cfg: True)
        monkeypatch.setattr(config_cli, "_api", api)
        client.calls = calls
        client.h = {"x-airvibe-token": token}
        yield client


def test_set_and_reset_go_through_the_running_engine(engine, tmp_path, capsys):
    code, out, _ = run(capsys, "set", "overlay.opacity", "55", "--json")
    res = json.loads(out)
    assert code == 0 and res["applied"] == "engine" and res["value"] == 55
    assert engine.calls[-1] == ("PUT", "/settings", {"values": {"overlay.opacity": 55}})
    assert engine.get("/settings", headers=engine.h).json()["values"]["overlay.opacity"] == 55
    code, out, _ = run(capsys, "set", "stt.engine", "sense_voice", "--json")
    assert code == 0 and json.loads(out)["restart_needed"] is True
    code, out, _ = run(capsys, "reset", "overlay.opacity", "--json")
    res = json.loads(out)
    assert code == 0 and res["applied"] == "engine" and res["value"] == 88
    got = engine.get("/settings", headers=engine.h).json()
    assert got["values"]["overlay.opacity"] == 88 and "overlay.opacity" not in got["explicit"]


def test_the_running_engine_refuses_what_the_schema_refuses(engine, capsys):
    code, _, _ = run(capsys, "set", "overlay.opacity", "500", "--json")
    assert code == 2 and not engine.calls  # checked before anything is sent


def test_offline_flag_writes_the_file_even_when_the_engine_runs(engine, tmp_path, capsys):
    code, out, _ = run(capsys, "set", "vibe.hotwords", "airvibe", "--offline", "--json")
    assert code == 0 and json.loads(out)["applied"] == "file" and not engine.calls
    assert json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))["vibe.hotwords"] == ["airvibe"]


@pytest.mark.parametrize(("lang", "words"), [("zh", "第 3 行写错了"), ("ja", "3 行目"), ("en", "line 3 is wrong")])
def test_a_windows_path_in_double_quotes_names_the_line_not_a_traceback(data, capsys, monkeypatch, lang, words):
    import airvibe.languages

    monkeypatch.setattr(airvibe.languages, "system_ui_lang", lambda: lang)
    bs = chr(92)  # a backslash: in double quotes it starts an escape, and most letters after it are none
    (data / "config.toml").write_text(f'languages = ["zh"]\n\nworkdir = "D:{bs}code{bs}new{bs}proj"\n', encoding="utf-8")
    code, out, err = run(capsys, "get", "overlay.opacity")
    assert code.startswith("airvibe: config.toml") and words in code and "'C:" + bs + "me" in code
    assert "\n" not in code and "Traceback" not in out + err and str(data / "config.toml") in code


def test_an_acp_agent_is_set_one_name_at_a_time(data, capsys):
    (data / "config.toml").write_text('[vibe.acp_agents]\nmine = "my-agent --acp"\n', encoding="utf-8")
    code, out, _ = run(capsys, "set", "vibe.acp_agents.DSH", "dsh --profile acp", "--json")
    res = json.loads(out)
    assert code == 0 and res["key"] == "vibe.acp_agents" and res["restart_needed"] is False
    assert res["value"] == {"mine": "my-agent --acp", "dsh": "dsh --profile acp"}  # config.toml's one stays
    code, out, _ = run(capsys, "get", "vibe.acp_agents.dsh")
    assert code == 0 and out.strip() == "dsh --profile acp"
    from airvibe.config import load_config
    from airvibe.vibe import load_settings

    cfg = load_config(data)
    assert load_settings(data, cfg.vibe).acp_agents == {"mine": "my-agent --acp", "dsh": "dsh --profile acp"}
    code, out, _ = run(capsys, "reset", "vibe.acp_agents.mine", "--json")
    assert code == 0 and json.loads(out)["value"] == {"dsh": "dsh --profile acp"}
    code, _, err = run(capsys, "set", "vibe.acp_agents.bad name", "x")
    assert code == 2 and "not a name like dsh" in err


def test_the_agents_row_takes_a_table_and_drops_empty_commands():
    from airvibe import settings

    item = next(i for i in settings.schema() if i["key"] == "vibe.acp_agents")
    assert item["type"] == "agents" and item["restart"] is True and item["group"] == "advanced"
    assert settings._coerce(item, {"DSH": " dsh --profile acp ", "old": ""}) == {"dsh": "dsh --profile acp"}
    assert settings._coerce(item, '{"x": ["x-acp", "--stdio"]}') == {"x": "x-acp --stdio"}
    for bad in ({"a b": "x"}, ["dsh"], "not json"):
        with pytest.raises(ValueError):
            settings._coerce(item, bad)
