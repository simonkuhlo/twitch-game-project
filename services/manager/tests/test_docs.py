"""Keeps the documentation in step with the code.

Fails when a settings field, an installed feature, or a feature's action, cue or setting
is not mentioned in the docs, when a link or table in them is broken, or when a decision
doesn't name the later one that changed it. Mentions count only inside `code spans`, so a
field is documented when its name appears like `this` in a table or text.
"""

import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from tg_contracts import ChannelPointTrigger, ChatCommandTrigger
from tg_game import (
    ScenarioConfig,
    ScenariosSettings,
    SeasonSettings,
    ThemeSettings,
    WebSettings,
)
from tg_manager.manager import LogSettings, ManagerSettings, SandboxSettings
from tg_manager.system import AppSettings, FeaturesSection, StorageSection
from tg_obs_gateway import ObsSettings
from tg_overlay import OverlaySettings
from tg_runtime import (
    ActionConfig,
    CueConfig,
    FeatureDefinition,
    LiveCueConfig,
    OverlayConfig,
    discover_features,
)
from tg_runtime.settings import read_toml
from tg_twitch_gateway import TwitchSettings

REPO = Path(__file__).resolve().parents[3]
DOCS = REPO / "docs"
FEATURES = discover_features()


def code_spans(path: Path) -> list[str]:
    return re.findall(r"`([^`\n]+)`", path.read_text(encoding="utf-8"))


def undocumented(names: list[str], *paths: Path) -> list[str]:
    spans = [span for path in paths for span in code_spans(path)]
    return [n for n in names if not any(re.search(rf"\b{re.escape(n)}\b", s) for s in spans)]


def fields(model: type[BaseModel]) -> list[str]:
    return list(model.model_fields)


@pytest.mark.parametrize(
    "model",
    [
        AppSettings,
        FeaturesSection,
        StorageSection,
        ManagerSettings,
        LogSettings,
        SandboxSettings,
        OverlaySettings,
        WebSettings,
        ThemeSettings,
        SeasonSettings,
        ObsSettings,
        TwitchSettings,
        ScenariosSettings,
        ScenarioConfig,
        ActionConfig,
        CueConfig,
        LiveCueConfig,
        OverlayConfig,
        ChannelPointTrigger,
        ChatCommandTrigger,
    ],
)
def test_configuration_reference_covers_every_setting(model: type[BaseModel]):
    assert undocumented(fields(model), DOCS / "guide" / "configuration.md") == []


def feature_readme(feature: FeatureDefinition[Any]) -> Path:
    # <repo>/features/<key>/src/tg_feature_<key>/  →  <repo>/features/<key>/README.md
    return feature.root.parent.parent / "README.md"


def feature_pages(folder: Path) -> list[Path]:
    """Where a feature documents itself: its README, and pages by topic if that got long."""
    return [folder / "README.md", *sorted((folder / "docs").rglob("*.md"))]


@pytest.mark.parametrize("key", sorted(FEATURES))
def test_every_feature_is_documented(key: str):
    feature = FEATURES[key]
    readme = feature_readme(feature)
    assert readme.is_file(), f"{readme} is missing"

    defaults = read_toml(feature.defaults_path)
    expected = (
        fields(feature.settings_model)
        + [f"{key}.{name}" for name in defaults.get("actions", {})]
        + [f"{key}.{name}" for name in defaults.get("cues", {})]
        + [f"{key}.{name}" for name in defaults.get("live_cues", {})]
        + [f"{key}.{name}" for name in defaults.get("overlays", {})]
    )
    assert undocumented(expected, *feature_pages(readme.parent)) == []
    assert undocumented([key], DOCS / "README.md") == [], "add the feature to docs/README.md"


def pages() -> list[Path]:
    features = [page.parent for page in REPO.glob("features/*/README.md")]
    return [
        *DOCS.rglob("*.md"),
        *(page for folder in features for page in feature_pages(folder)),
        REPO / "README.md",
    ]


def in_removed_feature(target: Path) -> bool:
    """Pages may link to a feature as an example; without the feature, that is no mistake."""
    folder = REPO / "features"
    path = target.resolve()
    if not path.is_relative_to(folder) or path == folder:
        return False
    return not (folder / path.relative_to(folder).parts[0]).exists()


def prose(page: Path) -> str:
    """The text without code blocks, with the same line numbers."""
    text = page.read_text(encoding="utf-8")
    return re.sub(r"```.*?```", lambda m: "\n" * m[0].count("\n"), text, flags=re.DOTALL)


def anchors(page: Path) -> set[str]:
    """What GitHub makes of the headings: ``#its-text``, numbered if it is there twice."""
    found: set[str] = set()
    for heading in re.findall(r"^#{1,6} (.+)$", prose(page), re.MULTILINE):
        text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
        anchor = re.sub(r"[^\w\- ]", "", text.strip().lower()).replace(" ", "-")
        number = 1
        unique = anchor
        while unique in found:
            unique = f"{anchor}-{number}"
            number += 1
        found.add(unique)
    return found


def test_links_to_headings_resolve():
    broken: list[str] = []
    for page in pages():
        for path, anchor in re.findall(r"\]\(([^)#\s]*)#([^)\s]+)\)", prose(page)):
            target = page.parent / path if path else page
            if "://" in path or target.suffix != ".md" or in_removed_feature(target):
                continue
            if anchor not in anchors(target):
                broken.append(f"{page.relative_to(REPO)} → {path}#{anchor}")
    assert broken == []


def test_every_page_of_a_feature_is_in_its_readme():
    for readme in REPO.glob("features/*/README.md"):
        links = re.findall(r"\]\(([^)#\s]+)", readme.read_text(encoding="utf-8"))
        linked = {(readme.parent / link).resolve() for link in links}
        assert [p for p in feature_pages(readme.parent)[1:] if p.resolve() not in linked] == []


def test_pages_named_in_code_exist():
    """Comments and error messages name a page like ``docs/dev/workflow.md#decisions``."""
    folders = ("packages", "services", "features", "config")
    kinds = {".py", ".toml", ".js", ".html", ".css"}
    found = [p for f in folders for p in (REPO / f).rglob("*") if p.suffix in kinds]
    files = [p for p in found if ".local." not in p.name]  # those are the streamer's own
    broken: list[str] = []
    for file in [*files, REPO / "pyproject.toml", REPO / "conftest.py"]:
        text = file.read_text(encoding="utf-8")
        for path, anchor in re.findall(
            r"(?<![\w/.-])((?:docs|features)/[\w/.-]+\.md)(?:#([\w-]+))?", text
        ):
            # A feature may also name its own pages relative to its own folder
            own = REPO.joinpath(*file.relative_to(REPO).parts[:2]) / path
            target = own if own.is_file() else REPO / path
            if in_removed_feature(target):
                continue
            if not target.is_file() or (anchor and anchor not in anchors(target)):
                broken.append(f"{file.relative_to(REPO)} → {path}#{anchor}")
    assert broken == []


def test_tables_are_not_torn_apart():
    """A table starts with a header and a ``|---|`` line; after a blank line, rows are text."""
    torn: list[str] = []
    for page in pages():
        lines = ["", *prose(page).splitlines(), ""]
        for number in range(1, len(lines) - 1):
            starts = lines[number].startswith("|") and not lines[number - 1].startswith("|")
            if starts and re.fullmatch(r"\|[\s:|-]+\|", lines[number + 1]) is None:
                torn.append(f"{page.relative_to(REPO)}:{number}")
    assert torn == []


def test_relative_links_in_docs_resolve():
    broken: list[str] = []
    for page in pages():
        for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", page.read_text(encoding="utf-8")):
            if (
                not target.startswith(("http://", "https://"))
                and not (page.parent / target).exists()
                and not in_removed_feature(page.parent / target)
            ):
                broken.append(f"{page.relative_to(REPO)} → {target}")
    assert broken == []


# "extends 66", "revises 75 and 76", "extends decision #8", "replaces the 8-point rule of 87"
CHANGES_DECISIONS = re.compile(
    r"\b(?:revises|extends|narrows|completes|replaces) (?:the [^|.;,()]* of )?"
    r"(?:decisions? )?(#?\d+\b(?:(?:, and |, | and )#?\d+\b)*)",
    re.IGNORECASE,
)


def missing_references_back(decisions: str) -> list[str]:
    """Decisions that change an older one which doesn't mention them."""
    rows = {
        int(number): text
        for number, text in re.findall(r"^\| (\d+) \|(.*)$", decisions, re.MULTILINE)
    }
    return [
        f"{number} changes {changed}, but {changed} doesn't mention {number}"
        for number, text in rows.items()
        for numbers in CHANGES_DECISIONS.findall(text)
        for changed in map(int, re.findall(r"\d+", numbers))
        if re.search(rf"\b{number}\b", rows.get(changed, "")) is None
    ]


def test_changed_decisions_name_what_changed_them():
    decisions = (DOCS / "decisions.md").read_text(encoding="utf-8")
    assert missing_references_back(decisions) == []


@pytest.mark.parametrize(
    ("change", "changed"),
    [
        ("(extends 1)", [1]),
        ("Revises #1 and #2", [1, 2]),
        ("completes 1, 2 and 3", [1, 2, 3]),
        ("narrows decision #2, which still holds", [2]),
        ("Replaces the 8-point rule of 3: too coarse", [3]),
        ("*(extended by 1)*", []),
        ("replaces the old page", []),
    ],
)
def test_a_missing_reference_back_names_both_decisions(change: str, changed: list[int]):
    older = "| 1 | One | Why |\n| 2 | Two | Why |\n| 3 | Three | Why |\n"
    row = f"| 14 | Fourteen | {change} |\n"
    assert missing_references_back(older + row) == [
        f"14 changes {n}, but {n} doesn't mention 14" for n in changed
    ]
    assert missing_references_back(older.replace("Why", "*(see 14)*") + row) == []
