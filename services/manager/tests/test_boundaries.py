"""Keeps features and infrastructure apart where import-linter can't see it.

- import-linter only checks the packages its config names, so a feature missing from
  ``[tool.importlinter]`` in the root pyproject.toml would silently escape the rules.
- It only sees imports, so a feature named in a text, template or default value of the
  infrastructure (``packages/``, ``services/``) is searched for here.
"""

import ast
import io
import re
import tokenize
import tomllib
from collections.abc import Iterator
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import pytest

from tg_runtime.features import ENTRY_POINT_GROUP

REPO = Path(__file__).resolve().parents[3]
PYPROJECT = REPO / "pyproject.toml"
CONFIG: dict[str, Any] = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["tool"][
    "importlinter"
]
ENTRY_POINTS = entry_points(group=ENTRY_POINT_GROUP)
FEATURE_KEYS = sorted(entry_point.name for entry_point in ENTRY_POINTS)
FEATURE_MODULES = sorted(
    entry_point.value.partition(":")[0].partition(".")[0] for entry_point in ENTRY_POINTS
)

SKIPPED_FOLDERS = {"tests", "vendor", "__pycache__"}
"""``vendor`` holds third-party code, which can't know our features."""

# A comment starts at the beginning of a line or after a space, so the // of a URL is none.
_C_COMMENT = r"(?<!\S)/\*.*?\*/"
_HTML_COMMENT = r"<!--.*?-->"
_LINE_COMMENT = r"(?<!\S)//[^\n]*"
COMMENTS = {
    ".css": re.compile(_C_COMMENT, re.DOTALL),
    ".js": re.compile(f"{_C_COMMENT}|{_LINE_COMMENT}", re.DOTALL),
    ".html": re.compile(f"{_HTML_COMMENT}|{_C_COMMENT}|{_LINE_COMMENT}", re.DOTALL),
    ".toml": re.compile(r"(?<!\S)#[^\n]*"),
}
"""Comments by file type. Files of any other type (except Python) are searched whole."""


def contract(contract_type: str) -> dict[str, Any]:
    (found,) = [c for c in CONFIG["contracts"] if c["type"] == contract_type]
    return found


def test_every_feature_folder_is_installed():
    folders = {path.name for path in (REPO / "features").glob("*/src/*") if path.is_dir()}
    assert folders == set(FEATURE_MODULES), "run `uv sync`, or see docs/dev/writing-features.md"


@pytest.mark.parametrize("module", FEATURE_MODULES)
def test_every_feature_is_checked(module: str):
    hint = f"add {module!r} to [tool.importlinter] in pyproject.toml (docs/dev/writing-features.md)"
    assert module in CONFIG["root_packages"], hint
    assert module in contract("forbidden")["source_modules"], hint
    assert module in contract("independence")["modules"], hint


def python_code(source: str) -> Iterator[tuple[int, str]]:
    """The tokens of a Python file with their line, without comments and docstrings.

    A docstring is any string that stands alone as a statement, so the ones below attributes
    count too.
    """
    docstring_lines = {
        line
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
        for line in range(node.lineno, (node.end_lineno or node.lineno) + 1)
    }
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        is_docstring = token.type == tokenize.STRING and token.start[0] in docstring_lines
        if token.type != tokenize.COMMENT and not is_docstring:
            yield token.start[0], token.string


def code(suffix: str, source: str) -> Iterator[tuple[int, str]]:
    """The pieces of a file that count as code, each with the line it starts on."""
    if suffix == ".py":
        yield from python_code(source)
        return
    if comment := COMMENTS.get(suffix):
        # Keep the line breaks of a removed comment, so line numbers stay right.
        source = comment.sub(lambda match: "\n" * match[0].count("\n"), source)
    yield 1, source


def lines_naming(key: str, suffix: str, source: str) -> list[int]:
    """The lines whose code names the feature: its key or its package, in any case."""
    name = re.compile(rf"\b(?:tg_feature_)?{re.escape(key)}\b", re.IGNORECASE)
    return sorted(
        {
            first_line + text.count("\n", 0, match.start())
            for first_line, text in code(suffix, source)
            for match in name.finditer(text)
        }
    )


def infrastructure_files() -> list[Path]:
    return [
        path
        for folder in ("packages", "services")
        for path in sorted((REPO / folder).rglob("*"))
        if path.is_file() and SKIPPED_FOLDERS.isdisjoint(path.relative_to(REPO).parts)
    ]


@pytest.mark.parametrize("key", FEATURE_KEYS)
def test_infrastructure_names_no_feature(key: str):
    files = infrastructure_files()
    assert files
    found: list[str] = []
    for path in files:
        name = path.relative_to(REPO).as_posix()
        if lines_naming(key, "", name):
            found.append(f"{name} (file name)")
        source = path.read_text(encoding="utf-8", errors="replace")
        found += [f"{name}:{line}" for line in lines_naming(key, path.suffix, source)]
    assert found == [], f"infrastructure must not name the feature {key!r}, only comments may"


@pytest.mark.parametrize(
    ("suffix", "source", "lines"),
    [
        (".py", 'x = "duel.start"', [1]),
        (".py", 'x = f"{y} Duel"', [1]),
        (".py", 'x = """\n\n  duel.start\n"""', [3]),
        (".py", "import tg_feature_duel", [1]),
        (".py", "duel = 1  # a comment", [1]),
        (".py", "x = 1  # like duel.start", []),
        (".py", '"""Module, e.g. ``duel``."""\nx: int = 1\n"""Attribute,\ne.g. duel."""', []),
        (".py", "dueling = 1", []),
        (".js", '/* duel\n */\nopen("duel"); // duel', [3]),
        (".js", 'open("https://localhost/f/duel/");', [1]),
        (".css", "/* duel */\n.duel { color: red }", [2]),
        (".html", "<!-- duel -->\n<p>Duel</p>\n<script>\n// duel\n</script>", [2]),
        (".toml", '# duel\ndependencies = ["tg-feature-duel"]  # duel', [2]),
        (".svg", "<!-- duel -->", [1]),
    ],
)
def test_search_skips_only_comments_and_docstrings(suffix: str, source: str, lines: list[int]):
    assert lines_naming("duel", suffix, source) == lines
