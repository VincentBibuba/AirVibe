"""``airvibe config``: every setting of the settings window, read and changed from a terminal.

    airvibe config list [--json] [--group G]     every setting: value, default, whether you set it
    airvibe config get KEY [--json]              one value (plain text; --json: a JSON object)
    airvibe config set KEY VALUE... [--offline]  validated against the schema; applied to the running engine
    airvibe config reset KEY [--offline]         back to the default (or config.toml's value)
    airvibe config path [--json]                 where settings.json, config.toml, the token and the logs are
    airvibe config clear-dictation-log           delete dictation_log.jsonl (what was heard and typed)

One source: the rows of :func:`airvibe.settings.schema` (the settings window shows the same ones). A change goes
through ``PUT /settings`` when the engine runs (it applies at once, like a change in the window), else straight
into ``settings.json`` (the engine reads it when it starts). ``--offline`` always writes the file.

Exit codes: 0 done; 1 an error (the engine refused, a file could not be written); 2 an unknown key or a value
the schema does not take. With ``--json`` the result is one JSON object on stdout, errors included.
"""

from __future__ import annotations

import json
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from . import settings
from .config import load_config, open_local

TRUE = {"true", "on", "yes", "1"}
FALSE = {"false", "off", "no", "0"}


class ConfigError(Exception):
    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


def rows() -> dict[str, dict]:
    """The schema rows a terminal can change: every row except the running app's own states (``app.*``)."""
    return {i["key"]: i for i in settings.schema() if not i.get("app")}


def row(key: str) -> dict:
    items = rows()
    if key in items:
        return items[key]
    if any(i["key"] == key for i in settings.schema()):
        raise ConfigError(f"{key} is a state of the running app, not a saved setting: switch it in the app "
                          "(overlay, tray or settings window)", 2)
    near = [k for k in items if key.split(".")[-1] in k]
    raise ConfigError(f"unknown setting {key!r}" + (f" (did you mean {', '.join(near[:3])}?)" if near else "")
                      + "; `airvibe config list` shows them all", 2)


AGENT_PREFIX = "vibe.acp_agents."  # `airvibe config set vibe.acp_agents.dsh "dsh --profile acp"`: one agent


def _agent(key: str) -> str:
    """The agent's name of a ``vibe.acp_agents.<name>`` key ("" for any other key)."""
    if not key.startswith(AGENT_PREFIX):
        return ""
    name = key[len(AGENT_PREFIX):].strip().lower()
    if not settings.AGENT_NAME.fullmatch(name):
        raise ConfigError(f"{key}: {name!r} is not a name like dsh or my-agent (letters, digits, - and _)", 2)
    return name


def _agents_with(cfg, name: str, command: str) -> dict:
    """The configured agents (config.toml and settings.json) with ``name`` set to ``command`` ("" removes it)."""
    agents = dict(settings.values(cfg).get("vibe.acp_agents") or {})
    if command:
        agents[name] = command
    else:
        agents.pop(name, None)
    return agents


def defaults() -> dict:
    """Every setting's value with no config.toml and no settings.json."""
    with tempfile.TemporaryDirectory() as d:
        return settings.values(load_config(Path(d)))


def parse(item: dict, words: list[str]):
    """The command line's words as the value the schema expects (then :func:`airvibe.settings._coerce` checks it)."""
    t = item["type"]
    text = " ".join(words).strip()
    if t == "bool":
        if text.lower() in TRUE:
            return True
        if text.lower() in FALSE:
            return False
        raise ConfigError(f"{item['key']}: {text!r} is not true or false (on/off, yes/no, 1/0)", 2)
    if t == "agents":
        try:
            value = json.loads(text or "{}")
        except ValueError as e:
            raise ConfigError(f"{item['key']}: a JSON object of name -> command, or set one agent with "
                              f"`airvibe config set {AGENT_PREFIX}<name> \"<command>\"` ({e})", 2) from e
        return value
    if t in ("list", "langs", "apps"):
        if text.startswith("["):
            try:
                value = json.loads(text)
            except ValueError as e:
                raise ConfigError(f"{item['key']}: not a JSON list ({e})", 2) from e
            if not isinstance(value, list):
                raise ConfigError(f"{item['key']}: not a JSON list", 2)
            return value
        if text in ("", "[]"):
            return []
        text = text.replace("，", ",")
        if "," in text:  # "a, b c" -> ["a", "b c"]; without commas each word is one item
            return [x.strip() for x in text.split(",") if x.strip()]
        return [w.strip() for w in words if w.strip()]
    return text


def check(item: dict, value):
    try:
        return settings._coerce(item, value)
    except ValueError as e:
        raise ConfigError(str(e), 2) from e


def _api(cfg, method: str, path: str, body: dict | None = None, timeout: float = 5.0):
    token = (Path(cfg.data_dir) / "api-token").read_text(encoding="utf-8").strip()
    req = urllib.request.Request(f"http://127.0.0.1:{cfg.api_port}{path}", method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"x-airvibe-token": token, "content-type": "application/json"})
    with open_local(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def running(cfg) -> bool:
    """An AirVibe engine answers on this data folder's port (and its token file is there)."""
    if not (Path(cfg.data_dir) / "api-token").exists():
        return False
    try:
        with open_local(f"http://127.0.0.1:{cfg.api_port}/health", timeout=1.5) as r:
            return bool(json.loads(r.read() or b"{}").get("ok"))
    except (OSError, ValueError):
        return False


def _put(cfg, values: dict) -> dict:
    try:
        return _api(cfg, "PUT", "/settings", {"values": values})
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        try:
            detail = json.loads(detail).get("detail", detail)
        except ValueError:
            pass
        raise ConfigError(f"the engine refused it: {detail}", 2 if e.code == 400 else 1) from e
    except OSError as e:
        raise ConfigError(f"the engine did not answer: {e}") from e


def info(key: str, cfg=None, values: dict | None = None, default: dict | None = None) -> dict:
    name = _agent(key)
    if name:  # one agent of vibe.acp_agents
        cfg = cfg or load_config()
        agents = (values if values is not None else settings.values(cfg)).get("vibe.acp_agents") or {}
        return {"key": key, "value": agents.get(name, ""), "default": "", "set": name in agents, "type": "text",
                "group": "advanced", "restart": True}
    item = row(key)
    cfg = cfg or load_config()
    values = values if values is not None else settings.values(cfg)
    default = default if default is not None else defaults()
    return {"key": key, "value": values.get(key), "default": default.get(key), "set": key in settings.explicit(cfg),
            "type": item["type"], "group": item["group"], "restart": bool(item.get("restart"))}


def do_set(key: str, words: list[str], offline: bool = False) -> dict:
    name = _agent(key)
    cfg = load_config()
    if name:  # one agent: the whole table goes, with this name changed
        key, words = "vibe.acp_agents", [json.dumps(_agents_with(cfg, name, " ".join(words).strip()))]
    item = row(key)
    value = check(item, parse(item, words))
    if not offline and running(cfg):
        res = _put(cfg, {key: value})
        restart = key in (res.get("restart") or [])
        return {"ok": True, "key": key, "value": (res.get("values") or {}).get(key, value), "applied": "engine",
                "restart_needed": restart}
    Path(cfg.data_dir).mkdir(parents=True, exist_ok=True)
    settings.save(cfg.data_dir, {key: value})
    return {"ok": True, "key": key, "value": value, "applied": "file", "restart_needed": False,
            "note": "the engine is not running: it reads settings.json when it starts"}


def _drop(data_dir: Path, key: str) -> bool:
    """Remove ``key`` from settings.json (and a [vibe] value the sessions keep in vibe.json); True if it was there."""
    path = Path(data_dir) / "settings.json"
    saved = settings.read(data_dir)
    was = key in saved
    if was:
        saved.pop(key)
        path.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
    section, _, name = key.partition(".")
    vj = Path(data_dir) / "vibe.json"
    if section == "vibe" and vj.exists():
        try:
            kept = json.loads(vj.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = None
        if isinstance(kept, dict) and name in kept:
            kept.pop(name)
            vj.write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8")
            was = True
    return was


def do_reset(key: str, offline: bool = False) -> dict:
    """The value set in the window (settings.json) goes; config.toml's value, else the default, applies again.
    ``vibe.acp_agents.<name>``: that agent is removed."""
    if _agent(key):
        return do_set(key, [], offline=offline)
    item = row(key)
    cfg = load_config()
    was = _drop(cfg.data_dir, key)
    after = settings.values(load_config(cfg.data_dir)).get(key)
    if not offline and running(cfg):
        # the running engine takes the value as a change (it applies at once), then the override goes again so
        # the key is no longer "set" (the engine re-reads settings.json at every change)
        try:
            _put(cfg, {key: after})
        except ConfigError:
            _put(cfg, {})  # a value the window could not save (an empty choice): the engine reloads the files
        _drop(cfg.data_dir, key)
        return {"ok": True, "key": key, "value": after, "was_set": was, "applied": "engine",
                "restart_needed": bool(item.get("restart"))}
    return {"ok": True, "key": key, "value": after, "was_set": was, "applied": "file", "restart_needed": False}


def paths(cfg=None) -> dict:
    cfg = cfg or load_config()
    d = Path(cfg.data_dir)
    return {"data_dir": str(d), "settings_json": str(d / "settings.json"), "config_toml": str(d / "config.toml"),
            "vibe_json": str(d / "vibe.json"), "api_token": str(d / "api-token"),
            "dictation_log": str(d / "dictation_log.jsonl"), "vocabulary": str(d / "vocabulary.json"),
            "port": cfg.api_port, "api": f"http://127.0.0.1:{cfg.api_port}", "engine_running": running(cfg)}


def clear_dictation_log(cfg=None) -> dict:
    cfg = cfg or load_config()
    path = Path(cfg.data_dir) / "dictation_log.jsonl"
    lines = 0
    if path.exists():
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = sum(1 for _ in f)
        path.unlink()
    return {"ok": True, "path": str(path), "removed_lines": lines}


def _plain(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return "" if value is None else str(value)


def add_parser(sub) -> None:
    cp = sub.add_parser("config", help="read and change any setting of the settings window (for scripts and agents)")
    cs = cp.add_subparsers(dest="action", required=True)
    p = cs.add_parser("list", help="every setting: value, default, whether you set it")
    p.add_argument("--json", action="store_true")
    p.add_argument("--group", help="only one section of the settings window (general, vibe, dictate, ...)")
    p = cs.add_parser("get", help="one setting's value")
    p.add_argument("key")
    p.add_argument("--json", action="store_true")
    p = cs.add_parser("set", help="change a setting (validated; the running engine applies it at once)")
    p.add_argument("key")
    p.add_argument("value", nargs="*", help="the value; a list: \"a, b c\" (commas), several words (one item each) or a JSON list; "
                   "an ACP agent: vibe.acp_agents.<name> \"<command>\"")
    p.add_argument("--offline", action="store_true", help="write settings.json even when the engine runs")
    p.add_argument("--json", action="store_true")
    p = cs.add_parser("reset", help="back to the default (or to config.toml's value)")
    p.add_argument("key")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--json", action="store_true")
    p = cs.add_parser("path", help="where the settings, the token and the logs are")
    p.add_argument("--json", action="store_true")
    p = cs.add_parser("clear-dictation-log", help="delete the dictation log (what was heard and typed)")
    p.add_argument("--json", action="store_true")


def main(args) -> int:
    as_json = getattr(args, "json", False)
    try:
        if args.action == "list":
            cfg = load_config()
            values, default, mine = settings.values(cfg), defaults(), set(settings.explicit(cfg))
            out = [{"key": k, "value": values.get(k), "default": default.get(k), "set": k in mine, "type": i["type"],
                    "group": i["group"], "restart": bool(i.get("restart"))}
                   for k, i in rows().items() if not args.group or i["group"] == args.group]
            if as_json:
                print(json.dumps(out, ensure_ascii=False, indent=1))
            else:
                width = max((len(r["key"]) for r in out), default=0)
                for r in out:
                    print(f"{r['key']:<{width}}  {_plain(r['value'])}{'  (set)' if r['set'] else ''}")
            return 0
        if args.action == "get":
            r = info(args.key)
            print(json.dumps(r, ensure_ascii=False) if as_json else _plain(r["value"]))
            return 0
        if args.action == "set":
            r = do_set(args.key, args.value, offline=args.offline)
        elif args.action == "reset":
            r = do_reset(args.key, offline=args.offline)
        elif args.action == "path":
            r = paths()
            if not as_json:
                for k, v in r.items():
                    print(f"{k}: {_plain(v)}")
                return 0
        else:
            r = clear_dictation_log()
        if as_json:
            print(json.dumps(r, ensure_ascii=False))
        elif args.action in ("set", "reset"):
            where = "applied by the running engine" if r["applied"] == "engine" else "saved in settings.json"
            print(f"{r['key']} = {_plain(r['value'])}  ({where}"
                  + ("; restart AirVibe for it to take effect" if r.get("restart_needed") else "") + ")")
        else:
            print(f"removed {r['path']} ({r['removed_lines']} line(s))" if r["removed_lines"] else
                  f"nothing to remove ({r['path']} does not exist)")
        return 0
    except ConfigError as e:
        if as_json:
            print(json.dumps({"ok": False, "error": str(e), "code": e.code}, ensure_ascii=False))
        else:
            print(f"error: {e}", file=sys.stderr)
        return e.code
    except OSError as e:
        if as_json:
            print(json.dumps({"ok": False, "error": str(e), "code": 1}, ensure_ascii=False))
        else:
            print(f"error: {e}", file=sys.stderr)
        return 1
