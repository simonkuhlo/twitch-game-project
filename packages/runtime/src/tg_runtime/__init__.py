"""Runtime infrastructure shared by services and features: bus, lifecycle, settings, feature API."""

from tg_runtime.bus import (
    DuplicateCommandHandlerError,
    EventBus,
    Handler,
    InMemoryBus,
    Subscription,
)
from tg_runtime.features import (
    ActionConfig,
    ActionHandler,
    CueConfig,
    FeatureConfig,
    FeatureContext,
    FeatureDefinition,
    LoadedFeature,
    discover_features,
    load_features,
)
from tg_runtime.service import Service, Supervisor, UnknownServiceError, run_forever
from tg_runtime.settings import ConfigError, ConfigStore
from tg_runtime.storage import FeatureStorage

__all__ = [
    "ActionConfig",
    "ActionHandler",
    "ConfigError",
    "ConfigStore",
    "CueConfig",
    "DuplicateCommandHandlerError",
    "EventBus",
    "FeatureConfig",
    "FeatureContext",
    "FeatureDefinition",
    "FeatureStorage",
    "Handler",
    "InMemoryBus",
    "LoadedFeature",
    "Service",
    "Subscription",
    "Supervisor",
    "UnknownServiceError",
    "discover_features",
    "load_features",
    "run_forever",
]
