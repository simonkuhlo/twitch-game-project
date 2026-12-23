from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast, get_args

import pytest
import tomlkit
from pydantic import BaseModel, ConfigDict, Field, JsonValue, SecretStr

from tg_contracts import ChannelPointTrigger
from tg_manager.config_editor import (
    ConfigEditor,
    ConfigPath,
    ConfigSection,
    SaveRejectedError,
    SectionView,
    StaleVersionError,
    apply_change,
    diff,
    leaf_paths,
    secret_paths,
)
from tg_manager.manager import manager_section
from tg_manager.system import build_system, config_sections
from tg_runtime import ConfigError, ConfigStore, discover_features


class Inner(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: int = Field(default=1, ge=0)
    token: SecretStr | None = None


class Demo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = "demo"
    port: int = Field(default=80, ge=1)
    tags: list[str] = []
    inner: Inner = Inner()
    table: dict[str, Inner] = {}


SECTION = ConfigSection(key="demo", title="Demo", model=Demo)
FILE = """\
# A comment that must survive
name = "mine"  # and this one
port = 80

[inner]
level = 2
"""


def values(view: SectionView) -> dict[str, Any]:
    return cast(dict[str, Any], view.value)


def no_check(_: Path) -> None:
    pass


@pytest.fixture
def config(tmp_path: Path) -> Path:
    config = tmp_path / "config"
    config.mkdir()
    (config / "demo.toml").write_text(FILE, encoding="utf-8")
    return config


def editor(config: Path, environ: dict[str, str] | None = None) -> ConfigEditor:
    environ = environ or {}
    return ConfigEditor(ConfigStore(config, environ=environ), environ)


def edited(config: Path, **changes: Any) -> tuple[ConfigEditor, dict[str, Any], str]:
    ed = editor(config)
    view = ed.view(SECTION)
    return ed, {**values(view), **changes}, view.version


# --- pure helpers ---------------------------------------------------------------


def test_diff_compares_tables_by_key_and_lists_as_a_whole():
    old: JsonValue = {"a": 1, "t": {"x": 1, "y": 2}, "l": [1, 2], "gone": 3}
    new: JsonValue = {"a": 1, "t": {"x": 1, "y": 5, "z": 0}, "l": [1, 2, 3]}

    assert diff(old, new) == [
        (("t", "y"), 5),
        (("t", "z"), 0),
        (("l",), [1, 2, 3]),
        (("gone",), None),
    ]


def test_ints_and_equal_floats_are_no_change():
    assert diff({"seconds": 5.0}, {"seconds": 5}) == []


def test_apply_change_keeps_comments_and_creates_tables():
    document = tomlkit.parse(FILE)
    apply_change(document, ("port",), 81)
    apply_change(document, ("table", "a", "level"), 3)

    text = tomlkit.dumps(document)
    assert "# A comment that must survive" in text
    assert 'name = "mine"  # and this one' in text
    assert "port = 81" in text
    assert tomlkit.parse(text)["table"] == {"a": {"level": 3}}


def test_none_deletes_and_prunes_empty_tables():
    document = tomlkit.parse(FILE)
    apply_change(document, ("inner", "level"), None)
    apply_change(document, ("not", "there"), None)

    assert "inner" not in document
    assert "not" not in document


def test_nulls_inside_written_values_are_left_out():
    document = tomlkit.document()
    apply_change(document, ("items",), [{"id": "a", "image": None}, {"id": "b", "image": "b.png"}])
    assert document.unwrap() == {"items": [{"id": "a"}, {"id": "b", "image": "b.png"}]}


def test_leaf_and_secret_paths():
    assert leaf_paths({"a": 1, "t": {"b": 2, "empty": {}}}) == [("a",), ("t", "b"), ("t", "empty")]
    assert secret_paths(Demo) == [("inner", "token")]


# --- reading ----------------------------------------------------------------------


def test_view_shows_effective_values_and_overrides(config: Path):
    (config / "demo.local.toml").write_text("port = 8080\n", encoding="utf-8")
    view = editor(config, {"TGAME_DEMO__INNER__LEVEL": "7"}).view(SECTION)

    assert values(view)["name"] == "mine"
    assert values(view)["port"] == 8080
    assert values(view)["inner"]["level"] == 7
    assert values(view)["tags"] == [], "defaults are filled in"
    assert [(o.path, o.source) for o in view.overrides] == [
        (("port",), "demo.local.toml"),
        (("inner", "level"), "TGAME_DEMO__* variable"),
    ]
    assert view.error is None


def test_secrets_are_masked(config: Path):
    (config / "demo.local.toml").write_text('[inner]\ntoken = "hunter2"\n', encoding="utf-8")
    view = editor(config).view(SECTION)
    assert "hunter2" not in str(values(view))


def test_invalid_file_shows_raw_values_and_the_error(config: Path):
    (config / "demo.toml").write_text("port = 0\n", encoding="utf-8")
    view = editor(config).view(SECTION)

    assert values(view) == {"port": 0}
    assert view.error is not None
    assert "port" in view.error


# --- saving -----------------------------------------------------------------------


def test_save_writes_only_the_changes_and_keeps_comments(config: Path):
    ed, value, version = edited(config, port=81, tags=["a"])

    changed = ed.save(SECTION, value, version=version, check=no_check)

    assert changed == [("port",), ("tags",)]
    text = (config / "demo.toml").read_text(encoding="utf-8")
    assert "# A comment that must survive" in text
    assert "port = 81" in text
    assert "table" not in text, "unchanged defaults are not written"
    assert values(ed.view(SECTION))["tags"] == ["a"]


def test_unchanged_save_writes_nothing(config: Path):
    ed, value, version = edited(config)
    assert ed.save(SECTION, value, version=version, check=no_check) == []
    assert (config / "demo.toml").read_text(encoding="utf-8") == FILE


def test_new_section_file_is_created(config: Path):
    (config / "demo.toml").unlink()
    ed, value, version = edited(config, name="fresh")
    ed.save(SECTION, value, version=version, check=no_check)
    assert (config / "demo.toml").read_text(encoding="utf-8") == 'name = "fresh"\n'


def test_invalid_values_are_rejected_with_their_paths(config: Path):
    ed, value, version = edited(config, port=0)

    with pytest.raises(SaveRejectedError) as rejected:
        ed.save(SECTION, value, version=version, check=no_check)

    assert [path for path, _ in rejected.value.errors] == [("port",)]
    assert (config / "demo.toml").read_text(encoding="utf-8") == FILE


def test_overridden_values_are_not_saved(config: Path):
    (config / "demo.local.toml").write_text("port = 8080\n", encoding="utf-8")
    ed, value, version = edited(config, port=9000)

    with pytest.raises(SaveRejectedError) as rejected:
        ed.save(SECTION, value, version=version, check=no_check)
    assert rejected.value.errors == [(("port",), "set in demo.local.toml; change it there")]


def test_secrets_are_not_saved(config: Path):
    ed, value, version = edited(config)
    value["inner"] = {**value["inner"], "token": "oops"}

    with pytest.raises(SaveRejectedError, match="can't be saved"):
        ed.save(SECTION, value, version=version, check=no_check)


def test_concurrent_file_change_is_detected(config: Path):
    ed, value, version = edited(config, port=81)
    (config / "demo.toml").write_text(FILE + "# edited by hand\n", encoding="utf-8")

    with pytest.raises(StaleVersionError):
        ed.save(SECTION, value, version=version, check=no_check)


def test_failing_system_check_keeps_the_file(config: Path):
    seen: list[str] = []

    def check(copy: Path) -> None:
        seen.append((copy / "demo.toml").read_text(encoding="utf-8"))
        raise ConfigError(f"{copy / 'demo.toml'}: something else breaks")

    ed, value, version = edited(config, port=81)
    with pytest.raises(SaveRejectedError, match="something else breaks") as rejected:
        ed.save(SECTION, value, version=version, check=check)

    assert "port = 81" in seen[0], "the check sees the new file"
    assert str(config) in str(rejected.value), "temporary paths are not shown"
    assert (config / "demo.toml").read_text(encoding="utf-8") == FILE


# --- the real sections --------------------------------------------------------------


def test_shipped_config_round_trips_through_every_section(tmp_path: Path):
    """Loading each real section and saving it unchanged must be a no-op."""
    repo_config = Path(__file__).resolve().parents[3] / "config"
    ed = editor(repo_config)
    for section in config_sections(discover_features()):
        view = ed.view(section)
        assert view.error is None, section.key
        assert diff(values(view), values(view)) == []


def _models_in(annotation: object) -> Iterator[type[BaseModel]]:
    """Every model class an annotation mentions: ``Inner``, ``list[Inner]``, ``A | B``, ..."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield annotation
    for arg in get_args(annotation):
        yield from _models_in(arg)


def _nested_models(model: type[BaseModel]) -> set[type[BaseModel]]:
    """``model`` and every model reachable through its fields."""
    found: set[type[BaseModel]] = set()
    todo = [model]
    while todo:
        current = todo.pop()
        if current in found:
            continue
        found.add(current)
        for field in current.model_fields.values():
            todo.extend(_models_in(field.annotation))
    return found


def test_every_settings_model_rejects_unknown_keys():
    """A config key no model reads (a typo, a removed setting) must fail at startup (#115).

    Together with the round-trip test above, which loads every shipped config and
    ``defaults.toml``, this means no shipped file contains a key that nothing reads."""
    sections = [*config_sections(discover_features()), manager_section()]
    lenient = sorted(
        {
            f"{section.key}: {model.__qualname__}"
            for section in sections
            for model in _nested_models(section.model)
            if model.model_config.get("extra") != "forbid"
        }
    )
    assert lenient == [], 'add extra="forbid" to these settings models'


def test_unknown_keys_in_shipped_config_are_reported(tmp_path: Path):
    config = tmp_path / "config"
    config.mkdir()
    (config / "overlay.toml").write_text("prot = 9000\n", encoding="utf-8")
    section = next(s for s in config_sections({}) if s.key == "overlay")

    view = editor(config).view(section)

    assert view.error is not None
    assert "prot" in view.error


def test_feature_settings_can_be_saved(tmp_path: Path):
    config = tmp_path / "config"
    config.mkdir()
    (config / "app.toml").write_text('[features]\nenabled = ["cards"]\n', encoding="utf-8")
    available = discover_features()
    section = next(s for s in config_sections(available) if s.key == "features/cards")
    ed = editor(config)
    view = ed.view(section)
    value = values(view)
    value["settings"]["texts"]["player_page"] = "Manage cards: {url}"

    def check(copy: Path) -> None:
        build_system(copy, environ={}, available=available)

    ed.save(section, value, version=view.version, check=check)

    written = tomlkit.parse((config / "features" / "cards.toml").read_text(encoding="utf-8"))
    assert written.unwrap() == {"settings": {"texts": {"player_page": "Manage cards: {url}"}}}


def test_a_save_the_game_could_not_start_with_is_refused(tmp_path: Path):
    """A feature's own ``validate`` is part of the system check."""
    config = tmp_path / "config"
    config.mkdir()
    (config / "app.toml").write_text('[features]\nenabled = ["cards"]\n', encoding="utf-8")
    available = discover_features()
    section = next(s for s in config_sections(available) if s.key == "features/cards")
    ed = editor(config)
    view = ed.view(section)
    value = values(view)
    value["actions"]["open_pack"]["triggers"] = [
        {"kind": "chat_command", "command": "open", "args": {"pack": "nope"}}
    ]

    def check(copy: Path) -> None:
        build_system(copy, environ={}, available=available)

    with pytest.raises(SaveRejectedError, match=r"triggers\.0\.args\.pack"):
        ed.save(section, value, version=view.version, check=check)
    assert not (config / "features" / "cards.toml").exists()


def test_lists_of_tagged_unions_keep_their_tags(tmp_path: Path):
    """Regression: a trigger's ``kind = "channel_points"`` is its default, but the tag must be
    written, or the list can't be read back. Other defaults and unset values are left out."""
    config = tmp_path / "config"
    config.mkdir()
    section = next(s for s in config_sections(discover_features()) if s.key == "features/cards")
    ed = editor(config)
    view = ed.view(section)
    value = values(view)
    trigger = {"kind": "channel_points", "title": "Cards", "cost": 5}
    value["actions"]["show_collection"]["triggers"] = [
        ChannelPointTrigger.model_validate(trigger).model_dump(mode="json")
    ]

    changed = ed.save(section, value, version=view.version, check=no_check)

    assert changed == [("actions", "show_collection", "triggers")]
    written = tomlkit.parse((config / "features" / "cards.toml").read_text(encoding="utf-8"))
    assert written.unwrap()["actions"]["show_collection"]["triggers"] == [trigger]
    [saved] = values(ed.view(section))["actions"]["show_collection"]["triggers"]
    assert saved["cost"] == 5


def test_feature_model_validation_errors_are_rejected(tmp_path: Path):
    config = tmp_path / "config"
    config.mkdir()
    section = next(s for s in config_sections(discover_features()) if s.key == "features/cards")
    ed = editor(config)
    view = ed.view(section)
    value = values(view)
    value["settings"]["texts"]["player_page"] = "{nope}"

    with pytest.raises(SaveRejectedError) as rejected:
        ed.save(section, value, version=view.version, check=no_check)
    assert rejected.value.errors[0][0][:2] == ("settings", "texts")


# --- single values (the guided setup) --------------------------------------------------


def test_save_values_puts_secrets_into_the_local_file(config: Path):
    local = config / "demo.local.toml"
    local.write_text("# local comment\n[inner]\nlevel = 2\n", encoding="utf-8")
    ed = editor(config)
    values_to_save: dict[ConfigPath, JsonValue] = {("inner", "token"): "hunter2", ("port",): 81}

    changed = ed.save_values(SECTION, values_to_save, check=lambda _: None)

    assert changed == [("inner", "token"), ("port",)]
    assert "hunter2" not in (config / "demo.toml").read_text(encoding="utf-8")
    assert "port = 81" in (config / "demo.toml").read_text(encoding="utf-8")
    text = local.read_text(encoding="utf-8")
    assert "# local comment" in text
    assert tomlkit.parse(text).unwrap() == {"inner": {"level": 2, "token": "hunter2"}}
    assert "hunter2" not in str(ed.view(SECTION).value)
    assert ed.save_values(SECTION, values_to_save, check=lambda _: None) == [], "nothing new"


def test_save_values_changes_a_value_where_it_is_set(config: Path):
    local = config / "demo.local.toml"
    local.write_text("port = 8080\n", encoding="utf-8")
    before = (config / "demo.toml").read_text(encoding="utf-8")

    editor(config).save_values(SECTION, {("port",): 8081}, check=lambda _: None)

    assert local.read_text(encoding="utf-8") == "port = 8081\n", "the local file wins"
    assert (config / "demo.toml").read_text(encoding="utf-8") == before


def test_save_values_writes_nothing_when_refused(config: Path):
    before = (config / "demo.toml").read_text(encoding="utf-8")

    def refuse(_: Path) -> None:
        raise ConfigError("no")

    with pytest.raises(SaveRejectedError, match="no"):
        editor(config).save_values(SECTION, {("port",): 81, ("inner", "token"): "x"}, check=refuse)
    with pytest.raises(SaveRejectedError, match="invalid"):
        editor(config).save_values(SECTION, {("port",): "x"}, check=lambda _: None)
    with pytest.raises(SaveRejectedError) as refused:
        editor(config, {"TGAME_DEMO__PORT": "7"}).save_values(
            SECTION, {("port",): 81}, check=lambda _: None
        )
    assert "TGAME_DEMO__" in refused.value.errors[0][1]
    assert (config / "demo.toml").read_text(encoding="utf-8") == before
    assert not (config / "demo.local.toml").exists()
