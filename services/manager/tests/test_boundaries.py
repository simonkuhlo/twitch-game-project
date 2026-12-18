"""Keeps the import-linter contracts in step with the installed features.

import-linter only checks the packages its config names, so a feature missing from
``[tool.importlinter]`` in the root pyproject.toml would silently escape the rules.
"""

import tomllib
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import pytest

from tg_runtime.features import ENTRY_POINT_GROUP

PYPROJECT = Path(__file__).resolve().parents[3] / "pyproject.toml"
CONFIG: dict[str, Any] = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["tool"][
    "importlinter"
]
FEATURE_MODULES = sorted(
    entry_point.value.partition(":")[0].partition(".")[0]
    for entry_point in entry_points(group=ENTRY_POINT_GROUP)
)


def contract(contract_type: str) -> dict[str, Any]:
    (found,) = [c for c in CONFIG["contracts"] if c["type"] == contract_type]
    return found


def test_features_are_installed():
    assert FEATURE_MODULES


@pytest.mark.parametrize("module", FEATURE_MODULES)
def test_every_feature_is_checked(module: str):
    hint = f"add {module!r} to [tool.importlinter] in pyproject.toml (docs/dev/writing-features.md)"
    assert module in CONFIG["root_packages"], hint
    assert module in contract("forbidden")["source_modules"], hint
    assert module in contract("independence")["modules"], hint
