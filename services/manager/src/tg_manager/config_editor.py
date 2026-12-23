"""Reading and writing configuration sections for the settings UI.

The UI shows a section's *effective* values (all layers merged and validated) and sends
the whole edited value back. Saving then works like this:

1. Diff the edited value against the effective one: only paths the user changed matter.
2. Refuse changes the file can't make: paths set in ``<section>.local.toml`` or by
   ``TGAME_*`` variables (those layers would win anyway), and secrets (``SecretStr``),
   which belong in the git-ignored local file.
3. Apply the changes to ``config/<section>.toml`` with tomlkit, which keeps comments and
   formatting of everything that wasn't changed. ``None`` removes a key, because TOML
   has no null: the value then falls back to the defaults. Inside a written list or
   new table, keys with ``None`` or a default value are left out. Comments inside a list
   that is rewritten are lost.
4. Validate the section with its model, then build the whole system from a temporary copy
   of the config folder, so cross-section mistakes (a scenario naming an unknown fallback,
   an enabled feature that isn't installed) are caught before anything is written.

A save with ``replace=True`` (an imported file in *replace* mode, see
:mod:`tg_manager.config_transfer`) starts from an empty file instead: the edited value is
compared with what the section would be without its file, so only values that differ from
the defaults are written. Secrets already in the file are kept.

:meth:`ConfigEditor.save_values` is for the guided setup: it sets single values and may write
the local file, which is where secrets belong.

:meth:`ConfigEditor.save_many` saves several sections with one system check: all or none.
"""

import dataclasses
import hashlib
import os
import shutil
import tempfile
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import UnionType
from typing import Any, Literal, Union, cast, get_args, get_origin

import tomlkit
from pydantic import BaseModel, JsonValue, SecretStr, ValidationError
from pydantic_core import to_jsonable_python
from tomlkit.exceptions import TOMLKitError

from tg_runtime import ConfigError, ConfigStore
from tg_runtime.settings import RawConfig, deep_merge, env_overrides, read_toml

type ConfigPath = tuple[str | int, ...]
"""A location inside a section, e.g. ``("scenarios", "lobby", "scenes")``."""


@dataclass(frozen=True, kw_only=True)
class ConfigSection:
    """One editable configuration file and the model that validates it."""

    key: str
    """Section name as the ConfigStore knows it: ``obs``, ``features/cards``."""
    title: str
    model: type[BaseModel]
    defaults: Mapping[str, Any] | None = None
    """Shipped defaults below the file layer (a feature's ``defaults.toml``)."""
    applies: str = "system restart"
    """When saved changes take effect, shown in the UI."""
    versions: Mapping[str, str] = dataclasses.field(default_factory=dict[str, str])
    """Versions of the packages this section belongs to (a feature's package), by
    distribution name. Written into exports and compared on import."""


@dataclass(frozen=True)
class Override:
    path: ConfigPath
    source: str
    """Where the value comes from: a file name or an environment variable prefix."""


@dataclass(frozen=True)
class SectionView:
    section: ConfigSection
    file: Path
    value: JsonValue
    """Effective values (validated and dumped as JSON), or the raw merge if invalid."""
    error: str | None
    overrides: list[Override]
    secrets: list[ConfigPath]
    version: str
    """Changes when any file layer changes; saving against an old version is refused."""


class SaveRejectedError(Exception):
    """The edit can't be saved. ``errors`` are ``(path, message)`` pairs for the form."""

    def __init__(self, message: str, errors: list[tuple[ConfigPath, str]] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or []


class StaleVersionError(Exception):
    """A config file changed since the form was loaded."""


type SystemCheck = Callable[[Path], None]
"""Builds the whole system from a config folder; raises ConfigError if it is invalid."""


class ConfigEditor:
    def __init__(self, store: ConfigStore, environ: Mapping[str, str] | None = None) -> None:
        self._store = store
        self._environ = os.environ if environ is None else environ

    # --- reading -----------------------------------------------------------

    def view(self, section: ConfigSection) -> SectionView:
        raw = self._store.raw(section.key, section.defaults)
        error: str | None = None
        try:
            value: JsonValue = section.model.model_validate(raw).model_dump(mode="json")
        except ValidationError as invalid:
            error = _describe(invalid)
            value = raw
        return SectionView(
            section=section,
            file=self._store.path_of(section.key),
            value=value,
            error=error,
            overrides=self._overrides(section),
            secrets=secret_paths(section.model),
            version=self._version(section),
        )

    def _overrides(self, section: ConfigSection) -> list[Override]:
        local_path = self._store.local_path_of(section.key)
        local = [Override(p, local_path.name) for p in leaf_paths(read_toml(local_path))]
        prefix = self._store.env_prefix_of(section.key)
        env = env_overrides(prefix, self._environ)
        return local + [Override(p, f"{prefix}* variable") for p in leaf_paths(env)]

    def _version(self, section: ConfigSection) -> str:
        digest = hashlib.sha256()
        for path in (self._store.path_of(section.key), self._store.local_path_of(section.key)):
            digest.update(path.read_bytes() if path.is_file() else b"-")
        return digest.hexdigest()[:16]

    # --- writing -----------------------------------------------------------

    def save(
        self,
        section: ConfigSection,
        edited: JsonValue,
        *,
        version: str,
        check: SystemCheck,
        replace: bool = False,
    ) -> list[ConfigPath]:
        """Write the user's changes to the section's file. Returns the changed paths."""
        return self.save_many([SaveItem(section, edited, version, replace=replace)], check)[0]

    def save_many(self, items: Sequence[SaveItem], check: SystemCheck) -> list[list[ConfigPath]]:
        """Save several sections, checked together: if one fails, nothing is written.
        Returns the changed paths per item."""
        prepared = [self._prepare(item) for item in items]
        self._check_and_write({p.path: p.text for p in prepared if p.text is not None}, check)
        return [p.changed for p in prepared]

    def _check_and_write(self, texts: Mapping[Path, str], check: SystemCheck) -> None:
        """Check the whole system with the new file contents, then write them."""
        if texts:
            with tempfile.TemporaryDirectory(prefix="tgame-check-") as temp:
                copy = Path(temp) / "config"
                shutil.copytree(self._store.config_dir, copy)
                for path, text in texts.items():
                    target = copy / path.relative_to(self._store.config_dir)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(text, encoding="utf-8", newline="")
                try:
                    check(copy)
                except ConfigError as error:
                    message = str(error).replace(str(copy), str(self._store.config_dir))
                    raise SaveRejectedError(message) from error
        for path, text in texts.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            temp_file = path.with_name(f"{path.name}.saving")
            temp_file.write_text(text, encoding="utf-8", newline="")
            temp_file.replace(path)  # atomic: readers never see a half-written file

    def _prepare(self, item: SaveItem) -> _Prepared:
        section = item.section
        if item.version != self._version(section):
            raise StaleVersionError(f"{self._store.path_of(section.key)} changed meanwhile")
        current = self.view(section)
        changed = [change_path for change_path, _ in diff(current.value, item.edited)]
        path = self._store.path_of(section.key)
        old = self._parse_file(path)
        if item.replace:
            # Compare with the section without its file: what differs goes into a new file.
            changes = [
                (change_path, value)
                for change_path, value in diff(self._without_file(section), item.edited)
                if not any(_overlaps(change_path, secret) for secret in current.secrets)
            ]  # secrets are carried over from the old file below
            document = tomlkit.document()
        else:
            changes = diff(current.value, item.edited)
            if not changes:
                return _Prepared(path, None, [])
            document = old
        self._refuse_unwritable(current, changes)
        for change_path, value in changes:
            apply_change(document, change_path, value)
        if item.replace:
            kept = old.unwrap()
            for secret in current.secrets:
                value = _lookup(kept, secret, None)
                if value is not None:
                    apply_change(document, secret, value)

        validated = self.validate_file_layer(section, document.unwrap())
        # Lists replace lower layers as a whole, and a table only shows up as a change when
        # its key is new, so both can be written without values that equal the defaults.
        compact = compact_dump(validated)
        for change_path, value in changes:
            if isinstance(value, list | dict):
                apply_change(document, change_path, _lookup(compact, change_path, value))
        return _Prepared(path, tomlkit.dumps(document), changed)

    def save_values(
        self,
        section: ConfigSection,
        values: Mapping[ConfigPath, JsonValue],
        *,
        check: SystemCheck,
    ) -> list[ConfigPath]:
        """Set single values, for the guided setup. Returns the paths that changed.

        Unlike :meth:`save`, it may write ``<section>.local.toml``: secrets always go there
        (never into the config file), and so do values that file already sets, since it wins.
        Everything else goes into the config file. ``None`` removes a value.
        """
        view = self.view(section)
        prefix = self._store.env_prefix_of(section.key)
        variables = env_overrides(prefix, self._environ)
        config_path = self._store.path_of(section.key)
        local_path = self._store.local_path_of(section.key)
        config_file, local_file = self._parse_file(config_path), self._parse_file(local_path)
        local = leaf_paths(local_file.unwrap())
        changed: list[ConfigPath] = []
        touched: set[Path] = set()
        for path, value in values.items():
            secret = any(_overlaps(path, s) for s in view.secrets)
            in_local = secret or any(_overlaps(path, p) for p in local)
            document = local_file if in_local else config_file
            old = (
                _lookup(document.unwrap(), path, None)
                if secret
                else _lookup(view.value, path, None)
            )
            if old == value:
                continue
            if any(_overlaps(path, p) for p in leaf_paths(variables)):
                raise SaveRejectedError(
                    "Some changes can't be saved",
                    [(path, f"set by a {prefix}* variable; change it there")],
                )
            apply_change(document, path, value)
            changed.append(path)
            touched.add(local_path if in_local else config_path)
        if not changed:
            return []
        raw = deep_merge(section.defaults or {}, config_file.unwrap())
        raw = deep_merge(deep_merge(raw, local_file.unwrap()), variables)
        _validate(section, raw)
        files = {config_path: config_file, local_path: local_file}
        self._check_and_write({path: tomlkit.dumps(files[path]) for path in touched}, check)
        return changed

    def _parse_file(self, path: Path) -> tomlkit.TOMLDocument:
        if not path.is_file():
            return tomlkit.document()
        try:
            return tomlkit.parse(path.read_text(encoding="utf-8"))
        except TOMLKitError as error:
            raise SaveRejectedError(f"{path} is not valid TOML: {error}") from error

    def _without_file(self, section: ConfigSection) -> JsonValue:
        """The section's effective values if its file were empty."""
        raw = deep_merge(section.defaults or {}, read_toml(self._store.local_path_of(section.key)))
        raw = deep_merge(raw, env_overrides(self._store.env_prefix_of(section.key), self._environ))
        try:
            return section.model.model_validate(raw).model_dump(mode="json")
        except ValidationError:
            return raw

    def file_layer(self, section: ConfigSection) -> RawConfig:
        """What ``config/<section>.toml`` itself sets."""
        return read_toml(self._store.path_of(section.key))

    def local_name(self, section: ConfigSection) -> str:
        return self._store.local_path_of(section.key).name

    def _refuse_unwritable(
        self, current: SectionView, changes: list[tuple[ConfigPath, JsonValue]]
    ) -> None:
        errors: list[tuple[ConfigPath, str]] = []
        for change_path, _ in changes:
            for override in current.overrides:
                if _overlaps(change_path, override.path):
                    errors.append((change_path, f"set in {override.source}; change it there"))
            if any(_overlaps(change_path, secret) for secret in current.secrets):
                local = self.local_name(current.section)
                errors.append(
                    (change_path, f"secrets are not saved from the UI; put it in {local}")
                )
        if errors:
            raise SaveRejectedError("Some changes can't be saved to the config file", errors)

    def validate_file_layer(self, section: ConfigSection, file_layer: RawConfig) -> BaseModel:
        """Validate the section as it would be with ``file_layer`` as its file."""
        merged = deep_merge(section.defaults or {}, file_layer)
        merged = deep_merge(merged, read_toml(self._store.local_path_of(section.key)))
        merged = deep_merge(
            merged, env_overrides(self._store.env_prefix_of(section.key), self._environ)
        )
        return _validate(section, merged)


def _validate(section: ConfigSection, raw: RawConfig) -> BaseModel:
    try:
        return section.model.model_validate(raw)
    except ValidationError as invalid:
        errors = [(tuple(e["loc"]), e["msg"]) for e in invalid.errors()]
        raise SaveRejectedError("The new values are invalid", errors) from invalid


@dataclass(frozen=True)
class SaveItem:
    """One section to save: the edited value and the version it was loaded at."""

    section: ConfigSection
    edited: JsonValue
    version: str
    replace: bool = False
    """Write a new file instead of changing the current one (see the module docstring)."""


@dataclass(frozen=True)
class _Prepared:
    path: Path
    text: str | None
    """The new file contents; ``None`` if nothing has to be written."""
    changed: list[ConfigPath]


# --- pure helpers (tested directly) ------------------------------------------


def diff(
    old: JsonValue, new: JsonValue, path: ConfigPath = ()
) -> list[tuple[ConfigPath, JsonValue]]:
    """Paths whose value differs, with the new value. Tables are compared key by key,
    everything else (including lists) as a whole. A removed key has the value ``None``."""
    if isinstance(old, dict) and isinstance(new, dict):
        changes: list[tuple[ConfigPath, JsonValue]] = []
        for key, value in new.items():
            if key in old:
                changes += diff(old[key], value, (*path, key))
            else:
                changes.append(((*path, key), value))
        changes += [((*path, key), None) for key in old if key not in new]
        return changes
    return [] if old == new else [(path, new)]


def compact_dump(value: object) -> JsonValue:
    """Like ``model_dump(mode="json", exclude_defaults=True)``, but keeps fields typed as a
    ``Literal``: they are tags telling the variants of a union apart (a weapon card's
    ``kind = "weapon"``), and without them the written list can't be read back."""
    if isinstance(value, BaseModel):
        dumped: dict[str, JsonValue] = {}
        for name, field in type(value).model_fields.items():
            item = getattr(value, name)
            tag = get_origin(field.annotation) is Literal
            default = None if field.is_required() else field.get_default(call_default_factory=True)
            if not tag and not field.is_required() and item == default:
                continue
            dumped[field.alias or name] = compact_dump(item)
        return dumped
    if isinstance(value, Mapping):
        return {str(k): compact_dump(v) for k, v in cast(Mapping[object, object], value).items()}
    if isinstance(value, list | tuple):
        return [compact_dump(v) for v in cast(Sequence[object], value)]
    return cast(JsonValue, to_jsonable_python(value))


def apply_change(document: MutableMapping[str, Any], path: ConfigPath, value: JsonValue) -> None:
    """Set ``path`` to ``value`` in a tomlkit document, creating tables on the way.
    ``None`` deletes the key (and tables that become empty because of it)."""
    *parents, last = (str(part) for part in path)
    tables: list[MutableMapping[str, Any]] = [document]
    for key in parents:
        child = tables[-1].get(key)
        if not isinstance(child, MutableMapping):
            if value is None:
                return  # nothing to delete
            child = tomlkit.table()
            tables[-1][key] = child
            child = tables[-1][key]  # tomlkit may wrap what it stores
        tables.append(cast(MutableMapping[str, Any], child))
    if value is None:
        tables[-1].pop(last, None)
        for key, table in zip(reversed(parents), reversed(tables[:-1]), strict=True):
            child = table.get(key)
            if isinstance(child, Mapping) and not child:
                del table[key]
    else:
        tables[-1][last] = without_nulls(value)


def without_nulls(value: JsonValue) -> JsonValue:
    """Drop ``None`` table values at any depth: TOML has no null, a missing key means unset."""
    if isinstance(value, dict):
        return {k: without_nulls(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [without_nulls(v) for v in value]
    return value


def leaf_paths(raw: Mapping[str, Any], path: ConfigPath = ()) -> list[ConfigPath]:
    paths: list[ConfigPath] = []
    for key, value in raw.items():
        if isinstance(value, Mapping) and value:
            paths += leaf_paths(cast(Mapping[str, Any], value), (*path, key))
        else:
            paths.append((*path, key))
    return paths


def secret_paths(model: type[BaseModel], path: ConfigPath = ()) -> list[ConfigPath]:
    """Paths of ``SecretStr`` fields, following nested models (not lists or dicts)."""
    paths: list[ConfigPath] = []
    for name, field in model.model_fields.items():
        annotation = field.annotation
        union = get_origin(annotation) in (Union, UnionType)  # X | None, but not list[X]
        candidates: tuple[object, ...] = get_args(annotation) if union else (annotation,)
        if SecretStr in candidates:
            paths.append((*path, name))
        for candidate in candidates:
            if isinstance(candidate, type) and issubclass(candidate, BaseModel):
                paths += secret_paths(candidate, (*path, name))
    return paths


def _lookup(table: JsonValue, path: ConfigPath, fallback: JsonValue) -> JsonValue:
    for part in path:
        if not isinstance(table, dict) or part not in table:
            return fallback
        table = table[str(part)]
    return table


def _overlaps(a: ConfigPath, b: ConfigPath) -> bool:
    """One path is inside the other (or they are equal)."""
    shorter = min(len(a), len(b))
    return a[:shorter] == b[:shorter]


def _describe(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in item['loc']) or '<root>'}: {item['msg']}"
        for item in error.errors()
    )
