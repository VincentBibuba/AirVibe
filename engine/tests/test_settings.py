import pytest

from airvibe import settings
from airvibe.config import load_config


def test_settings_layer_over_config_toml_and_keep_fallbacks(tmp_path):
    (tmp_path / "config.toml").write_text(
        'ui_lang = "ja"  # a comment that must survive\n'
        '[[roles.fast]]\nprovider = "anthropic"\nmodel = "claude-haiku-5-5"\n'
        '[[roles.fast]]\nprovider = "deepseek"\nmodel = "deepseek-chat"\n', encoding="utf-8")
    restart = settings.save(tmp_path, {"preload_stt": False, "roles.fast.model": "claude-sonnet-5-5",
                                       "stt.hotwords": "AirVibe, 永井，Terraform", "vibe.wake_words": ["Claude"]})
    assert restart == ["preload_stt", "vibe.wake_words"]
    cfg = load_config(tmp_path)
    assert cfg.ui_lang == "ja" and cfg.preload_stt is False
    assert [t.model for t in cfg.roles["fast"]] == ["claude-sonnet-5-5", "deepseek-chat"]  # fallback kept
    assert cfg.stt.hotwords == ["AirVibe", "永井", "Terraform"]
    assert cfg.vibe["wake_words"] == ["Claude"]
    assert "a comment that must survive" in (tmp_path / "config.toml").read_text(encoding="utf-8")
    assert settings.values(cfg)["roles.fast.model"] == "claude-sonnet-5-5"


def test_settings_reject_unknown_keys_and_bad_choices(tmp_path):
    with pytest.raises(ValueError, match="unknown"):
        settings.save(tmp_path, {"api_key": "sk-..."})
    with pytest.raises(ValueError, match="not one of"):
        settings.save(tmp_path, {"stt.engine": "always"})
    assert not (tmp_path / "settings.json").exists()


def test_changing_provider_drops_the_old_endpoint(tmp_path):
    (tmp_path / "config.toml").write_text(
        '[[roles.fast]]\nprovider = "custom"\nmodel = "m"\nbase_url = "http://x"\napi_key_env = "X_KEY"\n',
        encoding="utf-8")
    settings.save(tmp_path, {"roles.fast.provider": "anthropic"})
    t = load_config(tmp_path).roles["fast"][0]
    assert (t.provider, t.base_url, t.api_key_env) == ("anthropic", None, None)


def test_dictation_switches_show_their_defaults_and_need_a_restart(tmp_path):
    from airvibe.config import Config
    from airvibe.settings import save, values

    v = values(Config(data_dir=tmp_path, vibe={"dictate_learn": False}))
    assert v["vibe.dictate_stream"] is True and v["vibe.dictate_rewrite"] is True and v["vibe.dictate_learn"] is False
    assert save(tmp_path, {"vibe.dictate_rewrite": False}) == ["vibe.dictate_rewrite"]


def _other(item, now, tmp_path):
    """A value of the item's type that differs from ``now``."""
    t = item["type"]
    if t == "bool":
        return not now
    if t == "choice":
        return next(c for c in item["choices"] if c != now)
    if t == "langs":
        return ["ko"] if now != ["ko"] else ["en"]
    if t == "level":  # a volume, 0 to 1
        return 0.25
    if t == "range":
        return item["min"] if now != item["min"] else item["max"]
    if t == "auto_int":
        return 7
    if t == "int":
        return int(now) + 1
    if t == "number":
        return round(float(now or 0) + 0.25, 2)
    if t == "list":
        return ["x", "y z"]
    if t == "agents":  # ACP agents: name -> command
        return {"dsh": "dsh --profile acp"}
    if t == "apps":  # program names, as airvibe.foreground keeps them
        return ["mygame", "mpv"]
    if t == "accel":
        return "Ctrl+Alt+F9"
    if t == "key":
        return "f19"
    if t == "time":
        return "06:30" if now != "06:30" else "07:30"
    return str(tmp_path) if item.get("dir") else "x-" + item["key"].rsplit(".", 1)[-1]


def test_every_setting_is_saved_read_back_and_shown_again(tmp_path):
    """Each key of the settings window, old and new: a changed value goes through settings.json, load_config
    and values(); exactly the keys marked ``restart`` are reported as needing one."""
    every = settings.schema()
    assert len({i["key"] for i in every}) == len(every)
    schema = [i for i in every if not i.get("app")]  # the app's own switches: not saved
    before = settings.values(load_config(tmp_path))
    changes = {i["key"]: _other(i, before[i["key"]], tmp_path) for i in schema}
    restart = settings.save(tmp_path, changes)
    after = settings.values(load_config(tmp_path))
    assert {k: after[k] for k in changes if after[k] != pytest.approx(changes[k])} == {}
    assert sorted(restart) == sorted(i["key"] for i in schema if i.get("restart"))
    assert {i["group"] for i in schema} <= {"general", "call", "vibe", "dictate", "voice", "notify", "models", "advanced",
                                                "hotkeys"}


def test_the_apps_own_switches_are_rows_but_never_saved_or_read(tmp_path):
    """every row of the window is in the schema, also the app's switches (``app``: privacy, start with Windows,
    the microphone always on, conversation mode); the engine has no value for them and refuses to store one."""
    app = [i["key"] for i in settings.schema() if i.get("app")]
    assert {"app.privacy", "app.autostart", "app.always", "app.talk"} <= set(app)
    assert not set(app) & set(settings.values(load_config(tmp_path)))
    with pytest.raises(ValueError, match="unknown settings"):
        settings.save(tmp_path, {"app.privacy": False})


def test_explicit_lists_what_the_user_set_and_nothing_else(tmp_path):
    """the app's UI language follows ui_lang only when the user set it (config.toml or the window)."""
    from airvibe.config import Config

    cfg = Config(data_dir=tmp_path)
    assert settings.explicit(cfg) == []
    (tmp_path / "config.toml").write_text('ui_lang = "ja"\n[vibe]\nptt_key = "f14"\n', encoding="utf-8")
    settings.save(tmp_path, {"overlay.opacity": 70})
    assert set(settings.explicit(cfg)) == {"ui_lang", "overlay.opacity", "vibe.ptt_key"}


def test_the_window_shows_the_built_in_defaults_of_what_is_not_set(tmp_path):
    from airvibe.config import Config

    v = settings.values(Config(data_dir=tmp_path))
    assert v["vibe.ptt_key"] == "shift_r" and v["vibe.shot_key"] == "" and v["vibe.dictate_send"] == "off"
    assert "Claude" in v["vibe.wake_words"] and v["vibe.permission_mode"] == "auto" and v["vibe.worktrees"] is True
    assert v["vibe.budget_stop"] == 0.98 and v["vibe.notify_cmd"] == [] and v["vibe.notify_away_s"] == 300
    assert v["hotkeys.shot"] == "Ctrl+F12" and v["vibe.dictate_key"] == ""  # no dictation key, so no hook for one


def test_vibe_values_the_app_keeps_in_vibe_json_follow_the_window(tmp_path):
    """The tray writes the permission mode to vibe.json, which wins over config.toml and settings.json at start:
    the window shows that value, and what it saves goes there too."""
    import json

    from airvibe.vibe import load_settings

    (tmp_path / "vibe.json").write_text(json.dumps({"permission_mode": "plan", "budget_stop": 0.5}), encoding="utf-8")
    assert settings.values(load_config(tmp_path))["vibe.permission_mode"] == "plan"
    assert settings.save(tmp_path, {"vibe.permission_mode": "manual", "vibe.workdir": str(tmp_path)}) == []
    cfg = load_config(tmp_path)
    live = load_settings(tmp_path, cfg.vibe)
    assert (live.permission_mode, live.workdir, live.budget_stop) == ("manual", str(tmp_path), 0.5)
    assert settings.values(cfg)["vibe.permission_mode"] == "manual"
    for bad in ({"vibe.workdir": str(tmp_path / "missing")}, {"vibe.permission_mode": "everything"},
                {"vibe.budget_warn": "a lot"}, {"vibe.budget_warn": None}):
        with pytest.raises(ValueError):
            settings.save(tmp_path, bad)


def test_keys_saved_by_the_window_override_config_toml_and_are_checked(tmp_path):
    """The keys are changed without editing config.toml: settings.json wins, also with "" (no key, no hook)."""
    from airvibe.vibe import VibeStt

    (tmp_path / "config.toml").write_text(
        '[vibe]\nptt_key = "f14"\nshot_key = "f12"\ndictate_key = "ctrl_r"\n[hotkeys]\nshot = "Ctrl+Alt+P"\n',
        encoding="utf-8")
    v = settings.values(load_config(tmp_path))
    assert (v["vibe.ptt_key"], v["vibe.shot_key"], v["vibe.dictate_key"], v["hotkeys.shot"]) == (
        "f14", "f12", "ctrl_r", "Ctrl+Alt+P")
    assert settings.save(tmp_path, {"vibe.dictate_key": "", "vibe.shot_key": "", "vibe.ptt_key": " F14 ",
                                    "hotkeys.shot": "ctrl + f12"}) == []  # none of them needs a restart
    cfg = load_config(tmp_path)
    stt = VibeStt.from_config(cfg.vibe)
    assert (stt.ptt_key, stt.shot_key, stt.dictate_key) == ("f14", "", "")
    assert settings.hotkeys(cfg)["shot"] == "Ctrl+F12" and settings.accelerator("k", "cmdorctrl+shift+s") == "CommandOrControl+Shift+S"
    assert 'dictate_key = "ctrl_r"' in (tmp_path / "config.toml").read_text(encoding="utf-8")  # the file is not edited
    for bad in ({"hotkeys.shot": "ctrl+"}, {"hotkeys.shot": "hyper+f1"}, {"hotkeys.shot": "ctrl"},
                {"vibe.ptt_key": "right shift"}, {"vibe.dictate_key": "ctrl+r"}):
        with pytest.raises(ValueError):
            settings.save(tmp_path, bad)


def test_the_running_engine_takes_vibe_values_and_keys_at_once(tmp_path):
    from fastapi.testclient import TestClient

    from airvibe.api.server import create_app

    (tmp_path / "config.toml").write_text('[vibe]\ndictate_key = "ctrl_r"\n', encoding="utf-8")
    app = create_app(load_config(tmp_path), engine_factory=lambda: None)
    with TestClient(app) as c:
        h = {"x-airvibe-token": (tmp_path / "api-token").read_text().strip()}
        assert app.state.vibe["stt"].dictate_key == "ctrl_r" and not app.state.vibe["hub"].loose_type()
        with c.websocket_connect(f"/ws?token={h['x-airvibe-token']}&replay=0") as ws:
            r = c.put("/settings", headers=h, json={"values": {
                "vibe.permission_mode": "plan", "vibe.budget_stop": 0.5, "vibe.dictate_key": "", "vibe.shot_key": "pause",
                "hotkeys.shot": "Ctrl+Shift+F12"}})
            assert r.status_code == 200 and r.json()["restart"] == []
            seen = {}
            while not {"vibe_settings", "hotkeys"} <= set(seen):
                ev = ws.receive_json()
                seen[ev.get("type")] = ev
            assert seen["vibe_settings"]["permission_mode"] == "plan"
            assert app.state.vibe["hub"].loose_type()  # no dictation key now: "输入…" needs no separator
            assert seen["hotkeys"]["keys"]["shot"] == "Ctrl+Shift+F12"  # the app registers it
        live, stt = app.state.vibe["settings"], app.state.vibe["stt"]
        assert (live.permission_mode, live.budget_stop) == ("plan", 0.5)
        assert (stt.dictate_key, stt.shot_key) == ("", "pause")  # the engine's own hooks follow
        assert c.get("/vibe/settings", headers=h).json()["permission_mode"] == "plan"
        assert c.put("/settings", headers=h, json={"values": ["vibe.model"]}).status_code == 400


def test_overlay_look_is_bounded_saved_and_broadcast(tmp_path):
    """The overlay's look: sliders refuse values off their range, a choice of numbers takes only its own,
    config.toml written by hand falls back to the defaults, and a saved change reaches the overlay at once."""
    from fastapi.testclient import TestClient

    from airvibe.api.server import create_app
    from airvibe.config import Config
    from airvibe.overlay_look import look

    pill = {"mini_width": 480, "mini_height": 360}  # the folded pill's size
    assert look(Config(data_dir=tmp_path)) == {"opacity": 88, "text_scale": 100, **pill, "fold_after_s": 60}
    odd = look(Config(data_dir=tmp_path, overlay={"opacity": 5, "text_scale": "big", "fold_after_s": 45, "card_list": True}))
    assert (odd["opacity"], odd["text_scale"], odd["fold_after_s"]) == (88, 100, 60)
    odd = look(Config(data_dir=tmp_path, overlay={"mini_width": 279, "mini_height": "tall"}))
    assert (odd["mini_width"], odd["mini_height"]) == (480, 360)
    for bad in ({"overlay.opacity": 25}, {"overlay.opacity": 101}, {"overlay.text_scale": "x"}, {"overlay.fold_after_s": 45},
                {"overlay.mini_width": 279}, {"overlay.mini_width": 1601}, {"overlay.mini_height": 99}):
        with pytest.raises(ValueError):
            settings.save(tmp_path, bad)
    assert settings.save(tmp_path, {"overlay.opacity": "50", "overlay.text_scale": 115, "overlay.fold_after_s": "0"}) == []
    v = settings.values(load_config(tmp_path))
    assert (v["overlay.opacity"], v["overlay.text_scale"], v["overlay.fold_after_s"]) == (50, 115, 0)

    app = create_app(load_config(tmp_path), engine_factory=lambda: None)
    with TestClient(app) as c:
        h = {"x-airvibe-token": (tmp_path / "api-token").read_text().strip()}
        assert c.get("/overlay/look", headers=h).json()["opacity"] == 50
        with c.websocket_connect(f"/ws?token={h['x-airvibe-token']}&replay=0") as ws:
            assert c.put("/settings", headers=h, json={"values": {"overlay.opacity": 70}}).status_code == 200
            while (ev := ws.receive_json()).get("type") != "overlay_look":
                pass
            assert (ev["opacity"], ev["text_scale"]) == (70, 115)
            # the pill's edge let go: any whole number of px in range, not only the slider's steps of 10
            assert c.put("/settings", headers=h, json={"values": {"overlay.mini_width": 643}}).status_code == 200
            while (ev := ws.receive_json()).get("type") != "overlay_look":
                pass
            assert (ev["mini_width"], ev["mini_height"]) == (643, 360)
        assert settings.values(load_config(tmp_path))["overlay.mini_width"] == 643
        assert c.put("/settings", headers=h, json={"values": {"overlay.opacity": 20}}).status_code == 400


def test_pill_bounds_match_the_overlay_drag():
    """The bounds the pill's corner grip keeps to (app/src/overlay/fold.js MINI) are the settings' own."""
    import re
    from pathlib import Path

    from airvibe.overlay_look import RANGES

    src = (Path(__file__).resolve().parents[2] / "app" / "src" / "overlay" / "fold.js").read_text(encoding="utf-8")
    m = re.search(r"MINI = \{ minW: (\d+), maxW: (\d+), minH: (\d+), maxH: (\d+) \}", src)
    assert m and tuple(map(int, m.groups())) == (*RANGES["mini_width"][1:], *RANGES["mini_height"][1:])
    rows = {i["key"]: i for i in settings._schema()}
    for key in ("mini_width", "mini_height"):
        assert (rows[f"overlay.{key}"]["min"], rows[f"overlay.{key}"]["max"]) == RANGES[key][1:]




def test_volumes_are_stored_from_0_to_1_and_the_old_ask_volume_still_loads(tmp_path):
    """the window shows percent, the files keep the unit they had; what is out of range is refused, not guessed."""
    (tmp_path / "config.toml").write_text("[vibe]\nask_volume = 0.35\n", encoding="utf-8")
    v = settings.values(load_config(tmp_path))
    assert (v["vibe.master_volume"], v["vibe.announce_volume"], v["vibe.talk_volume"], v["vibe.ask_volume"],
            v["vibe.mute_all"]) == (1.0, 1.0, 1.0, 0.35, False)
    for bad in (60, -0.1, "60%", "nan", None):
        with pytest.raises(ValueError, match="from 0 to 1"):
            settings.save(tmp_path, {"vibe.talk_volume": bad})
    assert settings.save(tmp_path, {"vibe.talk_volume": "0.5", "vibe.mute_all": True}) == []  # at once
    v = settings.values(load_config(tmp_path))
    assert v["vibe.talk_volume"] == 0.5 and v["vibe.mute_all"] is True


def test_the_sound_section_is_sorted_into_blocks():
    rows = [i for i in settings.schema() if i["group"] == "voice"]
    assert list(dict.fromkeys(i["sub"] for i in rows)) == ["volume", "announce", "ask", "talk", "tts", "quiet"]
    assert [i["key"] for i in rows if i["sub"] == "volume"] == [
        "vibe.master_volume", "vibe.mute_all", "vibe.announce_volume", "vibe.talk_volume", "vibe.ask_volume"]
    assert {i["key"] for i in rows if i["type"] == "level"} == {i["key"] for i in rows if i.get("sound")} - {"vibe.ask_sound"}
