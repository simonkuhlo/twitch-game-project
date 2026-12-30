from pathlib import Path

import pytest
from pydantic import BaseModel, JsonValue

from tg_contracts import Message, OverlayClock, OverlayReported, OverlaysRequested, OverlayUpdated
from tg_runtime import (
    ConfigError,
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    merge_patch,
)


class NoSettings(BaseModel):
    pass


@pytest.fixture
def bus() -> InMemoryBus:
    return InMemoryBus()


@pytest.fixture
def ctx(tmp_path: Path, bus: InMemoryBus) -> FeatureContext[NoSettings]:
    (tmp_path / "defaults.toml").write_text(
        '[overlays.fight]\nscript = "overlays/fight.js"\n', encoding="utf-8"
    )

    def setup(ctx: FeatureContext[NoSettings]) -> None:
        pass

    definition = FeatureDefinition(
        key="demo", root=tmp_path, settings_model=NoSettings, setup=setup
    )
    return FeatureContext(definition.load(ConfigStore(tmp_path / "config", environ={})), bus)


@pytest.fixture
def messages(bus: InMemoryBus) -> list[Message]:
    seen: list[Message] = []

    async def record(message: Message) -> None:
        if not isinstance(message, OverlaysRequested):
            seen.append(message)

    bus.subscribe(Message, record)
    return seen


async def test_shows_updates_and_clears(ctx: FeatureContext[NoSettings], messages: list[Message]):
    overlay = ctx.overlay("fight")
    assert ctx.overlay("fight") is overlay
    await overlay.clear()
    assert messages == [], "nothing was shown"

    await overlay.show({"health": 9, "name": "Ann"}, clock=OverlayClock(time=0))
    await overlay.update({"health": 5, "name": None}, events=[{"hit": 4}])
    assert overlay.state == {"health": 5}
    await overlay.clear()
    shown, updated, cleared = messages
    assert isinstance(shown, OverlayReported)
    assert (shown.overlay, shown.state) == ("demo.fight", {"health": 9, "name": "Ann"})
    assert isinstance(updated, OverlayUpdated)
    assert updated.run == shown.run
    assert updated.changes == {"health": 5, "name": None}
    assert updated.events == ({"hit": 4},)
    assert isinstance(cleared, OverlayReported)
    assert (cleared.state, cleared.clock) == ({}, None)
    assert cleared.run != shown.run


async def test_answers_with_the_state_now(
    ctx: FeatureContext[NoSettings], bus: InMemoryBus, messages: list[Message]
):
    overlay = ctx.overlay("fight")
    await overlay.show({"health": 9}, clock=OverlayClock(time=0))
    await overlay.update({"health": 5}, clock=OverlayClock(time=3, running=False))
    messages.clear()
    await bus.publish(OverlaysRequested())
    [answer] = messages
    assert isinstance(answer, OverlayReported)
    assert answer.state == {"health": 5}
    assert answer.clock == OverlayClock(time=3, running=False)


async def test_is_cleared_when_the_feature_stops(
    ctx: FeatureContext[NoSettings], bus: InMemoryBus, messages: list[Message]
):
    await ctx.overlay("fight").show({"health": 9})
    messages.clear()
    await ctx.close()
    [cleared] = messages
    assert isinstance(cleared, OverlayReported)
    assert cleared.state == {}
    await bus.publish(OverlaysRequested())
    assert len(messages) == 1, "it doesn't answer any more"


def test_an_overlay_has_to_be_configured(ctx: FeatureContext[NoSettings]):
    with pytest.raises(ConfigError, match="no overlay 'nope'"):
        ctx.overlay("nope")


@pytest.mark.parametrize(
    ("state", "changes", "merged"),
    [
        ({"a": 1, "b": 2}, {"b": 3, "c": 4}, {"a": 1, "b": 3, "c": 4}),
        ({"a": 1, "b": 2}, {"a": None, "gone": None}, {"b": 2}),
        ({"a": {"x": 1, "y": 2}}, {"a": {"y": None, "z": 3}}, {"a": {"x": 1, "z": 3}}),
        ({"a": [1, 2]}, {"a": [3]}, {"a": [3]}),
        ({"a": 1}, {"a": {"b": {"c": None, "d": 1}}}, {"a": {"b": {"d": 1}}}),
    ],
)
def test_merge_patch(
    state: dict[str, JsonValue], changes: dict[str, JsonValue], merged: dict[str, JsonValue]
):
    before = repr(state)
    assert merge_patch(state, changes) == merged
    assert repr(state) == before, "the old state is left alone"
