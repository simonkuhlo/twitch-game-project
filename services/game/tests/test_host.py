import asyncio
from pathlib import Path

import pytest
from pydantic import BaseModel

from tg_contracts import ActionTriggered, PlayCue, Viewer
from tg_game import GameHost
from tg_runtime import (
    ConfigError,
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    LoadedFeature,
    Supervisor,
)

DEFAULTS = """
[actions.wave]
[actions.sleep]
enabled = false

[cues.waved]
template = "waved.html"
"""


class NoSettings(BaseModel):
    pass


def make_feature(tmp_path: Path, register: bool = True) -> LoadedFeature[NoSettings]:
    (tmp_path / "defaults.toml").write_text(DEFAULTS, encoding="utf-8")

    def setup(ctx: FeatureContext[NoSettings]) -> None:
        async def wave(event: ActionTriggered) -> None:
            await ctx.play_cue("waved", viewer=event.viewer.display_name)

        async def sleep(event: ActionTriggered) -> None:
            raise AssertionError("disabled actions must not run")

        if register:
            ctx.action("wave", wave)
            ctx.action("sleep", sleep)

    definition = FeatureDefinition(
        key="demo", root=tmp_path, settings_model=NoSettings, setup=setup
    )
    return definition.load(ConfigStore(tmp_path / "config", environ={}))


def trigger(action: str) -> ActionTriggered:
    return ActionTriggered(
        action=action,
        viewer=Viewer(id="1", login="alice", display_name="Alice"),
        source="dev",
    )


async def start(bus: InMemoryBus, host: GameHost) -> Supervisor:
    supervisor = Supervisor(bus)
    supervisor.add(host)
    await supervisor.start(host.name)
    await asyncio.sleep(0)  # let the host task subscribe
    return supervisor


async def test_routes_actions_to_feature_handlers(tmp_path: Path):
    bus = InMemoryBus()
    cues: list[PlayCue] = []

    async def record(command: PlayCue) -> None:
        cues.append(command)

    bus.subscribe(PlayCue, record)
    supervisor = await start(bus, GameHost(bus, [make_feature(tmp_path)]))

    await bus.publish(trigger("demo.wave"))
    await bus.publish(trigger("demo.sleep"))  # disabled: ignored
    await bus.publish(trigger("other.thing"))  # unknown: ignored

    assert [c.data for c in cues] == [{"viewer": "Alice"}]
    await supervisor.stop_all()


async def test_stopping_unsubscribes_everything(tmp_path: Path):
    bus = InMemoryBus()
    cues: list[PlayCue] = []

    async def record(command: PlayCue) -> None:
        cues.append(command)

    bus.subscribe(PlayCue, record)
    supervisor = await start(bus, GameHost(bus, [make_feature(tmp_path)]))
    await supervisor.stop_all()

    await bus.publish(trigger("demo.wave"))

    assert cues == []


async def test_enabled_action_without_handler_fails_startup(tmp_path: Path):
    host = GameHost(InMemoryBus(), [make_feature(tmp_path, register=False)])

    with pytest.raises(ConfigError, match=r"without a handler: demo\.wave"):
        await host.run()
