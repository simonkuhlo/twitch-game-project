"""Keeps the documentation in step with the code.

Fails when a settings field, an installed feature, or a feature's action, cue or setting
is not mentioned in the docs, or when a link or table in them is broken. Mentions count
only inside `code spans`, so a field is documented when its name appears like `this` in a
table or text.
"""

import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from tg_contracts import ChannelPointTrigger, ChatCommandTrigger
from tg_game import ScenarioConfig, ScenariosSettings, WebSettings
from tg_manager.manager import LogSettings, ManagerSettings
from tg_manager.system import AppSettings, FeaturesSection, StorageSection
from tg_obs_gateway import ObsSettings
from tg_overlay import OverlaySettings
from tg_runtime import ActionConfig, CueConfig, FeatureDefinition, discover_features
from tg_runtime.settings import read_toml
from tg_twitch_gateway import TwitchSettings

REPO = Path(__file__).resolve().parents[3]
DOCS = REPO / "docs"
FEATURES = discover_features()


def code_spans(path: Path) -> list[str]:
    return re.findall(r"`([^`\n]+)`", path.read_text(encoding="utf-8"))


def undocumented(names: list[str], path: Path) -> list[str]:
    spans = code_spans(path)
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
        OverlaySettings,
        WebSettings,
        ObsSettings,
        TwitchSettings,
        ScenariosSettings,
        ScenarioConfig,
        ActionConfig,
        CueConfig,
        ChannelPointTrigger,
        ChatCommandTrigger,
    ],
)
def test_configuration_reference_covers_every_setting(model: type[BaseModel]):
    assert undocumented(fields(model), DOCS / "guide" / "configuration.md") == []


def feature_readme(feature: FeatureDefinition[Any]) -> Path:
    # <repo>/features/<key>/src/tg_feature_<key>/  →  <repo>/features/<key>/README.md
    return feature.root.parent.parent / "README.md"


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
    )
    assert undocumented(expected, readme) == []
    assert undocumented([key], DOCS / "README.md") == [], "add the feature to docs/README.md"


def pages() -> list[Path]:
    return [*DOCS.rglob("*.md"), *REPO.glob("features/*/README.md"), REPO / "README.md"]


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
            if "://" in path or target.suffix != ".md":
                continue
            if anchor not in anchors(target):
                broken.append(f"{page.relative_to(REPO)} → {path}#{anchor}")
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
            ):
                broken.append(f"{page.relative_to(REPO)} → {target}")
    assert broken == []
