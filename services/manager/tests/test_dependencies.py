"""Every workspace package declares exactly the packages its code imports.

All packages share one environment, so an import that is missing from a ``pyproject.toml``
still works as long as any other package brings it along. Only the code in ``src/`` counts:
tests run in the workspace and may use its dev tools and whatever the packages install.
"""

import ast
import re
import sys
import tomllib
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
PACKAGES = {
    path.parent.relative_to(REPO).as_posix(): path.parent
    for folder in ("packages", "services", "features")
    for path in sorted((REPO / folder).glob("*/pyproject.toml"))
}

IMPORT_NAMES: dict[str, str] = {}
"""Import names that differ from the package name by more than ``-`` and ``_``, by package
name in lower case, e.g. ``"pyyaml": "yaml"``."""

NEEDED_WITHOUT_IMPORT = {
    ("packages/runtime", "websockets"): "uvicorn needs it to serve WebSockets",
}
"""Dependencies no code imports, by folder and import name, with the reason they are needed."""


def import_name(requirement: str, names: Mapping[str, str] = IMPORT_NAMES) -> str:
    """The module a requirement such as ``pydantic-core>=2.41`` is imported as."""
    match = re.match(r"[\w.-]+", requirement)
    assert match, f"not a requirement: {requirement!r}"
    name = match[0].lower()
    return names.get(name, re.sub(r"[-.]+", "_", name))


def imported_modules(source: str) -> Iterator[str]:
    """The top-level modules a file imports, wherever in the file; not relative imports."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (alias.name.partition(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.module.partition(".")[0]


def declared(package: Path) -> set[str]:
    project = tomllib.loads((package / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return {import_name(requirement) for requirement in project.get("dependencies", [])}


def imported(package: Path) -> dict[str, str]:
    """The packages the code imports, each with one file that does."""
    own = {path.stem for path in (package / "src").iterdir()}
    return {
        module: path.relative_to(REPO).as_posix()
        for path in sorted((package / "src").rglob("*.py"))
        for module in imported_modules(path.read_text(encoding="utf-8"))
        if module not in own and module not in sys.stdlib_module_names
    }


def test_packages_are_found():
    folders = {name.partition("/")[0] for name in PACKAGES}
    assert folders - {"features"} == {"packages", "services"}  # there may be no feature


@pytest.mark.parametrize("name", PACKAGES)
def test_every_import_is_declared(name: str):
    found = imported(PACKAGES[name])
    assert found, "no imports found, is the code still in src/?"
    missing = {
        module: file for module, file in found.items() if module not in declared(PACKAGES[name])
    }
    assert missing == {}, (
        f"add them to the dependencies in {name}/pyproject.toml "
        "(or to IMPORT_NAMES here, if the package is listed under another name)"
    )


@pytest.mark.parametrize("name", PACKAGES)
def test_every_dependency_is_imported(name: str):
    needed = {module for folder, module in NEEDED_WITHOUT_IMPORT if folder == name}
    unused = declared(PACKAGES[name]) - imported(PACKAGES[name]).keys() - needed
    assert unused == set(), (
        f"remove them from {name}/pyproject.toml, or name the reason in NEEDED_WITHOUT_IMPORT here"
    )


@pytest.mark.parametrize(("name", "module"), NEEDED_WITHOUT_IMPORT)
def test_exceptions_are_still_needed(name: str, module: str):
    assert module in declared(PACKAGES[name]), "no longer a dependency: remove the exception"
    assert module not in imported(PACKAGES[name]), "imported by now: remove the exception"


@pytest.mark.parametrize(
    ("requirement", "module"),
    [
        ("tg-contracts", "tg_contracts"),
        ("pydantic-core>=2.41", "pydantic_core"),
        ("uvicorn[standard] >= 0.38", "uvicorn"),
        ("PyYAML>=6", "yaml"),
    ],
)
def test_import_name(requirement: str, module: str):
    assert import_name(requirement, {"pyyaml": "yaml"}) == module


def test_imported_modules():
    source = """
import json, fastapi.routing
from pydantic import BaseModel
from . import sibling
from .sibling import thing

def later():
    from tomlkit.items import Table
"""
    assert set(imported_modules(source)) == {"json", "fastapi", "pydantic", "tomlkit"}
