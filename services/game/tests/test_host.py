import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import BaseModel

from tg_contracts import (
    ActionTriggered,
    CancelShow,
    ChatCommandTrigger,
    Command,
    CompleteRedemption,
    CurrentScenarioRequested,
    CurrentSceneRequested,
    Message,
    OverlaysRequested,
    PlayCue,
    ScenarioChanged,
    SceneChanged,
    StageChanged,
    Viewer,
)
from tg_game import GameHost, ScenarioConfig, ScenariosSettings, ScenarioTable
from tg_runtime import (
    ConfigError,
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    FeatureStorage,
    InMemoryBus,
    LoadedFeature,
    Supervisor,
)

DEFAULTS = """
[actions.wave]
triggers = [{ kind = "chat_command", command = "wave" }]
[actions.sleep]
enabled = false
[actions.dance]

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

        async def dance(event: ActionTriggered) -> None:
            if event.user_input == "trip":
                raise RuntimeError("tripped")
            await ctx.play_cue("waved", viewer="dancer")

        if register:
            ctx.action("wave", wave)
            ctx.action("sleep", sleep)
            ctx.action("dance", dance)

    definition = FeatureDefinition(
        key="demo", root=tmp_path, settings_model=NoSettings, setup=setup
    )
    return definition.load(ConfigStore(tmp_path / "config", environ={}))


LOBBY_AND_STAGE = ScenariosSettings(
    scenarios={
        "lobby": ScenarioConfig(scenes=["Lobby"], actions=["demo.wave"]),
        "stage": ScenarioConfig(scenes=["Stage"], actions=["demo.*"]),
    }
)
EVERYTHING = ScenariosSettings(fallback="all", scenarios={"all": ScenarioConfig(actions=["*"])})


def trigger(
    action: str, redemption_id: str | None = None, user_input: str | None = None
) -> ActionTriggered:
    return ActionTriggered(
        action=action,
        viewer=Viewer(id="1", login="alice", display_name="Alice"),
        source="dev",
        redemption_id=redemption_id,
        user_input=user_input,
    )


class Recorder:
    """Records every message on the bus (subscribing to the base type never conflicts)."""

    def __init__(self, bus: InMemoryBus) -> None:
        self.messages: list[Message] = []
        self.host_ready = asyncio.Event()
        bus.subscribe(Message, self._record)

    async def _record(self, message: Message) -> None:
        self.messages.append(message)
        if isinstance(message, CurrentSceneRequested):  # the host's last startup step
            self.host_ready.set()

    def of[M: Message](self, message_type: type[M]) -> list[M]:
        return [m for m in self.messages if isinstance(m, message_type)]


async def start(
    tmp_path: Path, settings: ScenariosSettings, register: bool = True
) -> tuple[InMemoryBus, Recorder, Supervisor]:
    bus = InMemoryBus()
    recorder = Recorder(bus)

    async def overlay(command: PlayCue) -> None: ...

    async def twitch(command: CompleteRedemption) -> None: ...

    bus.subscribe(PlayCue, overlay)
    bus.subscribe(CompleteRedemption, twitch)
    feature = make_feature(tmp_path, register)
    table = ScenarioTable(settings, feature.enabled_actions)
    supervisor = Supervisor(bus)
    supervisor.add(GameHost(bus, [feature], table, data_dir=tmp_path / "data"))
    await supervisor.start_all()
    if register:
        await asyncio.wait_for(recorder.host_ready.wait(), timeout=30)
    return bus, recorder, supervisor


async def test_routes_actions_of_the_active_scenario(tmp_path: Path):
    bus, recorder, supervisor = await start(tmp_path, EVERYTHING)

    await bus.publish(trigger("demo.wave"))
    await bus.publish(trigger("demo.sleep"))  # disabled: ignored
    await bus.publish(trigger("other.thing"))  # unknown: ignored
    await supervisor.stop_all()

    assert [c.data for c in recorder.of(PlayCue)] == [{"viewer": "Alice"}]


async def test_announces_fallback_and_asks_for_the_scene_on_start(tmp_path: Path):
    _, recorder, supervisor = await start(tmp_path, EVERYTHING)
    await supervisor.stop_all()

    [scenario] = recorder.of(ScenarioChanged)
    assert scenario.scenario == "all"
    assert scenario.actions == ("demo.wave", "demo.dance")
    assert [b.action for b in scenario.bindings] == ["demo.wave"]
    assert scenario.bindings[0].trigger == ChatCommandTrigger(command="wave")
    assert len(recorder.of(CurrentSceneRequested)) == 1


async def test_scene_changes_switch_scenarios(tmp_path: Path):
    bus, recorder, supervisor = await start(tmp_path, LOBBY_AND_STAGE)

    await bus.publish(SceneChanged(scene="Lobby"))
    await bus.publish(SceneChanged(scene="Lobby"))  # same scenario: no new event
    await bus.publish(SceneChanged(scene="Stage"))
    await bus.publish(SceneChanged(scene="Elsewhere"))  # no scenario, no fallback
    await supervisor.stop_all()

    changes = recorder.of(ScenarioChanged)
    assert [c.scenario for c in changes] == [None, "lobby", "stage", None]
    assert changes[1].actions == ("demo.wave",)
    assert changes[2].actions == ("demo.wave", "demo.dance")
    assert changes[3].actions == ()


async def test_actions_outside_the_scenario_are_ignored_and_refunded(tmp_path: Path):
    bus, recorder, supervisor = await start(tmp_path, LOBBY_AND_STAGE)
    await bus.publish(SceneChanged(scene="Lobby"))

    await bus.publish(trigger("demo.dance"))
    await bus.publish(trigger("demo.dance", redemption_id="r-1"))
    await supervisor.stop_all()

    assert recorder.of(PlayCue) == []
    [refund] = recorder.of(CompleteRedemption)
    assert (refund.redemption_id, refund.outcome) == ("r-1", "canceled")


async def test_failing_handlers_refund_the_redemption(tmp_path: Path):
    bus, recorder, supervisor = await start(tmp_path, EVERYTHING)

    await bus.publish(trigger("demo.dance", user_input="trip"))  # nothing to refund
    await bus.publish(trigger("demo.dance", redemption_id="r-2", user_input="trip"))
    await supervisor.stop_all()

    [refund] = recorder.of(CompleteRedemption)
    assert (refund.redemption_id, refund.outcome) == ("r-2", "canceled")


@asynccontextmanager
async def switching(
    tmp_path: Path, settings: ScenariosSettings, *, off: tuple[str, ...] = ()
) -> AsyncGenerator[tuple[InMemoryBus, Recorder, FeatureContext[NoSettings], GameHost]]:
    """A running host with the demo feature, and the context to switch its actions with."""
    contexts: list[FeatureContext[NoSettings]] = []
    loaded = make_feature(tmp_path)

    def setup(ctx: FeatureContext[NoSettings]) -> None:
        loaded.definition.setup(ctx)
        for name in off:
            ctx.switch_action(name, on=False)
        contexts.append(ctx)

    feature = replace(loaded, definition=replace(loaded.definition, setup=setup))
    bus = InMemoryBus()
    recorder = Recorder(bus)
    table = ScenarioTable(settings, feature.enabled_actions)
    host = GameHost(bus, [feature], table, data_dir=tmp_path / "data")
    supervisor = Supervisor(bus)
    supervisor.add(host)
    await supervisor.start_all()
    try:
        await asyncio.wait_for(recorder.host_ready.wait(), timeout=30)
        yield bus, recorder, contexts[0], host
    finally:
        await supervisor.stop_all()


async def settle() -> None:
    """Let background tasks run that don't wait for anything outside."""
    for _ in range(20):
        await asyncio.sleep(0)


async def test_features_switch_their_actions_on_and_off(tmp_path: Path):
    async with switching(tmp_path, EVERYTHING, off=("wave",)) as (bus, recorder, ctx, host):
        await bus.publish(trigger("demo.wave"))
        assert recorder.of(PlayCue) == []

        ctx.switch_action("wave", on=True)
        ctx.switch_action("dance", on=False)
        assert host.available_actions == ("demo.wave",)
        await bus.publish(trigger("demo.wave"))  # applies at once, before it is announced
        assert len(recorder.of(PlayCue)) == 1
        await settle()

        ctx.switch_action("wave", on=False)
        await settle()

    changes = recorder.of(ScenarioChanged)
    assert [c.actions for c in changes] == [("demo.dance",), ("demo.wave",), ()]
    assert [len(c.bindings) for c in changes] == [0, 1, 0]
    assert {c.scenario for c in changes} == {"all"}


async def test_redemptions_of_a_switched_off_action_are_refunded(tmp_path: Path):
    async with switching(tmp_path, EVERYTHING) as (bus, recorder, ctx, _):
        ctx.switch_action("wave", on=False)
        await bus.publish(trigger("demo.wave", redemption_id="r-3"))

    assert recorder.of(PlayCue) == []
    [refund] = recorder.of(CompleteRedemption)
    assert (refund.redemption_id, refund.outcome) == ("r-3", "canceled")


async def test_switching_needs_the_scenario_too(tmp_path: Path):
    async with switching(tmp_path, LOBBY_AND_STAGE, off=("dance",)) as (bus, recorder, ctx, host):
        await bus.publish(SceneChanged(scene="Lobby"))  # doesn't offer dance
        before = len(recorder.of(ScenarioChanged))
        ctx.switch_action("dance", on=True)
        await settle()
        assert host.available_actions == ("demo.wave",)
        assert len(recorder.of(ScenarioChanged)) == before, "nothing changed for viewers"

        ctx.switch_action("wave", on=False)
        await bus.publish(SceneChanged(scene="Stage"))  # the switch survives a scene change
        assert recorder.of(ScenarioChanged)[-1].actions == ("demo.dance",)


async def test_switching_does_not_wait_for_the_gateways(tmp_path: Path):
    async with switching(tmp_path, EVERYTHING) as (bus, recorder, ctx, _):
        cancelled = asyncio.Event()

        async def slow_gateway(_: ScenarioChanged) -> None:
            try:
                await asyncio.sleep(3600)
            finally:
                cancelled.set()

        bus.subscribe(ScenarioChanged, slow_gateway)
        ctx.switch_action("dance", on=False)
        await settle()
        ctx.switch_action("wave", on=False)  # announced although the first one is still going
        await settle()
        assert [c.actions for c in recorder.of(ScenarioChanged)[1:]] == [("demo.wave",), ()]

    assert cancelled.is_set(), "stopping doesn't wait for it either"


async def test_answers_scenario_requests(tmp_path: Path):
    bus, recorder, supervisor = await start(tmp_path, LOBBY_AND_STAGE)
    await bus.publish(SceneChanged(scene="Stage"))

    await bus.publish(CurrentScenarioRequested())
    await supervisor.stop_all()

    assert [c.scenario for c in recorder.of(ScenarioChanged)] == [None, "stage", "stage"]


async def test_stopping_unsubscribes_everything(tmp_path: Path):
    bus, recorder, supervisor = await start(tmp_path, EVERYTHING)
    await supervisor.stop_all()

    await bus.publish(trigger("demo.wave"))

    assert recorder.of(PlayCue) == []
    assert not [m for m in recorder.messages if isinstance(m, Command)]


async def test_enabled_action_without_handler_fails_startup(tmp_path: Path):
    feature = make_feature(tmp_path, register=False)
    table = ScenarioTable(EVERYTHING, feature.enabled_actions)
    host = GameHost(InMemoryBus(), [feature], table, data_dir=tmp_path / "data")

    with pytest.raises(ConfigError, match=r"without a handler: demo\.dance, demo\.wave"):
        await host.run()


async def test_failing_setup_closes_every_feature_set_up_so_far(tmp_path: Path):
    storages: dict[str, FeatureStorage] = {}
    seen: list[str] = []

    def make(key: str, *, fails: bool) -> LoadedFeature[NoSettings]:
        def setup(ctx: FeatureContext[NoSettings]) -> None:
            async def on_scene(event: SceneChanged) -> None:
                seen.append(key)

            storages[key] = ctx.open_storage(["CREATE TABLE items (id TEXT)"])
            ctx.subscribe(SceneChanged, on_scene)
            if fails:
                raise RuntimeError("setup failed")

        root = tmp_path / key
        root.mkdir()
        (root / "defaults.toml").write_text("", encoding="utf-8")
        definition = FeatureDefinition(key=key, root=root, settings_model=NoSettings, setup=setup)
        return definition.load(ConfigStore(tmp_path / "config", environ={}))

    bus = InMemoryBus()
    features = [make("first", fails=False), make("second", fails=True)]
    host = GameHost(bus, features, ScenarioTable(EVERYTHING, {}), data_dir=tmp_path / "data")

    with pytest.raises(RuntimeError, match="setup failed"):
        await host.run()

    await bus.publish(SceneChanged(scene="Lobby"))
    assert seen == []
    assert storages.keys() == {"first", "second"}
    for storage in storages.values():
        with pytest.raises(RuntimeError, match="after shutdown"):
            await storage.run(lambda db: None)


async def test_host_gives_features_their_page_url(tmp_path: Path):
    from tg_game.web import PlayerWeb, TwitchApp, WebSettings

    seen: list[str | None] = []

    def setup(ctx: FeatureContext[NoSettings]) -> None:
        seen.append(ctx.page_url())

        async def wave(event: ActionTriggered) -> None:
            await ctx.play_cue("waved", viewer=event.viewer.display_name)

        async def sleep(event: ActionTriggered) -> None:
            raise AssertionError("disabled actions must not run")

        async def dance(event: ActionTriggered) -> None:
            return None

        ctx.action("wave", wave)
        ctx.action("sleep", sleep)
        ctx.action("dance", dance)

    (tmp_path / "defaults.toml").write_text(DEFAULTS, encoding="utf-8")
    definition = FeatureDefinition(
        key="demo", root=tmp_path, settings_model=NoSettings, setup=setup
    )
    feature = definition.load(ConfigStore(tmp_path / "config", environ={}))
    web = PlayerWeb(WebSettings(port=0), TwitchApp(None), data_dir=tmp_path)
    bus = InMemoryBus()
    host = GameHost(
        bus,
        [feature],
        ScenarioTable(EVERYTHING, feature.enabled_actions),
        data_dir=tmp_path / "data",
        web=web,
    )

    task = asyncio.create_task(host.run())
    try:
        for _ in range(200):
            if web.bound_port:
                break
            await asyncio.sleep(0.01)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    # Setup runs before serving, so the URL comes from the configured port (not the bound one).
    assert seen == [f"http://localhost:{web.settings.port}/f/demo/"]


async def test_features_prepare_before_anything_is_offered(tmp_path: Path):
    loaded = make_feature(tmp_path)

    def setup(ctx: FeatureContext[NoSettings]) -> None:
        loaded.definition.setup(ctx)
        ctx.switch_action("wave", on=False)

        async def prepare() -> None:
            await asyncio.sleep(0)
            ctx.switch_action("wave", on=True)

        ctx.on_start(prepare)

    feature = replace(loaded, definition=replace(loaded.definition, setup=setup))
    bus = InMemoryBus()
    recorder = Recorder(bus)
    host = GameHost(
        bus, [feature], ScenarioTable(EVERYTHING, feature.enabled_actions), data_dir=tmp_path
    )
    supervisor = Supervisor(bus)
    supervisor.add(host)
    await supervisor.start_all()
    try:
        await asyncio.wait_for(recorder.host_ready.wait(), timeout=30)
        assert "demo.wave" in recorder.of(ScenarioChanged)[0].actions
    finally:
        await supervisor.stop_all()


SHOWS = """
[actions.show]
[overlays.table]
script = "table.js"
"""


@asynccontextmanager
async def showing(tmp_path: Path) -> AsyncGenerator[tuple[InMemoryBus, Recorder]]:
    """A host whose only action shows something for a long time, or gives up if it can't."""
    (tmp_path / "defaults.toml").write_text(SHOWS, encoding="utf-8")

    def setup(ctx: FeatureContext[NoSettings]) -> None:
        async def show(event: ActionTriggered) -> None:
            async with ctx.stage("table", event.redemption_id or "", max_wait=0):
                await asyncio.sleep(60)

        ctx.action("show", show)

    feature = FeatureDefinition(
        key="demo", root=tmp_path, settings_model=NoSettings, setup=setup
    ).load(ConfigStore(tmp_path / "config", environ={}))
    bus = InMemoryBus()
    recorder = Recorder(bus)

    async def twitch(command: CompleteRedemption) -> None: ...

    bus.subscribe(CompleteRedemption, twitch)
    supervisor = Supervisor(bus)
    table = ScenarioTable(EVERYTHING, feature.enabled_actions)
    supervisor.add(GameHost(bus, [feature], table, data_dir=tmp_path / "data"))
    await supervisor.start_all()
    try:
        async with asyncio.timeout(20):
            await recorder.host_ready.wait()
            yield bus, recorder
    finally:
        await supervisor.stop_all()


async def test_a_show_that_is_refused_or_cancelled_refunds_the_redemption(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    async with showing(tmp_path) as (bus, recorder):
        [free] = recorder.of(StageChanged)
        assert (free.stage, free.running) == ("main", None), "announced at the start"
        first = asyncio.create_task(bus.publish(trigger("demo.show", "first")))
        await settle()
        await bus.publish(trigger("demo.show", "second"))
        assert [c.redemption_id for c in recorder.of(CompleteRedemption)] == ["second"]

        running = recorder.of(StageChanged)[-1].running
        assert running is not None
        assert (running.title, running.overlay) == ("first", "demo.table")
        await bus.publish(CancelShow(stage="main", show=running.show))
        await first
        refunds = recorder.of(CompleteRedemption)
        assert [(c.redemption_id, c.outcome) for c in refunds][1:] == [("first", "canceled")]
        await settle()
        assert recorder.of(StageChanged)[-1].running is None
    assert "Traceback" not in caplog.text


async def test_the_stages_are_reported_on_request_and_freed_at_the_end(tmp_path: Path):
    async with showing(tmp_path) as (bus, recorder):
        show = asyncio.create_task(bus.publish(trigger("demo.show", "first")))
        await settle()
        recorder.messages.clear()
        await bus.publish(OverlaysRequested())
        await settle()
        [now] = recorder.of(StageChanged)
        assert now.running is not None
    await asyncio.wait_for(show, 5)
    await settle()
    assert recorder.of(StageChanged)[-1].running is None
