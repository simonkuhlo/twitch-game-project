"""The game host: runs features and routes triggered actions to their handlers.

The host is deliberately ignorant of what any feature does. It only knows the generic
feature API: settings, actions and their handlers.
"""

import logging
from collections.abc import Sequence
from typing import Any

from tg_contracts import ActionTriggered
from tg_runtime import (
    ActionHandler,
    ConfigError,
    EventBus,
    FeatureContext,
    LoadedFeature,
    run_forever,
)

logger = logging.getLogger(__name__)


class GameHost:
    name = "game"

    def __init__(self, bus: EventBus, features: Sequence[LoadedFeature[Any]]) -> None:
        self._bus = bus
        self._features = features
        self._handlers: dict[str, ActionHandler] = {}

    async def run(self) -> None:
        contexts = [self._set_up(feature) for feature in self._features]
        subscription = self._bus.subscribe(ActionTriggered, self._route)
        logger.info("Game host ready with actions: %s", ", ".join(self._handlers) or "none")
        try:
            await run_forever()
        finally:
            subscription.cancel()
            for context in contexts:
                context.close()
            self._handlers.clear()

    def _set_up(self, feature: LoadedFeature[Any]) -> FeatureContext[Any]:
        context = FeatureContext(feature, self._bus)
        feature.definition.setup(context)

        enabled = {
            feature.qualify(name)
            for name, action in feature.config.actions.items()
            if action.enabled
        }
        missing = enabled - context.handlers.keys()
        if missing:
            raise ConfigError(
                f"Feature {feature.key!r} configures actions without a handler: "
                f"{', '.join(sorted(missing))}"
            )
        self._handlers.update({k: h for k, h in context.handlers.items() if k in enabled})
        return context

    async def _route(self, event: ActionTriggered) -> None:
        handler = self._handlers.get(event.action)
        if handler is None:
            logger.warning("Ignoring unknown or disabled action %s", event.action)
            return
        logger.info("%s triggered %s", event.viewer.display_name, event.action)
        await handler(event)
