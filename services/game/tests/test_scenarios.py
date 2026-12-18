import logging

import pytest

from tg_game import ScenarioConfig, ScenariosSettings, ScenarioTable
from tg_runtime import ConfigError

ACTIONS = ["looter.open_chest", "looter.show_inventory", "duel.challenge"]


def table(**scenarios: ScenarioConfig) -> ScenarioTable:
    return ScenarioTable(ScenariosSettings(scenarios=scenarios), ACTIONS)


def test_globs_expand_in_order_without_duplicates():
    t = table(lobby=ScenarioConfig(scenes=["Lobby"], actions=["looter.*", "*.open_chest"]))

    scenario = t.for_scene("Lobby")

    assert scenario is not None
    assert scenario.actions == ("looter.open_chest", "looter.show_inventory")


def test_scene_names_are_exact():
    t = table(lobby=ScenarioConfig(scenes=["Lobby"], actions=["*"]))

    assert t.for_scene("lobby") is None
    assert t.for_scene(None) is None


def test_fallback_applies_to_unclaimed_and_unknown_scenes():
    settings = ScenariosSettings(
        fallback="idle",
        scenarios={
            "idle": ScenarioConfig(actions=["looter.show_inventory"]),
            "lobby": ScenarioConfig(scenes=["Lobby"], actions=["looter.*"]),
        },
    )
    t = ScenarioTable(settings, ACTIONS)

    assert [t.for_scene(s).name for s in (None, "Elsewhere", "Lobby")] == [  # type: ignore[union-attr]
        "idle",
        "idle",
        "lobby",
    ]


def test_scene_in_two_scenarios_is_an_error():
    with pytest.raises(ConfigError, match="belongs to two scenarios"):
        table(a=ScenarioConfig(scenes=["X"]), b=ScenarioConfig(scenes=["X"]))


def test_unknown_fallback_is_an_error():
    with pytest.raises(ConfigError, match="Fallback scenario 'nope'"):
        ScenarioTable(ScenariosSettings(fallback="nope"), ACTIONS)


def test_pattern_without_match_only_warns(caplog: pytest.LogCaptureFixture):
    with caplog.at_level(logging.WARNING):
        t = table(lobby=ScenarioConfig(scenes=["Lobby"], actions=["gone.*", "duel.*"]))

    assert "'gone.*' matches no enabled action" in caplog.text
    assert t.for_scene("Lobby").actions == ("duel.challenge",)  # type: ignore[union-attr]
