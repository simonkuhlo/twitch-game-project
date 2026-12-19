"""Keeps the documentation in step with the code.

Fails when a settings field, an installed feature, or a feature's action, cue or setting
is not mentioned in the docs. Mentions count only inside `code spans`, so a field is
documented when its name appears like `this` in a table or text.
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


def test_relative_links_in_docs_resolve():
    pages = [*DOCS.rglob("*.md"), *REPO.glob("features/*/README.md"), REPO / "README.md"]
    broken: list[str] = []
    for page in pages:
        for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", page.read_text(encoding="utf-8")):
            if (
                not target.startswith(("http://", "https://"))
                and not (page.parent / target).exists()
            ):
                broken.append(f"{page.relative_to(REPO)} → {target}")
    assert broken == []
