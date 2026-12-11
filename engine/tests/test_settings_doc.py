"""The settings documents follow the one settings schema (kanpe.settings_doc): the public tree carries
docs/agent/settings-reference.md, settings.schema.json and docs/<lang>/settings.md, and this test fails when one
of them differs from what the schema and the string tables give (run `python -m kanpe.settings_doc --write`)."""

import json
from pathlib import Path

import pytest

from kanpe import settings, settings_doc

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_TREE = (ROOT / "docs" / "agent").is_dir()


@pytest.mark.skipif(not PUBLIC_TREE, reason="the generated documents are written when the public tree is exported")
def test_the_generated_documents_match_the_schema():
    assert settings_doc.differ(ROOT) == []


def test_every_public_setting_is_in_every_document(tmp_path):
    (tmp_path / "app" / "src").mkdir(parents=True)
    import shutil

    shutil.copytree(ROOT / "app" / "src" / "i18n", tmp_path / "app" / "src" / "i18n")
    assert settings_doc.write(tmp_path)
    assert settings_doc.differ(tmp_path) == []
    rows = settings_doc.public_rows()
    ref = (tmp_path / "docs" / "agent" / "settings-reference.md").read_text(encoding="utf-8")
    schema = json.loads((tmp_path / "docs" / "agent" / "settings.schema.json").read_text(encoding="utf-8"))
    for i in rows:
        assert f"`{i['key']}`" in ref
        if not i.get("app"):
            assert i["key"] in schema["properties"]
    assert not any(i.get("builds") == "private" for i in rows)
    assert set(schema["properties"]) <= {i["key"] for i in settings.schema()}
    # the three user pages have the same headings and table rows (tools/check_docs_i18n.py checks the same)
    shapes = set()
    for lang in settings_doc.LANGS:
        text = (tmp_path / "docs" / lang / "settings.md").read_text(encoding="utf-8")
        shapes.add((text.count("\n## "), text.count("\n| ")))
        assert all(f"../{o}/settings.md" in text.splitlines()[0] for o in settings_doc.LANGS if o != lang)
    assert len(shapes) == 1


def test_a_changed_document_is_found(tmp_path):
    (tmp_path / "app" / "src").mkdir(parents=True)
    import shutil

    shutil.copytree(ROOT / "app" / "src" / "i18n", tmp_path / "app" / "src" / "i18n")
    settings_doc.write(tmp_path)
    p = tmp_path / "docs" / "agent" / "settings-reference.md"
    p.write_text(p.read_text(encoding="utf-8") + "| `made.up` | bool |\n", encoding="utf-8")
    assert settings_doc.differ(tmp_path) == ["docs/agent/settings-reference.md"]
    assert settings_doc.main(["--check", str(tmp_path)]) == 1


def test_the_json_schema_takes_what_the_cli_takes():
    schema = json.loads(settings_doc.json_schema())
    p = schema["properties"]
    assert p["overlay.opacity"]["minimum"] == 30 and p["overlay.opacity"]["maximum"] == 100
    assert "auto" in p["vibe.permission_mode"]["enum"] and p["vibe.permission_mode"]["default"] == "auto"
    assert p["stt.engine"]["x-restart"] is True and p["vibe.wake_words"]["type"] == "array"
