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
from tg_runtime.logs import (
    ConsoleFormatter,
    ContextFilter,
    JsonFormatter,
    LogValue,
    bind_log_context,
    log_context,
    log_fields,
    record_fields,
)
from tg_runtime.reconnect import Backoff, ConnectionMonitor
from tg_runtime.service import Service, Supervisor, UnknownServiceError, run_forever
from tg_runtime.settings import ConfigError, ConfigStore
from tg_runtime.storage import FeatureStorage
from tg_runtime.web import (
    AdminContribution,
    CurrentAdmin,
    CurrentViewer,
    PlayerFinder,
    WebContribution,
    is_admin,
    require_admin,
    require_viewer,
    viewer_of,
)

__all__ = [
    "ActionConfig",
    "ActionHandler",
    "AdminContribution",
    "Backoff",
    "ConfigError",
    "ConfigStore",
    "ConnectionMonitor",
    "ConsoleFormatter",
    "ContextFilter",
    "CueConfig",
    "CurrentAdmin",
    "CurrentViewer",
    "DuplicateCommandHandlerError",
    "EventBus",
    "FeatureConfig",
    "FeatureContext",
    "FeatureDefinition",
    "FeatureStorage",
    "Handler",
    "InMemoryBus",
    "JsonFormatter",
    "LoadedFeature",
    "LogValue",
    "PlayerFinder",
    "Service",
    "Subscription",
    "Supervisor",
    "UnknownServiceError",
    "WebContribution",
    "bind_log_context",
    "discover_features",
    "is_admin",
    "load_features",
    "log_context",
    "log_fields",
    "record_fields",
    "require_admin",
    "require_viewer",
    "run_forever",
    "viewer_of",
]
