"""Layered, typed configuration.

A *section* is one TOML file below the config directory, e.g. ``app`` → ``config/app.toml``
or ``features/looter`` → ``config/features/looter.toml``. Values are merged in three layers,
lowest priority first:

1. ``defaults`` passed in by code (e.g. a feature's shipped ``defaults.toml``)
2. the section's TOML file in the config directory
3. ``<section>.local.toml`` next to it: git-ignored, for secrets and machine-specific values
4. environment variables ``TGAME_<SECTION>__<KEY>__<SUBKEY>=value``
   (``/`` in the section name becomes ``__``; values are parsed as TOML, so
   ``5``, ``true`` and ``["a", "b"]`` keep their types, anything else is a string)

The merged result is validated by a Pydantic model, so typos and wrong types fail at
startup with a message that names the offending key and file.
"""

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

from pydantic import BaseModel, ValidationError

type RawConfig = dict[str, Any]


class ConfigError(Exception):
    """Configuration is missing or invalid. The message is meant for humans."""


def deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> RawConfig:
    """Merge ``override`` into ``base``. Tables merge recursively; everything else replaces."""
    merged: RawConfig = dict(base)
    for key, value in override.items():
        existing = merged.get(key)
        if isinstance(existing, Mapping) and isinstance(value, Mapping):
            # TOML table keys are always strings, so the casts are safe.
            merged[key] = deep_merge(cast(RawConfig, existing), cast(RawConfig, value))
        else:
            merged[key] = value
    return merged


def read_toml(path: Path) -> RawConfig:
    """Read a TOML file; a missing file is an empty table."""
    if not path.is_file():
        return {}
    try:
        with path.open("rb") as file:
            return tomllib.load(file)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{path}: invalid TOML: {error}") from error


def _parse_env_value(raw: str) -> object:
    try:
        return tomllib.loads(f"value = {raw}")["value"]
    except tomllib.TOMLDecodeError:
        return raw


def env_overrides(prefix: str, environ: Mapping[str, str]) -> RawConfig:
    """Collect ``<prefix><KEY>__<SUBKEY>`` variables into a nested table with lowercase keys."""
    result: RawConfig = {}
    for name, raw in environ.items():
        if not name.upper().startswith(prefix):
            continue
        path = [part.lower() for part in name[len(prefix) :].split("__") if part]
        if not path:
            continue
        result = deep_merge(result, _nest(path, _parse_env_value(raw)))
    return result


def _nest(path: list[str], value: object) -> RawConfig:
    nested: Any = value
    for key in reversed(path):
        nested = {key: nested}
    return nested


def format_validation_error(error: ValidationError, source: str) -> str:
    lines = [f"Invalid configuration in {source}:"]
    for item in error.errors():
        location = ".".join(str(part) for part in item["loc"]) or "<root>"
        lines.append(f"  - {location}: {item['msg']}")
    return "\n".join(lines)


class ConfigStore:
    """Reads sections from a config directory and the environment."""

    def __init__(
        self,
        config_dir: Path,
        *,
        environ: Mapping[str, str] | None = None,
        env_prefix: str = "TGAME",
    ) -> None:
        self.config_dir = config_dir
        self._environ = os.environ if environ is None else environ
        self._env_prefix = env_prefix

    def path_of(self, section: str) -> Path:
        return self.config_dir / f"{section}.toml"

    def env_prefix_of(self, section: str) -> str:
        return f"{self._env_prefix}_{section.replace('/', '__').upper()}__"

    def local_path_of(self, section: str) -> Path:
        return self.config_dir / f"{section}.local.toml"

    def raw(self, section: str, defaults: Mapping[str, Any] | None = None) -> RawConfig:
        """The merged, not yet validated contents of ``section``."""
        merged = deep_merge(defaults or {}, read_toml(self.path_of(section)))
        merged = deep_merge(merged, read_toml(self.local_path_of(section)))
        return deep_merge(merged, env_overrides(self.env_prefix_of(section), self._environ))

    def load[M: BaseModel](
        self,
        section: str,
        model: type[M],
        defaults: Mapping[str, Any] | None = None,
    ) -> M:
        """Merge all layers of ``section`` and validate them with ``model``."""
        return validate(model, self.raw(section, defaults), source=self.describe(section))

    def describe(self, section: str) -> str:
        return (
            f"{self.path_of(section)} (or {self.local_path_of(section).name}, "
            f"{self.env_prefix_of(section)}* variables)"
        )


def validate[M: BaseModel](model: type[M], raw: Mapping[str, Any], *, source: str) -> M:
    try:
        return model.model_validate(raw)
    except ValidationError as error:
        raise ConfigError(format_validation_error(error, source)) from error
