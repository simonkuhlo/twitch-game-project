"""Scenarios: which actions are available, depending on the current scene.

Scenarios are pure configuration (``config/scenarios.toml``)::

    fallback = "idle"                 # optional: used when no scenario claims the scene

    [scenarios.lobby]
    scenes = ["Lobby", "Just Chatting"]
    actions = ["looter.*"]            # glob patterns over action keys
"""

import fnmatch
import logging
from collections.abc import Iterable
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from tg_runtime import ConfigError

logger = logging.getLogger(__name__)


class ScenarioConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    scenes: list[str] = []
    """Scene names (exact, case-sensitive) that activate this scenario."""
    actions: list[str] = []
    """Action keys or glob patterns (``looter.*``, ``*``) available in this scenario."""


class ScenariosSettings(BaseModel):
    """``config/scenarios.toml``."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    fallback: str | None = None
    """Scenario used when the current scene belongs to no scenario, or no scene is known yet."""
    scenarios: dict[str, ScenarioConfig] = {}


@dataclass(frozen=True)
class Scenario:
    name: str
    actions: tuple[str, ...]


class ScenarioTable:
    """Resolves a scene name to its scenario. Built and validated once at startup."""

    def __init__(self, settings: ScenariosSettings, available_actions: Iterable[str]) -> None:
        available = list(available_actions)
        self._by_scene: dict[str, Scenario] = {}
        self._scenarios: dict[str, Scenario] = {}

        for name, config in settings.scenarios.items():
            actions = _expand(name, config.actions, available)
            scenario = Scenario(name=name, actions=actions)
            self._scenarios[name] = scenario
            for scene in config.scenes:
                if scene in self._by_scene:
                    raise ConfigError(
                        f"Scene {scene!r} belongs to two scenarios: "
                        f"{self._by_scene[scene].name!r} and {name!r}"
                    )
                self._by_scene[scene] = scenario

        if settings.fallback is not None and settings.fallback not in self._scenarios:
            raise ConfigError(
                f"Fallback scenario {settings.fallback!r} is not defined in [scenarios]"
            )
        self._fallback = None if settings.fallback is None else self._scenarios[settings.fallback]

    @property
    def names(self) -> list[str]:
        return list(self._scenarios)

    def for_scene(self, scene: str | None) -> Scenario | None:
        """The scenario for ``scene``; the fallback (or ``None``) if no scenario claims it."""
        if scene is not None and scene in self._by_scene:
            return self._by_scene[scene]
        return self._fallback


def _expand(scenario: str, patterns: list[str], available: list[str]) -> tuple[str, ...]:
    actions: list[str] = []
    for pattern in patterns:
        matches = [a for a in available if fnmatch.fnmatchcase(a, pattern)]
        if not matches:
            # A warning, not an error: disabling a feature shouldn't require editing scenarios.
            logger.warning(
                "Scenario %r: %r matches no enabled action (available: %s)",
                scenario,
                pattern,
                ", ".join(available) or "none",
            )
        actions.extend(a for a in matches if a not in actions)
    return tuple(actions)
