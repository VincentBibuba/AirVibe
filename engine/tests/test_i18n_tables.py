"""The app's string tables (app/src/i18n): zh, zh-Hant, ja and en have the same keys, no empty words, the
same {placeholders} and the same shape of lists; and every key the code asks for is in them.

Runs in both builds: the public tree has <lang>.json only, this repository also <lang>.private.json (checked as a
set of its own, and merged for the code that uses them).
"""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
I18N = ROOT / "app" / "src" / "i18n"
LANGS = ("zh", "zh-Hant", "ja", "en")
PLACEHOLDER = re.compile(r"\{(\w+)\}")
KINDS = [k for k in ("", ".private") if (I18N / f"en{k}.json").exists()]
if not (I18N / "en.json").exists():
    pytest.skip("no string tables in this tree", allow_module_level=True)


def load(kind: str) -> dict:
    return {lang: json.loads((I18N / f"{lang}{kind}.json").read_text(encoding="utf-8")) for lang in LANGS}


def merged() -> dict:
    out = {lang: {} for lang in LANGS}
    for kind in KINDS:
        for lang, table in load(kind).items():
            out[lang].update(table)
    return out


def shape(v):
    return [shape(x) for x in v] if isinstance(v, list) else "s"


def strings(v):
    return [s for x in v for s in strings(x)] if isinstance(v, list) else [v]


@pytest.mark.parametrize("kind", KINDS)
def test_the_four_tables_have_the_same_keys_and_no_empty_words(kind):
    tables = load(kind)
    for lang in LANGS:
        assert sorted(tables[lang]) == sorted(tables["en"]), (lang, set(tables[lang]) ^ set(tables["en"]))
        empty = [k for k, v in tables[lang].items() if not all(isinstance(s, str) and s.strip() for s in strings(v))]
        assert empty == [], (lang, empty)


@pytest.mark.parametrize("kind", KINDS)
def test_placeholders_and_list_shapes_agree(kind):
    tables = load(kind)
    for key, en in tables["en"].items():
        for lang in LANGS:
            v = tables[lang][key]
            assert shape(v) == shape(en), (lang, key)
            assert ({p for s in strings(v) for p in PLACEHOLDER.findall(s)}
                    == {p for s in strings(en) for p in PLACEHOLDER.findall(s)}), (lang, key)


def code_files():
    yield from (ROOT / "app" / "src").rglob("*.js")


def test_every_key_the_code_asks_for_is_there():
    table = merged()["en"]
    prefixes = {k.rsplit(".", n)[0] for k in table for n in range(1, k.count(".") + 1)}
    known = set(table) | prefixes
    missing = []
    for f in code_files():
        js = f.read_text(encoding="utf-8")
        rel = f.relative_to(ROOT).as_posix()
        # t('tray.quit'), I('settings.ui.saved'), I18N.t('overlay.moreDone'), I18N.dict('overlay.talk')
        for m in re.finditer(r"\b(?:I18N\.t|I18N\.dict|I|t)\('([\w.:-]+)'", js):
            if "." in m.group(1) and m.group(1) not in known:
                missing.append(f"{rel}: {m.group(1)}")
        # the members of a table view: `const dt = I18N.dict('overlay.dictate')` ... dt.listening
        for m in re.finditer(r"\bconst (\w+) = I18N\.dict\('([\w.]+)'\)", js):
            var, prefix = m.groups()
            aliases = {var, *re.findall(rf"\bconst (\w+) = {var};", js)}
            for a in aliases:
                for w in set(re.findall(rf"(?<![\w.]){a}\.(\w+)", js)):
                    if f"{prefix}.{w}" not in known:
                        missing.append(f"{rel}: {prefix}.{w} ({a}.{w})")
    assert missing == []
