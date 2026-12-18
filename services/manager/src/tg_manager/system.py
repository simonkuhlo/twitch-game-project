"""Building the whole system from configuration.

This is the *composition root*: the only module that knows which services exist. It still
knows nothing about specific features; those are discovered and enabled through config.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from tg_game import GameHost, ScenariosSettings, ScenarioTable
from tg_obs_gateway import ObsGateway, ObsSettings
from tg_overlay import OverlayService, OverlaySettings
from tg_runtime import (
    ConfigStore,
    FeatureDefinition,
    InMemoryBus,
    LoadedFeature,
    Supervisor,
    discover_features,
    load_features,
)
from tg_twitch_gateway import TwitchGateway, TwitchSettings

logger = logging.getLogger(__name__)


class FeaturesSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: list[str] = []


class StorageSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_dir: Path = Path("data")
    """Feature databases go here (``<data_dir>/<feature>.sqlite3``). Relative to the cwd."""


class AppSettings(BaseModel):
    """``config/app.toml``."""

    model_config = ConfigDict(extra="forbid")

    features: FeaturesSection = FeaturesSection()
    storage: StorageSection = StorageSection()


@dataclass(frozen=True)
class System:
    bus: InMemoryBus
    supervisor: Supervisor
    features: list[LoadedFeature[Any]]
    game: GameHost
    scenarios: ScenarioTable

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
    )

    actions = [key for feature in features for key in feature.enabled_actions]
    scenarios = ScenarioTable(store.load("scenarios", ScenariosSettings), actions)
    obs = store.load("obs", ObsSettings)
    twitch = store.load("twitch", TwitchSettings)

    bus = InMemoryBus()
    supervisor = Supervisor(bus)
    game = GameHost(bus, features, scenarios, data_dir=app.storage.data_dir)
    supervisor.add(game)
    supervisor.add(OverlayService(bus, features, store.load("overlay", OverlaySettings)))
    if obs.enabled:
        supervisor.add(ObsGateway(bus, obs))
    if twitch.enabled:
        supervisor.add(TwitchGateway(bus, twitch))
    return System(bus=bus, supervisor=supervisor, features=features, game=game, scenarios=scenarios)
