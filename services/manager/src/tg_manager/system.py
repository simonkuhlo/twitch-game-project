"""Building the whole system from configuration.

This is the *composition root*: the only module that knows which services exist. It still
knows nothing about specific features; those are discovered and enabled through config.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from tg_game import (
    GameHost,
    PlayerWeb,
    ScenariosSettings,
    ScenarioTable,
    TwitchApp,
    WebSettings,
)
from tg_manager.config_editor import ConfigSection
from tg_obs_gateway import ObsGateway, ObsSettings
from tg_overlay import DEMO_OVERLAY, Demo, OverlayService, OverlaySettings
from tg_runtime import (
    ConfigStore,
    FeatureDefinition,
    InMemoryBus,
    LoadedFeature,
    Stages,
    Supervisor,
    discover_features,
    load_features,
    stages_of,
)
from tg_runtime.features import ENTRY_POINT_GROUP
from tg_runtime.settings import read_toml
from tg_twitch_gateway import TwitchGateway, TwitchSettings

logger = logging.getLogger(__name__)


class FeaturesSection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    enabled: list[str] = []
    """Installed features to activate, in this order."""


class StorageSection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    data_dir: Path = Path("data")
    """Feature databases go here (``<data_dir>/<feature>.sqlite3``), and features' own
    files (``<data_dir>/<feature>/``). Relative to the cwd."""


class AppSettings(BaseModel):
    """``config/app.toml``."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    features: FeaturesSection = FeaturesSection()
    storage: StorageSection = StorageSection()


def config_sections(available: Mapping[str, FeatureDefinition[Any]]) -> list[ConfigSection]:
    """Every configuration file :func:`build_system` reads, for the settings UI."""
    versions = feature_versions()
    return [
        ConfigSection(key="app", title="App", model=AppSettings),
        ConfigSection(key="scenarios", title="Scenarios", model=ScenariosSettings),
        ConfigSection(key="overlay", title="Overlay", model=OverlaySettings),
        ConfigSection(key="web", title="Player page", model=WebSettings),
        ConfigSection(key="obs", title="OBS", model=ObsSettings),
        ConfigSection(key="twitch", title="Twitch", model=TwitchSettings),
        *(
            ConfigSection(
                key=f"features/{key}",
                title=f"Feature: {key}",
                model=feature.config_model(),
                defaults=read_toml(feature.defaults_path),
                versions=versions.get(key, {}),
            )
            for key, feature in sorted(available.items())
        ),
    ]


def feature_versions() -> dict[str, dict[str, str]]:
    """The package name and version of every installed feature, by feature key."""
    found: dict[str, dict[str, str]] = {}
    for entry_point in entry_points(group=ENTRY_POINT_GROUP):
        if entry_point.dist is not None:
            found[entry_point.name] = {entry_point.dist.name: entry_point.dist.version}
    return found


@dataclass(frozen=True)
class System:
    bus: InMemoryBus
    supervisor: Supervisor
    features: list[LoadedFeature[Any]]
    game: GameHost
    scenarios: ScenarioTable
    overlay: OverlayService
    demo: Demo

    @property
    def actions(self) -> list[str]:
        """Fully qualified keys of all enabled actions."""
        return [key for feature in self.features for key in feature.enabled_actions]


def build_system(
    config_dir: Path,
    *,
    environ: Mapping[str, str] | None = None,
    available: Mapping[str, FeatureDefinition[Any]] | None = None,
) -> System:
    """Load and validate all configuration and create (but don't start) every service."""
    store = ConfigStore(config_dir, environ=environ)
    app = store.load("app", AppSettings)
    features = load_features(
        store,
        app.features.enabled,
        discover_features() if available is None else available,
        data_dir=app.storage.data_dir,
    )

    actions = [key for feature in features for key in feature.enabled_actions]
    scenarios = ScenarioTable(store.load("scenarios", ScenariosSettings), actions)
    obs = store.load("obs", ObsSettings)
    twitch = store.load("twitch", TwitchSettings)
    web = store.load("web", WebSettings)

    bus = InMemoryBus()
    supervisor = Supervisor(bus)
    player_web = None
    if web.enabled:
        app_on_twitch = TwitchApp(
            twitch.client_id, auth_url=twitch.auth_url, api_url=twitch.api_url
        )
        player_web = PlayerWeb(web, app_on_twitch, data_dir=app.storage.data_dir)
    overlay_settings = store.load("overlay", OverlaySettings)
    stages = Stages(bus, {**stages_of(features), DEMO_OVERLAY: overlay_settings.demo_overlay.stage})
    game = GameHost(
        bus,
        features,
        scenarios,
        data_dir=app.storage.data_dir,
        web=player_web,
        stages=stages,
    )
    supervisor.add(game)
    overlay = OverlayService(bus, features, overlay_settings)
    supervisor.add(overlay)
    if obs.enabled:
        supervisor.add(ObsGateway(bus, obs))
    if twitch.enabled:
        supervisor.add(TwitchGateway(bus, twitch))
    return System(
        bus=bus,
        supervisor=supervisor,
        features=features,
        game=game,
        scenarios=scenarios,
        overlay=overlay,
        demo=Demo(bus, stages, DEMO_OVERLAY),
    )
