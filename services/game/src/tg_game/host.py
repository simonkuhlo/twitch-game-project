"""The game host: runs features, tracks the active scenario and routes actions.

The host is deliberately ignorant of what any feature does. It only knows the generic
feature API (settings, actions, handlers) and the scenario table from config.
"""

import asyncio
import contextlib
import logging
from collections.abc import Sequence
from functools import partial
from pathlib import Path
from typing import Any

from tg_contracts import (
    ActionTriggerBinding,
    ActionTriggered,
    BroadcasterIdentified,
    BroadcasterRequested,
    CancelShow,
    CompleteRedemption,
    CurrentScenarioRequested,
    CurrentSceneRequested,
    OverlaysRequested,
    PlayerLoggedIn,
    RestartSystem,
    ScenarioChanged,
    SceneChanged,
    TriggerSpec,
    Viewer,
)
from tg_game.scenarios import Scenario, ScenarioTable
from tg_game.web import PlayerWeb
from tg_runtime import (
    ActionHandler,
    ConfigError,
    EventBus,
    FeatureContext,
    LoadedFeature,
    ShowCancelledError,
    StageBusyError,
    Stages,
    Subscription,
    log_context,
    run_forever,
    stages_of,
)

logger = logging.getLogger(__name__)


class GameHost:
    name = "game"

    def __init__(
        self,
        bus: EventBus,
        features: Sequence[LoadedFeature[Any]],
        scenarios: ScenarioTable,
        *,
        data_dir: Path,
        web: PlayerWeb | None = None,
        stages: Stages | None = None,
    ) -> None:
        """``stages``: omitted, it has those of the features' overlays."""
        self._bus = bus
        self.stages = stages or Stages(bus, stages_of(features))
        self._web = web
        self._data_dir = data_dir
        self._features = features
        self._scenarios = scenarios
        self._handlers: dict[str, ActionHandler] = {}
        self._triggers: dict[str, tuple[TriggerSpec, ...]] = {
            key: action.triggers
            for feature in features
            for key, action in feature.enabled_actions.items()
        }
        self._scenario: Scenario | None = None
        self._contexts: list[FeatureContext[Any]] = []
        self._announced: tuple[str, ...] | None = None
        """The available actions last published; ``None`` while the host isn't serving."""
        self._announcements: set[asyncio.Task[None]] = set()

    @property
    def scenario(self) -> Scenario | None:
        """The active scenario, ``None`` if none is."""
        return self._scenario

    @property
    def available_actions(self) -> tuple[str, ...]:
        """What viewers can do now: the actions the active scenario offers, without those
        their feature has switched off."""
        if self._scenario is None:
            return ()
        return tuple(a for a in self._scenario.actions if not self._is_switched_off(a))

    def _is_switched_off(self, action: str) -> bool:
        return any(action in context.switched_off for context in self._contexts)

    async def run(self) -> None:
        contexts = self._contexts = []
        subscriptions: list[Subscription] = []
        try:
            for feature in self._features:
                context = self._create_context(feature)
                # Before the setup: if that fails, what it already opened is closed too.
                contexts.append(context)
                self._set_up(feature, context)
            for context in contexts:
                await context.start()
            subscriptions += [
                self._bus.subscribe(ActionTriggered, self._route),
                self._bus.subscribe(SceneChanged, self._on_scene_changed),
                self._bus.subscribe(CurrentScenarioRequested, self._on_scenario_requested),
                self._bus.subscribe(BroadcasterIdentified, self._on_broadcaster_identified),
                self._bus.subscribe(CancelShow, self._on_cancel_show),
                self._bus.subscribe(OverlaysRequested, self._on_overlays_requested),
            ]
            self.stages.announce()
            logger.info("Game host ready with actions: %s", ", ".join(self._handlers) or "none")
            contributions = [c.web_contribution for c in contexts if c.web_contribution is not None]
            admin = [c.admin_contribution for c in contexts if c.admin_contribution is not None]
            setups = [c.setup_contribution for c in contexts if c.setup_contribution is not None]
            web = (
                self._web.serving(
                    contributions,
                    admin,
                    setups,
                    on_login=self._on_login,
                    on_restart=self._on_restart,
                )
                if self._web is not None
                else contextlib.nullcontext()
            )
            async with web:
                for context in contexts:
                    if (guided := context.setup_contribution) is not None:
                        await context.report_setup(ready=guided.ready)
                await self._serve()
        finally:
            self._announced = None  # switches made while closing are not announced any more
            for subscription in subscriptions:
                subscription.cancel()
            for task in self._announcements:
                task.cancel()
            await asyncio.gather(*self._announcements, return_exceptions=True)
            for context in contexts:
                await context.close()
            self.stages.close()  # what other tasks still show, e.g. action handlers
            self._contexts = []
            self._handlers.clear()
            self._scenario = None

    @property
    def web(self) -> PlayerWeb | None:
        """The player page, if enabled."""
        return self._web

    async def _serve(self) -> None:
        # Until a scene is known, the fallback scenario (if any) is active.
        self._scenario = self._scenarios.for_scene(None)
        await self._publish_scenario()
        # Ask whoever knows the scene (OBS gateway) to tell us, in case it started first.
        await self._bus.publish(CurrentSceneRequested())
        if self._web is not None:  # the broadcaster is an admin of the player page
            await self._bus.publish(BroadcasterRequested())
        await run_forever()

    def _create_context(self, feature: LoadedFeature[Any]) -> FeatureContext[Any]:
        page_url = partial(self._web.page_url, feature.key) if self._web is not None else None
        return FeatureContext(
            feature,
            self._bus,
            data_dir=self._data_dir,
            page_url=page_url,
            on_switched=self._on_switched,
            stages=self.stages,
        )

    def _set_up(self, feature: LoadedFeature[Any], context: FeatureContext[Any]) -> None:
        feature.definition.setup(context)

        enabled = feature.enabled_actions.keys()
        missing = enabled - context.handlers.keys()
        if missing:
            raise ConfigError(
                f"Feature {feature.key!r} configures actions without a handler: "
                f"{', '.join(sorted(missing))}"
            )
        self._handlers.update({k: h for k, h in context.handlers.items() if k in enabled})

    async def _on_broadcaster_identified(self, event: BroadcasterIdentified) -> None:
        if self._web is not None:
            await self._web.set_broadcaster(event.broadcaster)

    async def _on_login(self, viewer: Viewer, from_internet: bool) -> None:
        await self._bus.publish(PlayerLoggedIn(viewer=viewer, from_internet=from_internet))

    async def _on_restart(self, requested_by: str) -> None:
        await self._bus.publish(RestartSystem(requested_by=requested_by))

    # --- Stages ------------------------------------------------------------

    async def _on_cancel_show(self, command: CancelShow) -> None:
        self.stages.cancel(command.stage, command.show)

    async def _on_overlays_requested(self, _: OverlaysRequested) -> None:
        self.stages.announce()

    # --- Scenarios ---------------------------------------------------------

    async def _on_scene_changed(self, event: SceneChanged) -> None:
        scenario = self._scenarios.for_scene(event.scene)
        if scenario == self._scenario:
            logger.debug("Scene %r keeps scenario %s", event.scene, _name(scenario))
            return
        self._scenario = scenario
        logger.info("Scene %r activates scenario %s", event.scene, _name(scenario))
        await self._publish_scenario()

    async def _on_scenario_requested(self, _: CurrentScenarioRequested) -> None:
        await self._publish_scenario()

    def _on_switched(self) -> None:
        """A feature switched an action. Announced in a task of its own: publishing takes until
        the rewards on Twitch are updated, and the feature must not wait for that."""
        if self._announced is None:
            return  # still starting (the first announcement includes it), or stopping
        task = asyncio.create_task(self._announce_switched())
        self._announcements.add(task)
        task.add_done_callback(self._announcements.discard)

    async def _announce_switched(self) -> None:
        # Several switches in a row are one change: the first task announces them all. Nothing
        # to tell either if the scenario doesn't offer the action.
        if self._announced is not None and self.available_actions != self._announced:
            await self._publish_scenario()

    async def _publish_scenario(self) -> None:
        actions = self._announced = self.available_actions
        await self._bus.publish(
            ScenarioChanged(
                scenario=self._scenario.name if self._scenario else None,
                actions=actions,
                bindings=tuple(
                    ActionTriggerBinding(action=action, trigger=trigger)
                    for action in actions
                    for trigger in self._triggers.get(action, ())
                ),
            )
        )

    # --- Actions -----------------------------------------------------------

    async def _route(self, event: ActionTriggered) -> None:
        # Everything logged while handling, also by the feature, carries these fields.
        with log_context(
            action=event.action, viewer=event.viewer.login, redemption=event.redemption_id
        ):
            await self._route_in_context(event)

    async def _route_in_context(self, event: ActionTriggered) -> None:
        handler = self._handlers.get(event.action)
        if handler is None:
            logger.warning("Ignoring unknown or disabled action %s", event.action)
            return
        if event.action not in self.available_actions:
            if self._is_switched_off(event.action):
                logger.info("Ignoring %s: switched off by its feature", event.action)
            else:
                logger.info(
                    "Ignoring %s: not available in scenario %s", event.action, _name(self._scenario)
                )
            if event.redemption_id is not None:
                # The reward was still visible (e.g. the scene just changed): refund it.
                await self._bus.publish(
                    CompleteRedemption(redemption_id=event.redemption_id, outcome="canceled")
                )
            return
        logger.info("%s triggered %s", event.viewer.display_name, event.action)
        try:
            await handler(event)
        except Exception as error:
            if isinstance(error, (ShowCancelledError, StageBusyError)):
                logger.info("%s ended early: %s", event.action, error)
            else:
                logger.exception("Handler of %s failed", event.action)
            if event.redemption_id is not None:
                # Refund, or the redemption would wait in the queue forever. If the handler
                # completed it before failing, the gateway ignores this second completion.
                await self._bus.publish(
                    CompleteRedemption(redemption_id=event.redemption_id, outcome="canceled")
                )


def _name(scenario: Scenario | None) -> str:
    return "<none>" if scenario is None else repr(scenario.name)
