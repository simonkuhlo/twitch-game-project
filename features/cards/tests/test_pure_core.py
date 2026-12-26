"""The rules of the game (``domain/``) are a pure core: no IO, no bus, no asyncio, and nothing
of the feature around them. That is what lets the engine give the same fight for the same seed,
and run without a system."""

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

import tg_feature_cards.domain

DOMAIN = Path(tg_feature_cards.domain.__file__).parent
MODULES = sorted(DOMAIN.rglob("*.py"))
CORE = "tg_feature_cards.domain"
IMPURE = {"asyncio", "http", "logging", "os", "shutil", "socket", "sqlite3", "subprocess", "time"}
"""Modules of the standard library that have to do with the world outside."""


def imports(source: str) -> Iterator[tuple[int, str]]:
    """Line and full name of every imported module."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from ((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "the feature uses absolute imports"
            yield node.lineno, node.module or ""


def is_pure(module: str) -> bool:
    if module == CORE or module.startswith(f"{CORE}."):
        return True
    package = module.partition(".")[0]
    return package == "pydantic" or (package in sys.stdlib_module_names and package not in IMPURE)


@pytest.mark.parametrize("path", MODULES, ids=lambda path: path.relative_to(DOMAIN).as_posix())
def test_the_rules_know_nothing_around_them(path: Path):
    found = imports(path.read_text(encoding="utf-8"))
    assert [f"{path.name}:{line} imports {name}" for line, name in found if not is_pure(name)] == []


@pytest.mark.parametrize(
    ("module", "pure"),
    [
        ("random", True),
        ("collections.abc", True),
        ("pydantic", True),
        ("tg_feature_cards.domain.cards", True),
        ("tg_feature_cards.store", False),
        ("tg_feature_cards", False),
        ("tg_runtime", False),
        ("sqlite3", False),
        ("fastapi", False),
    ],
)
def test_what_is_pure(module: str, pure: bool):
    assert is_pure(module) is pure
