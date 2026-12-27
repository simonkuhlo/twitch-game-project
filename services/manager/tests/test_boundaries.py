"""Checks design rules no linter knows. Features and infrastructure stay apart:

- import-linter only checks the packages its config names, so a feature missing from
  ``[tool.importlinter]`` in the root pyproject.toml would silently escape the rules.
- It only sees imports, so a feature named in a text, template or default value of the
  infrastructure (``packages/``, ``services/``) is searched for here.

The second half checks that what the game looks like stays in config and assets: no asset names
or colours in Python, and only the theme's colours in the player pages.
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


# --- Presentation is swappable ---------------------------------------------------------------

ALLOWED_LOOK = re.compile(r"\blook-ok: \w")
"""A comment ``look-ok: <reason>`` on a line allows what these tests would complain about."""

LOOKS_GUIDE = "docs/dev/writing-features.md#looks-stay-out-of-code"

ASSET_NAME = re.compile(
    r"[^\s\"'.]\.(?:png|jpe?g|gif|webp|avif|svg|ico|bmp|mp3|ogg|wav|flac|m4a|mp4|webm|css"
    r"|woff2?|ttf|otf)\b",
    re.IGNORECASE,
)
"""A file name, not a bare ``.png``: that is code which handles file types."""
COLOR_FUNCTION = r"\b(?:rgb|hsl)a?\(|\b(?:hwb|lab|lch|oklab|oklch)\("
PYTHON_COLOR = re.compile(rf"#(?:[0-9a-f]{{8}}|[0-9a-f]{{6}})\b|{COLOR_FUNCTION}", re.IGNORECASE)
"""No short ``#abc``: ``#123`` is an issue."""

PAGE_COLOR = re.compile(
    rf"(?<!&)#(?:[0-9a-f]{{8}}|[0-9a-f]{{6}}|[0-9a-f]{{3,4}})\b|{COLOR_FUNCTION}", re.IGNORECASE
)
STYLE_VALUE = re.compile(
    r"(?<![\w-])(?:--[\w-]+|[\w-]*(?:color|background|border|outline|shadow|fill|stroke)[\w-]*)"
    r"\s*:([^;{}\n]*)",
    re.IGNORECASE,
)
"""What a colour can be written into, in a stylesheet or a script: ``borderColor: "red"``."""
COLOR_NAMES = """
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet
brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue
darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange
darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise
darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen
fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred
indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen
lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta
maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue
mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin
navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen
paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red
rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue
slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white
whitesmoke yellow yellowgreen
"""
COLOR_NAME = re.compile(rf"(?<![\w-])(?:{'|'.join(COLOR_NAMES.split())})(?![\w-])", re.IGNORECASE)
SHADE = re.compile(r"(color-mix\([^;]*?),\s*(?:black|white)\b")
"""A darker or lighter theme colour: ``color-mix(in srgb, var(--accent) 80%, black)``."""
FALLBACK = re.compile(r"(var\(--[\w-]+),\s*#[0-9a-f]+(?=\s*\))", re.IGNORECASE)


def is_settings_model(node: ast.AST) -> bool:
    bases = node.bases if isinstance(node, ast.ClassDef) else []
    return any(ast.unparse(base).endswith(("Model", "Settings")) for base in bases)


def python_strings(source: str) -> Iterator[tuple[int, str]]:
    """The strings of a Python file with their line, without docstrings and the defaults of
    settings models. The values in an f-string are shown as ``{}``."""
    skipped: set[int] = set()
    for node in ast.walk(tree := ast.parse(source)):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            skipped.add(id(node.value))
        elif isinstance(node, ast.ClassDef) and is_settings_model(node):
            defaults = [n.value for n in node.body if isinstance(n, ast.AnnAssign) and n.value]
            skipped.update(id(part) for value in defaults for part in ast.walk(value))
        elif isinstance(node, ast.JoinedStr):
            skipped.update(id(part) for part in node.values)
    for node in ast.walk(tree):
        if id(node) in skipped:
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.lineno, node.value
        elif isinstance(node, ast.JoinedStr):
            parts = [p.value if isinstance(p, ast.Constant) else "{}" for p in node.values]
            yield node.lineno, "".join(map(str, parts))


def allowed_lines(source: str) -> set[int]:
    return {n for n, line in enumerate(source.splitlines(), 1) if ALLOWED_LOOK.search(line)}


def looks_in_python(source: str) -> list[int]:
    """The lines of a Python file with an asset name or a colour."""
    found = {
        first_line + text.count("\n", 0, match.start())
        for first_line, text in python_strings(source)
        for pattern in (ASSET_NAME, PYTHON_COLOR)
        for match in pattern.finditer(text)
    }
    return sorted(found - allowed_lines(source))


def fixed_colors(suffix: str, source: str, *, fallbacks: bool = False) -> list[int]:
    """The lines of a page's stylesheet, script or markup with a colour that isn't the theme's."""
    found: set[int] = set()
    for first_line, text in code(suffix, source):
        for number, line in enumerate(text.split("\n"), first_line):
            checked = SHADE.sub(r"\1", FALLBACK.sub(r"\1", line) if fallbacks else line)
            values = " ; ".join(STYLE_VALUE.findall(checked))
            if PAGE_COLOR.search(checked) or COLOR_NAME.search(values):
                found.add(number)
    return sorted(found - allowed_lines(source))


def test_python_names_no_assets_or_colors():
    files = [
        path
        for folder in ("packages", "services", "features")
        for path in sorted((REPO / folder).rglob("*.py"))
        if SKIPPED_FOLDERS.isdisjoint(path.relative_to(REPO).parts)
    ]
    assert files
    found = [
        f"{path.relative_to(REPO).as_posix()}:{line}"
        for path in files
        for line in looks_in_python(path.read_text(encoding="utf-8"))
    ]
    assert not found, "\n".join(["make it a setting, see " + LOOKS_GUIDE, *found])


KIT = REPO / "packages/runtime/src/tg_runtime/kit"
PAGE_FOLDERS = [
    KIT,
    REPO / "services/game/src/tg_game/web/static",
    *sorted(REPO.glob("features/*/src/*/pages")),
]
"""What the player page and its admin area are made of. Not the themes, the cue templates, the
manager or a feature's dev tools: those have a look of their own."""


def test_player_pages_use_the_themes_colors():
    found: list[str] = []
    for folder in PAGE_FOLDERS:
        files = [
            path
            for path in sorted(folder.rglob("*"))
            if path.suffix in {".css", ".js", ".html"}
            and path != KIT / "theme.css"
            and SKIPPED_FOLDERS.isdisjoint(path.relative_to(REPO).parts)
        ]
        assert files, folder
        for path in files:
            source = path.read_text(encoding="utf-8")
            lines = fixed_colors(path.suffix, source, fallbacks=folder == KIT)
            found += [f"{path.relative_to(REPO).as_posix()}:{line}" for line in lines]
    assert not found, "\n".join(["use the theme's colours, see " + LOOKS_GUIDE, *found])


@pytest.mark.parametrize(
    ("source", "lines"),
    [
        ('play("sounds/hit.mp3")', [1]),
        ('x = f"images/{kind}.svg"', [1]),
        ('x = {\n  "color": "#ff0000",\n}', [2]),
        ('x = "a: rgb(1, 2, 3)"', [1]),
        ('x = """\n\n  hit.png\n"""', [3]),
        ('x = "hit.png"  # look-ok: because', []),
        ('x = "hit.png"  # look-ok:', [1]),
        ('IMAGES = {".png", ".jpg"}', []),
        ('x = "see #123 and #123456789"', []),
        ('"""Like hit.png."""\nx = 1  # hit.png\n"""#ff0000"""', []),
        ('class A(StrictModel):\n  x: str = "a.png"\n  y: B = B(z="#ff0000")', []),
        ('class A(StrictModel):\n  def f(self):\n    return "a.png"', [3]),
        ('class A:\n  x: str = "a.png"', [2]),
    ],
)
def test_search_for_looks_in_python(source: str, lines: list[int]):
    assert looks_in_python(source) == lines


@pytest.mark.parametrize(
    ("suffix", "source", "lines"),
    [
        (".css", "a {\n  color: #fff;\n}", [2]),
        (".css", "a { background: linear-gradient(red, var(--bg)) }", [1]),
        (".css", "a { box-shadow: 0 0 2px rgba(0, 0, 0, .5) }", [1]),
        (".css", "a { --mine: tomato }", [1]),
        (".css", "a { color: var(--gold); white-space: nowrap } .red { margin: 0 }", []),
        (".css", "a { color: transparent; border-color: currentColor }", []),
        (".css", "a { color: color-mix(in srgb, var(--x) 80%, black) }", []),
        (".css", "a { color: color-mix(in srgb, var(--x) 80%, red) }", [1]),
        (".css", "/* #fff\n */ a { color: var(--x, #fff) }", [2]),
        (".js", 'x = { borderColor: "red" };', [1]),
        (".js", 'html`<b style="color: #FF0000">&#8722;</b>`', [1]),
        (".js", 'x = "&#8722; red"; // #fff', []),
        (".js", 'const x = "#ff0000"; // look-ok: data', []),
        (".html", '<!-- #fff -->\n<p style="color: red">', [2]),
    ],
)
def test_search_for_fixed_colors(suffix: str, source: str, lines: list[int]):
    assert fixed_colors(suffix, source) == lines


def test_only_the_kit_may_have_fallback_colors():
    source = (
        "a { --x: var(--line, var(--border, #333744)); color: #fff }\nb { top: var(--x, #fff) }"
    )
    assert fixed_colors(".css", source, fallbacks=True) == [1]
    assert fixed_colors(".css", source) == [1, 2]
