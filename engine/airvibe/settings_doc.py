"""The settings documents, generated from the one settings schema (:func:`airvibe.settings.schema`).

    python -m airvibe.settings_doc --write [ROOT]   # write them under ROOT (default: this repository)
    python -m airvibe.settings_doc --check [ROOT]   # exit 1 and name the files that differ from the schema

* ``docs/agent/settings-reference.md``: for agents, every key with its type, default, values, whether it needs a
  restart, the settings window's label (English) and what it changes.
* ``docs/agent/settings.schema.json``: the same as a JSON Schema of ``settings.json``.
* ``docs/<lang>/settings.md`` (en, zh-CN, ja): for users, the settings window section by section in plain
  words, from the app's string tables (``app/src/i18n``).

The tests fail when a file differs from what the schema gives (tests/test_settings_doc.py).
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LANGS = {"en": "en", "zh-CN": "zh", "ja": "ja"}  # docs folder -> app/src/i18n table
GENERATED = "<!-- generated from the settings schema and app/src/i18n by `python -m airvibe.settings_doc --write`; do not edit -->"

# the few words of the user pages that are not in the app's tables
WORDS = {
    "en": {"title": "Every setting in the settings window",
           "intro": "Open the settings window with the ⚙ button on the overlay or from the tray icon. Every change is "
                    "saved at once; a few take effect after AirVibe restarts (marked below). The search box at the top "
                    "finds a setting by any word of its name or description. Prefer to ask your AI? See the "
                    "[user guide](user-guide.md#ask-your-ai-to-change-it).",
           "setting": "Setting", "what": "What it does", "choices": "Choices", "range": "From {min} to {max}{unit}",
           "restart": "Takes effect after a restart.", "app": "A switch of the running app."},
    "zh-CN": {"title": "设置窗口里的每一项",
              "intro": "点浮窗上的 ⚙ 按钮或托盘图标打开设置窗口。每一项改完立刻保存；少数几项要重启 AirVibe 才生效（下面有标注）。"
                       "窗口顶部的搜索框可以按名称或说明里的任何词查找。想让 AI 帮你改？看"
                       "[使用说明](user-guide.md#让你的-ai-帮你改)。",
              "setting": "设置", "what": "作用", "choices": "可选", "range": "{min} 到 {max}{unit}",
              "restart": "重启后生效。", "app": "正在运行的程序的开关。"},
    "ja": {"title": "設定画面の全項目",
           "intro": "オーバーレイの ⚙ ボタンかトレイアイコンから設定画面を開きます。変更はすぐ保存され、いくつかは AirVibe "
                    "の再起動後に有効になります（下に印があります）。上の検索欄で名前や説明のどの言葉でも探せます。AI "
                    "に変えてもらうなら[使い方](user-guide.md#ai-に変えてもらう)を見てください。",
           "setting": "設定", "what": "内容", "choices": "選択肢", "range": "{min}〜{max}{unit}",
           "restart": "再起動後に有効。", "app": "起動中のアプリのスイッチ。"},
}


def public_rows(schema: list[dict] | None = None) -> list[dict]:
    from . import settings

    return schema if schema is not None else settings.schema()


def tables(root: Path = ROOT) -> dict[str, dict]:
    out = {}
    for doc, table in LANGS.items():
        path = root / "app" / "src" / "i18n" / f"{table}.json"
        out[doc] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return out


def defaults() -> dict:
    """Every key's value without config.toml or settings.json."""
    from . import settings
    from .config import load_config

    with tempfile.TemporaryDirectory() as d:
        return settings.values(load_config(Path(d)))


def _depends_on_system(item: dict) -> bool:
    """The default comes from this computer's language: not written into the documents."""
    return item["type"] == "langs" or (item.get("follows") == "languages" and item["type"] == "choice")


def _sentence(text: str, lang: str) -> str:
    """``text`` ending in a full stop (。 in Chinese and Japanese)."""
    text = text.strip()
    if not text or text[-1] in ".。!！?？":
        return text
    return text + ("." if lang == "en" else "。")


def _cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _code(value) -> str:
    if isinstance(value, bool):
        value = "true" if value else "false"
    elif isinstance(value, (list, dict)):
        value = json.dumps(value, ensure_ascii=False)
    elif value is None:
        value = ""
    text = str(value)
    return f"`{text}`" if text else '`""`'


def _values(item: dict) -> str:
    t = item["type"]
    if t == "range":
        return f"{item['min']} to {item['max']}, step {item.get('step', 1)}{(' ' + item['unit']) if item.get('unit') else ''}"
    if t == "level":
        return "0 to 1 (0.6 = 60 %)"
    if t == "auto_int":
        return f"`auto`, or {item['min']} to {item['max']}"
    if t in ("choice", "langs"):
        return ", ".join(_code(c) for c in item["choices"])
    return {"bool": "true / false", "int": "whole number ≥ 0", "number": "number", "list": "list of text",
            "apps": "list of program names (no .exe)", "agents": "name -> command (`vibe.acp_agents.<name>` sets one)", "key": "one key name (shift_r, f14, pause, a...)",
            "accel": "a shortcut like Ctrl+F12, or empty", "time": "a time of day, HH:MM",
            "text": "a folder" if item.get("dir") else "text"}.get(t, t)


def reference(schema: list[dict] | None = None, root: Path = ROOT, default: dict | None = None) -> str:
    rows = public_rows(schema)
    default = default if default is not None else defaults()
    en = tables(root)["en"]
    lines = [GENERATED, "", "# Settings reference", "",
             ("Every setting of the settings window, for agents and scripts. Read and change them with "
             "`airvibe config` ([tuning](tuning.md)) or the local API (`GET` / `PUT /settings`, [map](../../AGENT_GUIDE.md)). "
             "Values are stored in `settings.json` in the data folder (`airvibe config path`), above `config.toml`. "
             "Restart = the engine reads it only when it starts; all others apply at once."), ""]
    groups = list(dict.fromkeys(i["group"] for i in rows))
    for g in groups:
        lines += [f"## {g}: {en.get(f'settings.group.{g}', g)}", "", en.get(f"settings.group.{g}.about", ""), "",
                  "| Key | Type | Default | Values | Restart | Window label | What it changes |",
                  "|---|---|---|---|---|---|---|"]
        for i in rows:
            if i["group"] != g:
                continue
            k = i["key"]
            if i.get("app"):
                d, restart = "(app state)", ""
            else:
                d = "the system's language(s)" if _depends_on_system(i) else _code(default.get(k))
                restart = "yes" if i.get("restart") else ""
            label = en.get(f"settings.key.{k}", "")
            hint = en.get(f"settings.key.{k}.hint", "")
            if i.get("app"):
                hint = (hint + " " if hint else "") + "(A state of the running app: switch it in the app, not with `airvibe config`.)"
            lines.append(f"| `{k}` | {i['type']} | {_cell(d)} | {_cell(_values(i))} | {restart} | {_cell(label)} | "
                         f"{_cell(hint)} |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def json_schema(schema: list[dict] | None = None, root: Path = ROOT, default: dict | None = None) -> str:
    rows = [i for i in public_rows(schema) if not i.get("app")]
    default = default if default is not None else defaults()
    en = tables(root)["en"]
    props = {}
    for i in rows:
        k, t = i["key"], i["type"]
        p: dict = {}
        if t == "bool":
            p["type"] = "boolean"
        elif t == "int":
            p.update(type="integer", minimum=0)
        elif t == "number":
            p["type"] = "number"
        elif t == "level":
            p.update(type="number", minimum=0, maximum=1)
        elif t == "range":
            p.update(type="integer", minimum=i["min"], maximum=i["max"])
        elif t == "auto_int":
            p["anyOf"] = [{"const": "auto"}, {"type": "integer", "minimum": i["min"], "maximum": i["max"]}]
        elif t == "choice":
            p["enum"] = list(i["choices"])
        elif t == "langs":
            p.update(type="array", items={"enum": list(i["choices"])}, minItems=1, uniqueItems=True)
        elif t in ("list", "apps"):
            p.update(type="array", items={"type": "string"})
        elif t == "agents":
            p.update(type="object", additionalProperties={"type": "string"})
        else:
            p["type"] = "string"
        if not _depends_on_system(i):
            p["default"] = default.get(k)
        label, hint = en.get(f"settings.key.{k}", ""), en.get(f"settings.key.{k}.hint", "")
        p["title"] = label or k
        if hint:
            p["description"] = hint
        p["x-group"] = i["group"]
        p["x-restart"] = bool(i.get("restart"))
        props[k] = p
    doc = {"$schema": "https://json-schema.org/draft/2020-12/schema",
           "title": "AirVibe settings.json",
           "description": "Generated from airvibe.settings.schema(); `airvibe config set` validates the same way.",
           "type": "object", "additionalProperties": False, "properties": props}
    return json.dumps(doc, ensure_ascii=False, indent=1) + "\n"


def user_page(lang: str, schema: list[dict] | None = None, root: Path = ROOT) -> str:
    rows = public_rows(schema)
    t = tables(root)[lang]
    w = WORDS[lang]
    names = {"en": "English", "zh-CN": "简体中文", "ja": "日本語"}
    switch = " · ".join(f"**{names[x]}**" if x == lang else f"[{names[x]}](../{x}/settings.md)" for x in LANGS)
    lines = [switch, "", GENERATED, "", f"# {w['title']}", "", w["intro"], ""]
    for g in dict.fromkeys(i["group"] for i in rows):
        mine = [i for i in rows if i["group"] == g]
        blocks = all(i.get("sub") for i in mine)  # a section that is only blocks: a table per block, as in the window
        head = [f"| {w['setting']} | {w['what']} |", "|---|---|"]
        lines += [f"## {t.get(f'settings.group.{g}', g)}", "", t.get(f"settings.group.{g}.about", ""), "", *([] if blocks else head)]
        sub = ""
        for i in mine:
            if blocks and i["sub"] != sub:
                lines += [""] if sub else []
                sub = i["sub"]
                lines += [f"### {t.get(f'settings.sub.{sub}', sub)}", "", t.get(f"settings.sub.{sub}.about", ""), "", *head]
            k = i["key"]
            parts = [t.get(f"settings.key.{k}.hint", "")]
            if i["type"] == "choice" and not i.get("names"):
                parts.append(f"{w['choices']}: " + " / ".join(t.get(f"settings.choice.{k}:{c}") or str(c)
                                                             for c in i["choices"]))
            elif i["type"] == "level":
                parts.append(w["range"].format(min=0, max=100, unit=" %" if lang == "en" else "%"))
            elif i["type"] == "range":
                unit = (" " if lang == "en" else "") + i.get("unit", "") if i.get("unit") else ""
                parts.append(w["range"].format(min=i["min"], max=i["max"], unit=unit))
            if i.get("restart"):
                parts.append(w["restart"])
            if i.get("app"):
                parts.append(w["app"])
            text = (" " if lang == "en" else "").join(_sentence(x, lang) for x in parts if x)
            lines.append(f"| **{_cell(t.get(f'settings.key.{k}', k))}** | {_cell(text.strip())} |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def files(root: Path = ROOT, schema: list[dict] | None = None) -> dict[str, str]:
    """Relative path -> the text the schema gives."""
    default = defaults()
    out = {"docs/agent/settings-reference.md": reference(schema, root, default),
           "docs/agent/settings.schema.json": json_schema(schema, root, default)}
    for lang in LANGS:
        out[f"docs/{lang}/settings.md"] = user_page(lang, schema, root)
    return out


def write(root: Path = ROOT) -> list[str]:
    done = []
    for rel, text in files(root).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        done.append(rel)
    return done


def differ(root: Path = ROOT) -> list[str]:
    """The generated files that are missing or differ from what the schema gives now."""
    out = []
    for rel, text in files(root).items():
        path = root / rel
        if not path.exists() or path.read_text(encoding="utf-8").replace("\r\n", "\n") != text:
            out.append(rel)
    return out


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    mode = "--check"
    if argv and argv[0] in ("--write", "--check"):
        mode = argv.pop(0)
    root = Path(argv[0]).resolve() if argv else ROOT
    if mode == "--write":
        for rel in write(root):
            print(f"wrote {rel}")
        return 0
    bad = differ(root)
    for rel in bad:
        print(f"{rel}: differs from the settings schema; run: python -m airvibe.settings_doc --write")
    print("settings documents: " + ("ok" if not bad else f"{len(bad)} out of date"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
