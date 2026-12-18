from pathlib import Path

import pytest
from pydantic import BaseModel

from tg_runtime import ConfigError, ConfigStore
from tg_runtime.settings import deep_merge, env_overrides


class Overlay(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8000
    tags: list[str] = []


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_deep_merge_merges_tables_and_replaces_values():
    base = {"a": {"x": 1, "y": 2}, "list": [1]}
    assert deep_merge(base, {"a": {"y": 3}, "list": [2]}) == {"a": {"x": 1, "y": 3}, "list": [2]}


def test_env_overrides_nest_and_parse_toml_values():
    environ = {"TGAME_APP__A__B": "5", "TGAME_APP__FLAG": "true", "TGAME_APP__NAME": "plain text"}
    assert env_overrides("TGAME_APP__", environ) == {
        "a": {"b": 5},
        "flag": True,
        "name": "plain text",
    }


def test_layers_defaults_then_file_then_env(tmp_path: Path):
    write(tmp_path / "overlay.toml", 'port = 9000\nhost = "0.0.0.0"\n')
    store = ConfigStore(tmp_path, environ={"TGAME_OVERLAY__PORT": "9100"})

    settings = store.load("overlay", Overlay, defaults={"tags": ["default"], "port": 1})

    assert settings == Overlay(host="0.0.0.0", port=9100, tags=["default"])


def test_local_file_overrides_file_but_not_env(tmp_path: Path):
    write(tmp_path / "overlay.toml", 'port = 1\nhost = "file"\n')
    write(tmp_path / "overlay.local.toml", 'port = 2\nhost = "local"\n')
    store = ConfigStore(tmp_path, environ={"TGAME_OVERLAY__HOST": "env"})

    assert store.load("overlay", Overlay) == Overlay(host="env", port=2)


def test_nested_section_maps_to_subfolder_and_env_prefix(tmp_path: Path):
    write(tmp_path / "features" / "demo.toml", "port = 1\n")
    store = ConfigStore(tmp_path, environ={"TGAME_FEATURES__DEMO__HOST": "example"})

    assert store.load("features/demo", Overlay) == Overlay(host="example", port=1)


def test_missing_file_uses_defaults(tmp_path: Path):
    assert ConfigStore(tmp_path, environ={}).load("overlay", Overlay) == Overlay()


def test_invalid_value_names_key_and_file(tmp_path: Path):
    write(tmp_path / "overlay.toml", 'port = "not a number"\n')

    with pytest.raises(ConfigError, match=r"overlay\.toml") as error:
        ConfigStore(tmp_path, environ={}).load("overlay", Overlay)

    assert "port" in str(error.value)


def test_invalid_toml_is_a_config_error(tmp_path: Path):
    write(tmp_path / "overlay.toml", "port = = 1\n")

    with pytest.raises(ConfigError, match="invalid TOML"):
        ConfigStore(tmp_path, environ={}).load("overlay", Overlay)
