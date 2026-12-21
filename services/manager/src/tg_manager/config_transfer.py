"""Exporting settings to a file and importing such a file again.

An export is a TOML file. It starts with a ``tgame_export`` table that says what it is::

    tgame_export = { section = "features/cards", content = "changes",
                     versions = { tgame = "0.1.0", tg-feature-cards = "0.1.0" } }

followed by the section's values: either what ``config/<section>.toml`` sets (*changes*) or
every effective value (*full*). An export of all sections has ``sections = [...]`` instead of
``section``, and each section's values below a table named by its key (``["features/cards"]``).
Secrets and values from ``<section>.local.toml`` or ``TGAME_*`` variables are never exported:
they belong to one machine.

Importing merges the file into the section's current (effective) values:

- ``add``: current values stay, only what is missing is added.
- ``override``: like ``add``, but where both set something, the file wins.
- ``replace``: the file becomes the section's file; the rest falls back to the defaults.

Tables merge key by key. Lists whose items are all tables with an ``id`` (cards, packs) merge
item by item, matched on ``id``: a matching item is kept (``add``) or replaced as a whole
(``override``), new ids are appended. Other lists are one value.

The result is not written: it is the edited value the settings form shows as unsaved
changes, saved with :meth:`ConfigEditor.save` like any edit (``replace=True`` for *replace*).
"""

import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from typing import Any, Literal, cast

import tomlkit
from pydantic import JsonValue, ValidationError

from tg_manager.config_editor import (
    ConfigEditor,
    ConfigPath,
    ConfigSection,
    SaveItem,
    SaveRejectedError,
    SectionView,
    SystemCheck,
    apply_change,
    diff,
    without_nulls,
)
from tg_runtime.settings import RawConfig

HEADER = "tgame_export"
"""The table that describes an export. Never part of a config file."""

type ImportMode = Literal["add", "override", "replace"]
type ExportContent = Literal["changes", "full"]


class ImportRejectedError(SaveRejectedError):
    """The file can't be imported here (wrong section, invalid TOML or values)."""


def tgame_version() -> str:
    try:
        return version("tg-manager")
    except PackageNotFoundError:  # pragma: no cover - only when run from a plain checkout
        return "unknown"


@dataclass(frozen=True)
class SectionImport:
    """The result of importing a file into one section (nothing written yet)."""

    view: SectionView
    """The section as it is now; ``view.version`` is what a save must send back."""
    value: JsonValue
    """The edited value: the current values with the file merged in."""
    replace: bool
    changed: list[ConfigPath]
    warnings: list[str] = field(default_factory=list[str])


@dataclass(frozen=True)
class AllImport:
    sections: list[SectionImport]
    """Every section the file contains that exists here, in the file's order."""
    warnings: list[str]
    """About the file as a whole (header, versions, sections that don't exist here)."""


class ConfigTransfer:
    """Export and import on top of a :class:`ConfigEditor`."""

    def __init__(self, editor: ConfigEditor) -> None:
        self._editor = editor

    # --- export ------------------------------------------------------------------------

    def export(self, section: ConfigSection, *, content: ExportContent) -> str:
        versions = {"tgame": tgame_version(), **section.versions}
        header = _header(content, versions=versions, section=section.key)
        return _dump(header, self._exported(section, content), _comment(section.key, content))

    def export_all(self, sections: Sequence[ConfigSection], *, content: ExportContent) -> str:
        versions = {"tgame": tgame_version()}
        body: RawConfig = {}
        for section in sections:
            values = self._exported(section, content)
            if values:
                body[section.key] = values
                versions.update(section.versions)
        header = _header(content, versions=versions, sections=list(body))
        return _dump(header, body, _comment("all settings pages", content))

    def _exported(self, section: ConfigSection, content: ExportContent) -> RawConfig:
        view = self._editor.view(section)
        if content == "changes":
            values: JsonValue = cast(JsonValue, self._editor.file_layer(section))
        else:
            values = view.value
        values = without_nulls(values)
        if not isinstance(values, dict):
            return {}
        document: RawConfig = dict(values)
        for path in [*view.secrets, *(o.path for o in view.overrides)]:
            apply_change(document, path, None)
        return document

    # --- import ------------------------------------------------------------------------

    def import_section(self, section: ConfigSection, text: str, mode: ImportMode) -> SectionImport:
        header, body = parse(text)
        warnings: list[str] = []
        if header is None:
            warnings.append(NO_HEADER)
        elif "sections" in header:
            raise ImportRejectedError(
                "This file is an export of all settings pages: use Import all instead."
            )
        elif header.get("section") != section.key:
            raise ImportRejectedError(
                f"This file is an export of {header.get('section')!r}, not {section.key!r}."
            )
        else:
            warnings += version_warnings(header, {"tgame": tgame_version(), **section.versions})
        result = self.merge_into(section, body, mode)
        return SectionImport(
            result.view,
            result.value,
            result.replace,
            result.changed,
            warnings + result.warnings,
        )

    def import_all(
        self, sections: Mapping[str, ConfigSection], text: str, mode: ImportMode
    ) -> AllImport:
        header, body = parse(text)
        warnings: list[str] = []
        if header is None:
            warnings.append(NO_HEADER)
        elif "sections" not in header:
            raise ImportRejectedError(
                f"This file is an export of the page {header.get('section')!r}: "
                "import it on that page."
            )
        else:
            installed = {"tgame": tgame_version()}
            for section in sections.values():
                installed.update(section.versions)
            warnings += version_warnings(header, installed)
        results: list[SectionImport] = []
        errors: list[tuple[ConfigPath, str]] = []
        for key, values in body.items():
            section = sections.get(key)
            if section is None:
                warnings.append(f"{key}: there is no such settings page here (not installed?)")
                continue
            if not isinstance(values, dict):
                errors.append(((key,), "must be a table"))
                continue
            try:
                results.append(self.merge_into(section, cast(RawConfig, values), mode))
            except SaveRejectedError as error:
                errors += [((key, *path), message) for path, message in error.errors]
                if not error.errors:
                    errors.append(((key,), str(error)))
        if errors:
            raise ImportRejectedError("Some pages can't be imported", errors)
        return AllImport(results, warnings)

    def save_all(
        self, imported: AllImport, versions: Mapping[str, str], check: SystemCheck
    ) -> None:
        """Save every section of an :class:`AllImport` that changes, with one system check.
        ``versions`` are the section versions the preview was made at, by key."""
        self._editor.save_many(
            [
                SaveItem(
                    s.view.section,
                    s.value,
                    versions.get(s.view.section.key, s.view.version),
                    replace=s.replace,
                )
                for s in imported.sections
                if s.changed
            ],
            check,
        )

    def merge_into(
        self, section: ConfigSection, body: RawConfig, mode: ImportMode
    ) -> SectionImport:
        """Merge ``body`` (a section's values, without header) into the section."""
        view = self._editor.view(section)
        body, warnings = self._importable(view, body)
        if mode == "replace":
            # Secrets in the file are kept when it is replaced (see ConfigEditor.save).
            file_layer = self._editor.file_layer(section)
            for secret in view.secrets:
                if _present(file_layer, secret):
                    apply_change(body, secret, _get(file_layer, secret))
            model = self._editor.validate_file_layer(section, body)
        else:
            merged = merge(view.value, cast(JsonValue, body), prefer_imported=mode == "override")
            try:
                model = section.model.model_validate(merged)
            except ValidationError as invalid:
                errors = [(tuple(e["loc"]), e["msg"]) for e in invalid.errors()]
                raise ImportRejectedError("The imported values are invalid", errors) from invalid
        value = cast(JsonValue, model.model_dump(mode="json"))
        changed = [path for path, _ in diff(view.value, value)]
        return SectionImport(view, value, mode == "replace", changed, warnings)

    def _importable(self, view: SectionView, body: RawConfig) -> tuple[RawConfig, list[str]]:
        """Drop what an import must not set: secrets and values a local file or variable
        sets (they would win anyway)."""
        body = dict(body)
        warnings: list[str] = []
        local = self._editor.local_name(view.section)
        for secret in view.secrets:
            if _present(body, secret):
                apply_change(body, secret, None)
                warnings.append(f"{_dotted(secret)}: secrets are not imported; put it in {local}")
        for override in view.overrides:
            if _present(body, override.path):
                apply_change(body, override.path, None)
                warnings.append(
                    f"{_dotted(override.path)}: set in {override.source}, which wins; not imported"
                )
        return body, warnings


NO_HEADER = (
    f"The file has no {HEADER} table, so it can't be checked that it was exported "
    "from this page and version."
)


# --- pure helpers (tested directly) ----------------------------------------------------


def parse(text: str) -> tuple[RawConfig | None, RawConfig]:
    """Split an export into its header (``None`` if it has none) and its values."""
    try:
        body = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ImportRejectedError(f"The file is not valid TOML: {error}") from error
    header = body.pop(HEADER, None)
    if header is not None and not isinstance(header, dict):
        raise ImportRejectedError(f"{HEADER} must be a table")
    return cast(RawConfig | None, header), body


def version_warnings(header: Mapping[str, Any], installed: Mapping[str, str]) -> list[str]:
    """A warning for every package whose version differs between the file and here."""
    exported = header.get("versions")
    if not isinstance(exported, dict):
        return []
    return [
        f"Exported with {name} {theirs}, this is {installed[name]}: check the result."
        for name, theirs in cast(dict[str, object], exported).items()
        if name in installed and theirs != installed[name]
    ]


def merge(current: JsonValue, imported: JsonValue, *, prefer_imported: bool) -> JsonValue:
    """Merge ``imported`` into ``current`` (see the module docstring)."""
    if isinstance(current, dict) and isinstance(imported, dict):
        result = dict(current)
        for key, value in imported.items():
            mine = current.get(key)
            result[key] = (
                value if mine is None else merge(mine, value, prefer_imported=prefer_imported)
            )
        return result
    if isinstance(current, list) and isinstance(imported, list):
        mine, theirs = _by_id(current), _by_id(imported)
        if mine is not None and theirs is not None and (current or imported):
            result_list: list[JsonValue] = [
                theirs[key] if prefer_imported and key in theirs else item
                for key, item in mine.items()
            ]
            return result_list + [item for key, item in theirs.items() if key not in mine]
    return imported if prefer_imported else current


def _by_id(items: list[JsonValue]) -> dict[str | int, JsonValue] | None:
    """The items by their ``id``, or ``None`` if not every item is a table with an id.
    The first item with an id wins."""
    found: dict[str | int, JsonValue] = {}
    for item in items:
        if not isinstance(item, dict):
            return None
        key = item.get("id")
        if not isinstance(key, str | int) or isinstance(key, bool):
            return None
        found.setdefault(key, item)
    return found


def _header(
    content: ExportContent, *, versions: Mapping[str, str], **where: object
) -> dict[str, Any]:
    """``where`` is ``section=key`` or ``sections=[keys]``."""
    return {"format": 1, **where, "content": content, "versions": dict(versions)}


def _comment(what: str, content: ExportContent) -> str:
    kind = "values that differ from the defaults" if content == "changes" else "all values"
    return (
        f"tgame settings export of {what} ({kind}).\n"
        "Import it on the manager's Settings page or with `tgame config import`."
    )


def _dump(header: dict[str, Any], body: RawConfig, comment: str) -> str:
    document = tomlkit.document()
    for line in comment.splitlines():
        document.add(tomlkit.comment(line))
    table = tomlkit.inline_table()
    for key, value in header.items():
        table[key] = value
    document[HEADER] = table
    document.add(tomlkit.nl())
    for key, value in body.items():
        document[key] = value
    return tomlkit.dumps(document)


def _present(table: RawConfig, path: ConfigPath) -> bool:
    value: Any = table
    for part in path:
        if not isinstance(value, dict) or part not in value:
            return False
        value = cast(RawConfig, value)[str(part)]
    return True


def _get(table: RawConfig, path: ConfigPath) -> JsonValue:
    value: Any = table
    for part in path:
        value = cast(RawConfig, value)[str(part)]
    return cast(JsonValue, value)


def _dotted(path: ConfigPath) -> str:
    return ".".join(str(part) for part in path)
