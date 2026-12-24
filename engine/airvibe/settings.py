"""Settings changed in the app, kept apart from the hand-written ``config.toml``.

The settings window writes ``<data_dir>/settings.json``; :func:`airvibe.config.load_config` lays it over
``config.toml`` (whose comments and extra entries stay untouched). Keys are dotted paths into the config:
``stt.hotwords``, ``vibe.wake_words``. For models,
``roles.fast.provider`` / ``roles.fast.model`` change the first (primary) target of a role and keep its
fallbacks. API keys are never stored here: they come from environment variables.
"""

from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path

from .config import DRIVERS, STT_REST_AFTER_MIN

# The app's own global keys ([hotkeys] in config.toml), as Electron accelerators; "" = none. The app registers
# them (app/src/main.js) and takes a change at once.
HOTKEYS = {
    "shot": "Ctrl+F12",  # screenshot, same as the overlay's camera button
}
AGENT_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")  # a name in [vibe.acp_agents]: what you say and configure
_MODIFIERS = {"ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift", "super": "Super", "win": "Super",
              "meta": "Super", "cmd": "Cmd", "command": "Cmd", "commandorcontrol": "CommandOrControl",
              "cmdorctrl": "CommandOrControl"}


def _i(group: str, key: str, type_: str = "bool", builds: str = "both", /, **more) -> dict:
    """One row. ``app``: a state of the running app (the window switches it through the app; the engine
    neither stores nor reads it)."""
    return {"key": key, "type": type_, "group": group, "builds": builds, **more}


def _schema() -> list[dict]:
    """Every switch and value the settings window shows, in the order it shows them. ``group`` is the window's
    section (app/src/settings/settings.js lists them in order); ``restart`` marks what the engine reads only when it
    starts; ``sub`` is a block of the section with its own title; ``sound`` gives the row a 试听 button for that kind of
    sound (POST /vibe/sound/test). The app's own switches (mode, mic always on, privacy...) are here too, with
    ``app``: states of the running app, not saved values; every row of the window comes from this list."""
    from .languages import (
        CODES,
        ENGINE_LANGS,
        ISO,
        NATIVE,
    )
    from .llm.router import PRESETS
    from .overlay_look import (
        FOLD_AFTER_S,
    )

    providers = sorted(PRESETS)
    r = {"restart": True}
    # the languages the user speaks and reads (airvibe.languages): one tick each, at least one. ``support``: the
    # languages each speech engine recognises, so the window can mark those the chosen engine does not; the
    # rows with ``follows`` offer only the ticked languages (validation takes any of them)
    names = dict(NATIVE)
    support = {e: [c for c in CODES if ISO[c] in langs] for e, langs in ENGINE_LANGS.items()}
    a = {"app": True}
    items: list[dict] = [
        _i("general", "languages", "langs", choices=list(CODES), names=names, support=support),
        _i("general", "ui_lang", "choice", choices=list(CODES), names=names, follows="languages"),
        # 穿透, one block of the section (``sub``): click-through switched on by hand (the app writes it on
        # every switch and reads it at start; the window switches it through the app), the programs that switch it on
        # while in front (``apps``: names without .exe, picked from the running ones too); the app asks every 0.7 s, so
        # all of them apply at once
        _i("general", "overlay.click_through", sub="click_through"),
        _i("general", "overlay.click_through_apps", "apps", sub="click_through"),
        # how the overlay looks (airvibe.overlay_look): a slider previews on the overlay while it moves (the app
        # passes it on), the overlay follows a saved change at once (broadcast as overlay_look)
        _i("general", "overlay.opacity", "range", min=30, max=100, step=5, unit="%", preview=True),
        _i("general", "overlay.text_scale", "range", min=85, max=130, step=5, unit="%", preview=True),
        _i("general", "app.privacy", **a),  # hidden from screen sharing: off by default, remembered
        _i("general", "app.autostart", **a),  # start with Windows (a login item of the app)
        _i("vibe", "app.always", **a),  # the microphone always on (wake words): off at every start
        # the running sessions use these at once (VibeSettings: also kept in vibe.json, like the tray's switch)
        _i("vibe", "vibe.permission_mode", "choice", choices=["auto", "acceptEdits", "manual", "plan"]),
        _i("vibe", "vibe.workdir", "text", dir=True),
        _i("vibe", "vibe.model", "text"),
        _i("vibe", "vibe.wake_words", "list", **r),
        _i("vibe", "vibe.wake_window_s", "number", **r),
        _i("vibe", "vibe.hotwords", "list", **r),
        # finished rows on the overlay's Vibe board (0 = none); applies at once (broadcast as vibe_overlay)
        _i("vibe", "vibe.overlay_done_max", "int"),
        # the overlay folds into the small pill after this long without input (0 = never); applies at once
        _i("vibe", "overlay.fold_after_s", "choice", choices=list(FOLD_AFTER_S)),
        # the folded pill's size: its edges are dragged on the overlay, which saves the size here
        _i("vibe", "overlay.mini_width", "range", min=280, max=1600, step=10, unit="px", preview=True),
        _i("vibe", "overlay.mini_height", "range", min=100, max=1200, step=10, unit="px", preview=True),
        _i("vibe", "vibe.worktrees"),
        _i("vibe", "vibe.orchestrator"),
        _i("vibe", "vibe.max_parallel", "auto_int", min=1, max=100),  # a whole number, or "auto"; applies at once
        _i("vibe", "vibe.keep_audio", **r),
        # "原样输入": also switched from the overlay, the console and the tray (POST /vibe/verbatim); applies at once
        _i("dictate", "vibe.dictate_verbatim"),
        _i("dictate", "vibe.dictate_polish", **r),
        _i("dictate", "vibe.dictate_stream", **r),
        _i("dictate", "vibe.dictate_rewrite", **r),
        _i("dictate", "vibe.dictate_learn", **r),
        _i("dictate", "vibe.dictate_send", "choice", choices=["off", "said", "always"], **r),
        _i("dictate", "vibe.dictate_context", **r),
        # sound, in blocks (``sub``): how loud, what is read, the ask sound, conversation mode, the voice, when not.
        # The volumes (airvibe.talk.Volumes) and the switch apply at once, also to what is playing; each has a 试听
        _i("voice", "vibe.master_volume", "level", sub="volume", sound="all"),
        _i("voice", "vibe.mute_all", sub="volume"),
        _i("voice", "vibe.announce_volume", "level", sub="volume", sound="announce"),
        _i("voice", "vibe.talk_volume", "level", sub="volume", sound="reply"),
        _i("voice", "vibe.ask_volume", "level", sub="volume", sound="ask"),
        # "播报": AirVibe reads out digests and what chats wait on; also the overlay button; applies at once
        _i("voice", "vibe.announce", sub="announce"),
        # with "播报" off, a short sound when something starts waiting on the user (airvibe.chime); applies at once
        _i("voice", "vibe.ask_sound", "text", sub="ask", sound="ask"),
        # conversation mode (airvibe.talk): read at start; vibe.talk is only the state AirVibe starts in
        _i("voice", "app.talk", sub="talk", **a),  # conversation mode now (POST /vibe/talk)
        _i("voice", "vibe.talk", sub="talk", **r),
        _i("voice", "vibe.talk_listen_s", "number", sub="talk", **r),
        _i("voice", "vibe.talk_barge_voice", sub="talk", **r),
        _i("voice", "vibe.talk_max_chars", "int", sub="talk", **r),
        _i("voice", "vibe.talk_tts", "choice", choices=["edge", "auto", "windows"], sub="tts", **r),
        _i("voice", "vibe.talk_rate", "number", sub="tts", **r),
        # quiet hours (airvibe.talk.QuietHours): no voice and no sound from start to end (local time; may cross
        # midnight); the override is the engine's state until the window ends (POST /quiet/override); applies at once
        _i("voice", "vibe.quiet_hours", sub="quiet"),
        _i("voice", "vibe.quiet_start", "time", sub="quiet"),
        _i("voice", "vibe.quiet_end", "time", sub="quiet"),
        _i("voice", "app.quiet_override", sub="quiet", **a),
        # a message to the phone when work ends while the user is away (airvibe.notify)
        _i("notify", "vibe.notify_cmd", "list", **r),
        _i("notify", "vibe.notify_away_s", "number", **r),
        _i("models", "stt.engine", "choice", choices=["qwen3_asr_gpu", "funasr_nano_gpu", "whisper", "funasr_nano", "sense_voice"], **r),
        _i("models", "stt.model", "text", **r),
        _i("models", "stt.hotwords", "list"),
        _i("models", "preload_stt", **r),
        _i("models", "stt_rest_after_min", "choice", choices=list(STT_REST_AFTER_MIN)),
        _i("models", "roles.fast.provider", "choice", choices=providers),
        _i("models", "roles.fast.model", "text"),
        _i("models", "polish_cap_usd", "number"),
        # who runs the sessions; the hub is built once, when the engine starts
        _i("advanced", "vibe.driver", "choice", choices=list(DRIVERS), **r),
        _i("advanced", "vibe.orca_hub", "text", **r),
        _i("advanced", "vibe.orca_agent", "text", **r),
        _i("advanced", "vibe.orca_cli", "text", **r),
        _i("advanced", "vibe.orca_poll_s", "number", **r),
        _i("advanced", "vibe.agent", "text"),
        _i("advanced", "vibe.acp_agents", "agents", **r),  # name -> command; the hub reads them when it starts
        _i("advanced", "vibe.acp_fallback", "text"),
        _i("advanced", "vibe.acp_permissions", "choice", choices=["ask", "allow"]),
        _i("advanced", "vibe.gemini_model", "text"),
        _i("advanced", "vibe.budget_warn", "number"),
        _i("advanced", "vibe.budget_tight", "number"),
        _i("advanced", "vibe.budget_stop", "number"),
        _i("advanced", "vibe.max_listen_s", "number"),
        _i("advanced", "vibe.silence_stop_s", "number"),
        _i("advanced", "vibe.dictate_learn_after_s", "number", **r),
        _i("advanced", "vibe.dictate_learn_repeat", "int", **r),
        _i("advanced", "vibe.vocab_file", "text", **r),
        # keys: the app's two (accelerators such as Ctrl+F11) and the engine's (one key name each, held or tapped);
        # all of them work the moment they are saved
        _i("hotkeys", "hotkeys.shot", "accel"),
        _i("hotkeys", "vibe.ptt_key", "key"),
        _i("hotkeys", "vibe.dictate_key", "key"),
        _i("hotkeys", "vibe.dictate_raw_key", "key"),
        _i("hotkeys", "vibe.shot_key", "key"),
    ]
    return items


def schema() -> list[dict]:
    return _schema()


def explicit(cfg) -> list[str]:
    """The schema keys the user set: in settings.json or in config.toml (the rest are defaults). The app's UI
    language follows ui_lang only when it is set."""
    import tomllib

    try:
        raw = tomllib.loads((Path(cfg.data_dir) / "config.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    saved = read(cfg.data_dir)

    def in_toml(key: str) -> bool:
        node = raw
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return False
            node = node[part]
        return True

    return [i["key"] for i in _schema() if not i.get("app") and (i["key"] in saved or in_toml(i["key"]))]


def _path(data_dir: Path) -> Path:
    return Path(data_dir) / "settings.json"


def read(data_dir: Path) -> dict:
    try:
        data = json.loads(_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    if data.get("vibe.driver", DRIVERS[0]) not in DRIVERS:  # the next save drops it from the file too
        del data["vibe.driver"]
    return data


def apply(raw: dict, overrides: dict) -> dict:
    """``raw`` (parsed config.toml) with the dotted ``overrides`` applied; ``raw`` itself is not changed."""
    out = copy.deepcopy(raw)
    for key, value in overrides.items():
        parts = key.split(".")
        if parts[0] == "roles" and len(parts) == 3:
            targets = out.setdefault("roles", {}).setdefault(parts[1], [])
            if not targets:
                targets.append({"provider": "", "model": ""})
            targets[0][parts[2]] = value
            if parts[2] == "provider":  # a new provider brings its own endpoint and key variable
                targets[0].pop("base_url", None)
                targets[0].pop("api_key_env", None)
            continue
        node = out
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = value
    return out


def _vibe_fields() -> frozenset:
    """``[vibe]`` keys that are VibeSettings: the running sessions read them, and ``vibe.json`` keeps what the app
    changed (the tray's permission mode), above config.toml and settings.json (:func:`airvibe.vibe.load_settings`)."""
    from .vibe import VibeSettings

    return frozenset(VibeSettings.__dataclass_fields__)


def hotkeys(cfg) -> dict:
    """The app's global keys as they are now: name -> accelerator ("" = none)."""
    own = getattr(cfg, "hotkeys", None) or {}
    return {name: str(own.get(name, default) or "").strip() for name, default in HOTKEYS.items()}


def accelerator(key: str, value) -> str:
    """``value`` as an Electron accelerator ("ctrl + f11" -> "Ctrl+F11"); "" stays "" (no key)."""
    text = "".join(str(value or "").split())
    if not text:
        return ""
    *mods, last = text.split("+")
    if not last or last.lower() in _MODIFIERS or any(m.lower() not in _MODIFIERS for m in mods):
        raise ValueError(f"{key}: {value!r} is not a key like Ctrl+F11")
    last = last.upper() if len(last) == 1 or re.fullmatch(r"[fF]\d{1,2}", last) else last[0].upper() + last[1:]
    return "+".join([*dict.fromkeys(_MODIFIERS[m.lower()] for m in mods), last])


def values(cfg) -> dict:
    """The effective value of every schema key."""
    from .vibe import VibeStt, load_settings

    out = {}
    live = None  # VibeSettings as the engine loads them
    stt_defaults = VibeStt()
    for item in _schema():
        parts = item["key"].split(".")
        if item.get("app"):  # the app's own state: the window reads it from the app
            continue
        if parts[0] == "roles":
            targets = cfg.roles.get(parts[1]) or []
            out[item["key"]] = getattr(targets[0], parts[2]) if targets else ""
        elif parts[0] == "hotkeys":
            out[item["key"]] = hotkeys(cfg)[parts[1]]
        elif parts[0] == "stt":
            out[item["key"]] = getattr(cfg.stt, parts[1])
        elif item["key"] == "languages":  # unset: the default (airvibe.languages)
            from .languages import chosen

            out[item["key"]] = chosen(cfg)
        elif parts[0] == "overlay" and parts[1] in ("click_through", "click_through_apps", "game_click_through", "not_games"):
            from . import foreground

            read_ct = {"click_through": foreground.manual_on, "click_through_apps": foreground.apps,
                       "game_click_through": foreground.auto_on, "not_games": foreground.not_games}
            out[item["key"]] = read_ct[parts[1]](cfg)
        elif parts[0] == "overlay":  # its look (airvibe.overlay_look)
            from .overlay_look import look

            out[item["key"]] = look(cfg)[parts[1]]
        elif item["key"] == "vibe.overlay_done_max":
            from .vibe import overlay_done_max

            out[item["key"]] = overlay_done_max(cfg.vibe)
        elif item["key"] in ("vibe.announce", "vibe.mute_all"):
            out[item["key"]] = bool(cfg.vibe.get(parts[1], False))
        elif item["type"] == "level":  # a volume (airvibe.talk.Volumes)
            from .talk import MASTER, VOLUMES, volume

            out[item["key"]] = volume(cfg.vibe.get(parts[1]), dict([MASTER, *VOLUMES.values()])[parts[1]])
        elif parts[0] == "vibe" and parts[1].startswith("quiet_"):  # quiet hours (airvibe.talk.QuietHours)
            from .talk import QuietHours

            rule = QuietHours(lambda: cfg.vibe).snapshot()
            out[item["key"]] = rule["on"] if parts[1] == "quiet_hours" else rule[parts[1].removeprefix("quiet_")]
        elif parts[0] == "vibe" and parts[1].startswith("talk"):  # conversation mode (airvibe.talk.TalkSettings)
            from .talk import TalkSettings

            out[item["key"]] = getattr(TalkSettings.from_config(cfg.vibe), parts[1])
        elif parts[0] == "vibe" and parts[1] in _vibe_fields():
            live = live or load_settings(Path(cfg.data_dir), cfg.vibe)
            out[item["key"]] = getattr(live, parts[1])
        elif parts[0] == "vibe" and parts[1].startswith("notify"):  # airvibe.notify.Notifier
            from .notify import Notifier

            n = Notifier.from_config(cfg.vibe)
            out[item["key"]] = n.cmd if parts[1] == "notify_cmd" else n.away_s
        elif parts[0] == "vibe" and hasattr(stt_defaults, parts[1]):  # unset: the built-in default (airvibe.vibe.VibeStt)
            v = cfg.vibe.get(parts[1], getattr(stt_defaults, parts[1]))
            out[item["key"]] = list(v) if item["type"] == "list" else v
        elif parts[0] == "vibe":
            out[item["key"]] = getattr(cfg, parts[0]).get(parts[1], [] if item["type"] == "list" else "")
        else:
            out[item["key"]] = getattr(cfg, parts[0])
    return out


def _coerce(item: dict, value):
    t = item["type"]
    if t == "bool":
        return bool(value)
    if t == "range" or (t == "choice" and all(isinstance(c, int) for c in item["choices"])):
        # a slider (a whole number from min to max) or a choice of numbers
        try:
            n = float(value)
        except (TypeError, ValueError):
            n = math.nan
        if t == "choice" and n not in item["choices"]:
            raise ValueError(f"{item['key']}: {value!r} is not one of {item['choices']}")
        if t == "range" and not (math.isfinite(n) and item["min"] <= n <= item["max"]):
            raise ValueError(f"{item['key']}: {value!r} is not a number from {item['min']} to {item['max']}")
        return round(n)
    if t == "level":  # a volume: 0 to 1 (the window shows percent)
        try:
            n = float(value)
        except (TypeError, ValueError):
            n = math.nan
        if not 0 <= n <= 1:
            raise ValueError(f"{item['key']}: {value!r} is not a number from 0 to 1 (0.6 = 60 %)")
        return n
    if t == "auto_int":  # "auto", or a whole number from min to max
        text = str(value if value is not None else "").strip().lower() or "auto"
        if text != "auto" and not (text.isdecimal() and item["min"] <= int(text) <= item["max"]):
            raise ValueError(f"{item['key']}: {value!r} is not auto or a whole number from {item['min']} to {item['max']}")
        return text if text == "auto" else int(text)
    if t in ("number", "int"):
        try:
            n = float(value)
        except (TypeError, ValueError):
            n = math.nan
        if not math.isfinite(n):
            raise ValueError(f"{item['key']}: {value!r} is not a number")
        if t == "number":
            return n
        if n < 0 or n != int(n):  # a whole number >= 0
            raise ValueError(f"{item['key']}: {value!r} is not a whole number >= 0")
        return int(n)
    if t == "langs":  # languages ticked in the window: known codes, at least one
        items = [value] if isinstance(value, str) else value
        if not isinstance(items, (list, tuple)) or not items:
            raise ValueError(f"{item['key']}: pick at least one language")
        unknown = [x for x in items if x not in item["choices"]]
        if unknown:
            raise ValueError(f"{item['key']}: {unknown!r} are not among {item['choices']}")
        return [c for c in item["choices"] if c in items]
    if t == "apps":  # program names: without .exe, lower case, each once (airvibe.foreground.name)
        from .foreground import name

        items = [value] if isinstance(value, str) else value if isinstance(value, (list, tuple)) else []
        names = [name(n) for x in items for n in str(x).replace("，", ",").split(",")]
        return list(dict.fromkeys(n for n in names if n))
    if t == "agents":  # other coding agents through ACP: {name: the command that starts it}; "" drops one
        if isinstance(value, str):
            try:
                value = json.loads(value or "{}")
            except ValueError as e:
                raise ValueError(f"{item['key']}: not a JSON object of name -> command ({e})") from e
        if not isinstance(value, dict):
            raise ValueError(f"{item['key']}: not an object of name -> command")
        agents = {}
        for k, v in value.items():
            name = str(k).strip().lower()
            if not AGENT_NAME.fullmatch(name):
                raise ValueError(f"{item['key']}: {k!r} is not a name like dsh or my-agent (letters, digits, - and _)")
            cmd = " ".join(str(x) for x in v) if isinstance(v, (list, tuple)) else str(v or "").strip()
            if cmd:
                agents[name] = cmd
        return agents
    if t == "list":
        if isinstance(value, str):
            value = [x.strip() for x in value.replace("，", ",").split(",")]
        return [str(x).strip() for x in value if str(x).strip()]
    value = str(value).strip()
    if t == "time":  # a time of day, HH:MM
        if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", value):
            raise ValueError(f"{item['key']}: {value!r} is not a time like 09:00")
        return value.zfill(5)
    if t == "accel":  # one of the app's global keys
        return accelerator(item["key"], value)
    if t == "key":  # one key name as pynput reports it: shift_r, f14, pause, a
        value = value.lower()
        if not re.fullmatch(r"[a-z0-9_]*|\S", value):
            raise ValueError(f"{item['key']}: {value!r} is not one key name like shift_r, f14 or pause")
    if t == "choice" and value not in item["choices"]:
        raise ValueError(f"{item['key']}: {value!r} is not one of {item['choices']}")
    if item.get("dir") and value and not Path(value).is_dir():
        raise ValueError(f"{item['key']}: {value!r} is not a folder")
    return value


def save(data_dir: Path, changes: dict) -> list[str]:
    """Validate and store ``changes``; returns the changed keys that need an engine restart."""
    items = {i["key"]: i for i in _schema() if not i.get("app")}
    unknown = sorted(set(changes) - set(items))
    if unknown:
        raise ValueError(f"unknown settings: {', '.join(unknown)}")
    current = read(data_dir)
    restart = []
    live = {}  # VibeSettings fields: vibe.json too, or its older value would win at the next start
    for key, value in changes.items():
        value = _coerce(items[key], value)
        if current.get(key) != value and items[key].get("restart"):
            restart.append(key)
        current[key] = value
        section, _, name = key.partition(".")
        if section == "vibe" and name in _vibe_fields():
            live[name] = value
    _path(data_dir).write_text(json.dumps(current, ensure_ascii=False, indent=1), encoding="utf-8")
    if live:
        path = Path(data_dir) / "vibe.json"
        try:
            kept = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = {}
        kept = {**(kept if isinstance(kept, dict) else {}), **live}
        path.write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8")
    return restart
