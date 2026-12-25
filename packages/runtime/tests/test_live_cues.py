from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, JsonValue

from tg_contracts import (
    CueClock,
    LiveCueEnded,
    LiveCuesRequested,
    LiveCueStarted,
    LiveCueUpdated,
    Message,
)
from tg_runtime import (
    ConfigError,
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    LiveCue,
    LoadedFeature,
    Stopwatch,
    merge_patch,
)


class NoSettings(BaseModel):
    pass


def load(tmp_path: Path, script: str = "cues/fight.js") -> LoadedFeature[NoSettings]:
    (tmp_path / "defaults.toml").write_text(
        f'[live_cues.fight]\nscript = "{script}"\n', encoding="utf-8"
    )

    def setup(ctx: FeatureContext[NoSettings]) -> None:
        pass

    definition = FeatureDefinition(
        key="demo", root=tmp_path, settings_model=NoSettings, setup=setup
    )
    return definition.load(ConfigStore(tmp_path / "config", environ={}))


def recording(bus: InMemoryBus) -> list[Message]:
    messages: list[Message] = []

    async def record(message: Message) -> None:
        messages.append(message)

    bus.subscribe(Message, record)
    return messages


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


def test_a_stopwatch_leaves_out_the_pauses():
    now = 100.0
    watch = Stopwatch(lambda: now)
    now = 103
    watch.resume()  # runs already
    assert watch.clock() == CueClock(time=3, running=True)
    watch.pause()
    now = 110
    watch.pause()
    assert watch.clock() == CueClock(time=3, running=False)
    watch.resume()
    now = 111
    assert watch.time == 4


async def test_a_live_cue_tells_what_changed_and_repeats_its_state_on_request():
    bus = InMemoryBus()
    messages = recording(bus)
    ended: list[LiveCue] = []
    cue = LiveCue(bus, "demo.fight", on_end=ended.append)
    await cue.start({"health": 100}, clock=CueClock(time=2, running=False))
    await cue.update({"health": 80}, events=[{"hit": 20}])
    await bus.publish(LiveCuesRequested())
    await cue.end({"winner": "Ann"})
    await cue.end()
    await cue.update({"health": 1})
    await bus.publish(LiveCuesRequested())

    started, updated, _, repeated, end, _ = messages
    assert isinstance(started, LiveCueStarted)
    assert (started.cue, started.state) == ("demo.fight", {"health": 100})
    assert isinstance(updated, LiveCueUpdated)
    assert (updated.changes, updated.events) == ({"health": 80}, ({"hit": 20},))
    assert isinstance(repeated, LiveCueStarted)
    assert (repeated.live_cue, repeated.state) == (cue.id, {"health": 80})
    assert repeated.clock == CueClock(time=2, running=False)
    assert isinstance(end, LiveCueEnded)
    assert end.changes == {"winner": "Ann"}
    assert ended == [cue]
    assert cue.state == {"health": 80, "winner": "Ann"}


async def test_a_feature_starts_live_cues_and_they_end_with_it(tmp_path: Path):
    bus = InMemoryBus()
    messages = recording(bus)
    ctx = FeatureContext(load(tmp_path), bus)
    over = await ctx.start_live_cue("fight")
    await over.end()
    cue = await ctx.start_live_cue("fight", clock=CueClock(time=0), fighters=["Ann"])
    assert isinstance(messages[-1], LiveCueStarted)
    assert messages[-1].state == {"fighters": ["Ann"]}

    messages.clear()
    await ctx.close()
    assert [m.live_cue for m in messages if isinstance(m, LiveCueEnded)] == [cue.id]
    assert len(messages) == 1

    with pytest.raises(ConfigError, match="typo"):
        await ctx.start_live_cue("typo")


@pytest.mark.parametrize("script", ["cues/fight.html", "cues/fight.png", "js"])
def test_a_live_cue_needs_a_javascript_file(tmp_path: Path, script: Any):
    with pytest.raises(ConfigError, match="script"):
        load(tmp_path, script)
