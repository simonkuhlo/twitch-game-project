import tomllib
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import BaseModel, ConfigDict, Field, JsonValue, SecretStr

from tg_manager.config_editor import ConfigEditor, ConfigSection, SaveRejectedError
from tg_manager.config_transfer import (
    HEADER,
    NO_HEADER,
    ConfigTransfer,
    ImportRejectedError,
    merge,
    parse,
    version_warnings,
)
from tg_manager.version import tgame_version
from tg_runtime import ConfigError, ConfigStore


class Card(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    power: int = 1


class Rarity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weight: int = 1


class Demo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = "demo"
    port: int = Field(default=80, ge=1)
    password: SecretStr | None = None
    tags: list[str] = []
    cards: list[Card] = []
    rarities: dict[str, Rarity] = {}


DEFAULTS = {"cards": [{"id": "a", "name": "A"}], "rarities": {"common": {"weight": 5}}}
SECTION = ConfigSection(
    key="features/demo",
    title="Demo",
    model=Demo,
    defaults=DEFAULTS,
    versions={"tg-feature-demo": "1.0"},
)
OTHER = ConfigSection(key="other", title="Other", model=Demo)
SECTIONS = {s.key: s for s in (SECTION, OTHER)}
FILE = """\
# my comment
name = "mine"
password = "in-the-wrong-file"
tags = ["x"]
"""


def no_check(_: Path) -> None:
    pass


@pytest.fixture
def config(tmp_path: Path) -> Path:
    config = tmp_path / "config"
    (config / "features").mkdir(parents=True)
    (config / "features" / "demo.toml").write_text(FILE, encoding="utf-8")
    (config / "features" / "demo.local.toml").write_text("port = 8000\n", encoding="utf-8")
    return config


def tools(config: Path) -> tuple[ConfigEditor, ConfigTransfer]:
    editor = ConfigEditor(ConfigStore(config, environ={}), {})
    return editor, ConfigTransfer(editor)


def header(**fields: Any) -> str:
    versions = {"tgame": tgame_version(), "tg-feature-demo": "1.0"}
    values = {"section": "features/demo", "versions": versions, **fields}
    inner = ", ".join(f"{k} = {_toml(v)}" for k, v in values.items())
    return f"{HEADER} = {{ {inner} }}\n"


def _toml(value: object) -> str:
    if isinstance(value, dict):
        items = cast(dict[str, object], value).items()
        return "{ " + ", ".join(f'"{k}" = {_toml(v)}' for k, v in items) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(_toml(v) for v in cast(list[object], value)) + "]"
    return f'"{value}"'


def as_dict(value: JsonValue) -> dict[str, Any]:
    assert isinstance(value, dict)
    return value


# --- merging -------------------------------------------------------------------------


def test_add_keeps_current_values_and_fills_in_what_is_missing():
    current: JsonValue = {"a": 1, "b": None, "t": {"x": 1}, "l": [1]}
    imported: JsonValue = {"a": 2, "b": 3, "c": 4, "t": {"x": 2, "y": 2}, "l": [2]}
    assert merge(current, imported, prefer_imported=False) == {
        "a": 1,
        "b": 3,  # None means unset: filled in
        "c": 4,
        "t": {"x": 1, "y": 2},
        "l": [1],  # a list without ids is one value
    }


def test_override_lets_the_file_win():
    current: JsonValue = {"a": 1, "t": {"x": 1, "z": 1}, "l": [1]}
    imported: JsonValue = {"a": 2, "t": {"x": 2}, "l": [2]}
    assert merge(current, imported, prefer_imported=True) == {
        "a": 2,
        "t": {"x": 2, "z": 1},
        "l": [2],
    }


def test_lists_of_tables_with_ids_merge_item_by_item():
    current: JsonValue = [{"id": "a", "v": 1, "extra": 1}, {"id": "b", "v": 1}]
    imported: JsonValue = [{"id": "c", "v": 2}, {"id": "a", "v": 2}]
    assert merge(current, imported, prefer_imported=False) == [
        {"id": "a", "v": 1, "extra": 1},
        {"id": "b", "v": 1},
        {"id": "c", "v": 2},
    ]
    assert merge(current, imported, prefer_imported=True) == [
        {"id": "a", "v": 2},  # replaced as a whole, not merged field by field
        {"id": "b", "v": 1},
        {"id": "c", "v": 2},
    ]
    assert merge([], imported, prefer_imported=False) == imported
    mixed: JsonValue = [{"id": "c"}, {"no_id": 1}]
    assert merge(current, mixed, prefer_imported=False) == current


def test_parse_splits_header_and_rejects_broken_files():
    head, body = parse(header() + "name = 'x'\n")
    assert head is not None
    assert head["section"] == "features/demo"
    assert body == {"name": "x"}
    assert parse("name = 'x'\n") == (None, {"name": "x"})
    with pytest.raises(ImportRejectedError, match="not valid TOML"):
        parse("name = ")
    with pytest.raises(ImportRejectedError, match="must be a table"):
        parse(f"{HEADER} = 1\n")


def test_version_warnings_name_packages_with_another_version():
    head = {"versions": {"tgame": "0.1.0", "tg-feature-demo": "0.9", "gone": "1"}}
    assert version_warnings(head, {"tgame": "0.1.0", "tg-feature-demo": "1.0"}) == [
        "Exported with tg-feature-demo 0.9, this is 1.0: check the result."
    ]
    assert version_warnings({}, {"tgame": "1"}) == []


# --- export --------------------------------------------------------------------------


def test_export_changes_has_the_file_values_without_secrets_and_overrides(config: Path):
    _, transfer = tools(config)
    text = transfer.export(SECTION, content="changes")
    assert text.startswith("# tgame settings export of features/demo")
    data = tomllib.loads(text)
    assert data.pop(HEADER) == {
        "format": 1,
        "content": "changes",
        "section": "features/demo",
        "versions": {"tgame": tgame_version(), "tg-feature-demo": "1.0"},
    }
    assert data == {"name": "mine", "tags": ["x"]}


def test_export_full_has_every_effective_value(config: Path):
    _, transfer = tools(config)
    data = tomllib.loads(transfer.export(SECTION, content="full"))
    del data[HEADER]
    assert data == {
        "name": "mine",
        "tags": ["x"],
        "cards": [{"id": "a", "name": "A", "power": 1}],
        "rarities": {"common": {"weight": 5}},
    }  # no port (set in demo.local.toml), no password, no nulls


def test_export_all_has_a_table_per_section_with_values(config: Path):
    _, transfer = tools(config)
    data = tomllib.loads(transfer.export_all(list(SECTIONS.values()), content="changes"))
    assert data[HEADER]["sections"] == ["features/demo"]  # "other" has no file
    assert data[HEADER]["versions"]["tg-feature-demo"] == "1.0"
    assert data["features/demo"] == {"name": "mine", "tags": ["x"]}


# --- import --------------------------------------------------------------------------


def test_import_add_adds_new_cards_and_keeps_existing_ones(config: Path):
    _, transfer = tools(config)
    text = (
        header()
        + """
name = "theirs"
[[cards]]
id = "a"
name = "Changed"
[[cards]]
id = "b"
name = "B"
"""
    )
    result = transfer.import_section(SECTION, text, "add")
    value = as_dict(result.value)
    assert value["name"] == "mine"
    assert [c["name"] for c in value["cards"]] == ["A", "B"]
    assert result.changed == [("cards",)]
    assert result.warnings == []
    assert result.replace is False

    value = as_dict(transfer.import_section(SECTION, text, "override").value)
    assert value["name"] == "theirs"
    assert [c["name"] for c in value["cards"]] == ["Changed", "B"]


def test_import_skips_secrets_and_overridden_values_with_a_warning(config: Path):
    _, transfer = tools(config)
    result = transfer.import_section(SECTION, header() + 'port = 1\npassword = "p"\n', "override")
    assert as_dict(result.value)["port"] == 8000
    assert result.changed == []
    assert result.warnings == [
        "password: secrets are not imported; put it in demo.local.toml",
        "port: set in demo.local.toml, which wins; not imported",
    ]


def test_import_checks_the_header(config: Path):
    _, transfer = tools(config)
    with pytest.raises(ImportRejectedError, match="export of 'other', not 'features/demo'"):
        transfer.import_section(SECTION, header(section="other"), "add")
    with pytest.raises(ImportRejectedError, match="Import all"):
        transfer.import_section(SECTION, f"{HEADER} = {{ sections = [] }}\n", "add")
    old = header(versions={"tgame": tgame_version(), "tg-feature-demo": "0.5"})
    assert transfer.import_section(SECTION, old, "add").warnings == [
        "Exported with tg-feature-demo 0.5, this is 1.0: check the result."
    ]
    assert transfer.import_section(SECTION, "", "add").warnings == [NO_HEADER]


def test_import_warns_about_another_release_not_another_commit():
    here = {"tgame": "0.5.0-3-gabc1234"}
    assert version_warnings({"versions": {"tgame": "0.5.0"}}, here) == []
    assert version_warnings({"versions": {"tgame": "0.4.0-1-gabc1234"}}, here) == [
        "Exported with tgame 0.4.0-1-gabc1234, this is 0.5.0-3-gabc1234: check the result."
    ]


def test_import_rejects_invalid_values_with_paths(config: Path):
    _, transfer = tools(config)
    with pytest.raises(ImportRejectedError) as raised:
        transfer.import_section(SECTION, "unknown = 1\n[[cards]]\nid = 'z'\n", "override")
    paths = [path for path, _ in raised.value.errors]
    assert ("unknown",) in paths
    assert ("cards", 1, "name") in paths


def test_replace_writes_a_new_file_and_keeps_secrets(config: Path):
    editor, transfer = tools(config)
    result = transfer.import_section(SECTION, header() + "port = 5\n[rarities.rare]\n", "replace")
    assert result.replace is True
    value = as_dict(result.value)
    assert value["name"] == "demo", "not in the file: back to the default"
    assert value["rarities"] == {"common": {"weight": 5}, "rare": {"weight": 1}}
    assert value["port"] == 8000, "the local file still wins"

    editor.save(SECTION, result.value, version=result.view.version, check=no_check, replace=True)
    written = (config / "features" / "demo.toml").read_text(encoding="utf-8")
    assert "my comment" not in written
    assert tomllib.loads(written) == {"password": "in-the-wrong-file", "rarities": {"rare": {}}}
    assert as_dict(editor.view(SECTION).value) == value


def test_import_all_previews_every_section_and_saves_them_together(config: Path):
    editor, transfer = tools(config)
    text = (
        f'{HEADER} = {{ sections = ["features/demo", "other", "gone"] }}\n'
        '["features/demo"]\nname = "a"\n'
        '[other]\nname = "b"\n'
        '[gone]\nname = "c"\n'
    )
    preview = transfer.import_all(SECTIONS, text, "override")
    assert [s.view.section.key for s in preview.sections] == ["features/demo", "other"]
    assert preview.warnings == ["gone: there is no such settings page here (not installed?)"]
    assert all(s.changed == [("name",)] for s in preview.sections)

    versions = {s.view.section.key: s.view.version for s in preview.sections}
    transfer.save_all(preview, versions, no_check)
    assert as_dict(editor.view(SECTION).value)["name"] == "a"
    assert as_dict(editor.view(OTHER).value)["name"] == "b"


def test_import_all_is_all_or_nothing(config: Path):
    editor, transfer = tools(config)
    with pytest.raises(ImportRejectedError) as raised:
        transfer.import_all(
            SECTIONS, '["features/demo"]\nname = "a"\n[other]\nport = 0\n', "override"
        )
    assert [path for path, _ in raised.value.errors] == [("other", "port")]
    with pytest.raises(ImportRejectedError, match="import it on that page"):
        transfer.import_all(SECTIONS, header(), "add")

    def failing(_: Path) -> None:
        raise ConfigError("broken")

    text = '["features/demo"]\nname = "a"\n[other]\nname = "b"\n'
    preview = transfer.import_all(SECTIONS, text, "override")
    with pytest.raises(SaveRejectedError, match="broken"):
        transfer.save_all(preview, {}, failing)
    assert not (config / "other.toml").exists()
    assert as_dict(editor.view(SECTION).value)["name"] == "mine"
