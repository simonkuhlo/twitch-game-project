import asyncio
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from tg_contracts import (
    ChannelPointTrigger,
    ChatCommandTrigger,
    FeatureSettingsReported,
    FeatureSettingsRequested,
    FeatureSettingsSaved,
    PlayCue,
    SaveFeatureSettings,
    SaveFeatureTriggers,
)
from tg_runtime import (
    ConfigError,
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    LoadedFeature,
    NoReplyError,
    load_features,
)


class DemoSettings(BaseModel):
    greeting: str = "hi"


def setup(ctx: FeatureContext[DemoSettings]) -> None:
    async def wave(event: object) -> None: ...

    ctx.action("wave", wave)


def make_feature(root: Path) -> FeatureDefinition[DemoSettings]:
    (root / "defaults.toml").write_text(
        """
[settings]
greeting = "hello"

[actions.wave]
triggers = [{ kind = "channel_points", title = "Wave", cost = 10 }]

[cues.waved]
template = "cues/waved.html"
""",
        encoding="utf-8",
    )
    return FeatureDefinition(key="demo", root=root, settings_model=DemoSettings, setup=setup)


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    path = tmp_path / "config"
    (path / "features").mkdir(parents=True)
    return path


def test_defaults_are_loaded_and_validated(tmp_path: Path, config_dir: Path):
    loaded = make_feature(tmp_path).load(ConfigStore(config_dir, environ={}))

    assert loaded.settings == DemoSettings(greeting="hello")
    assert loaded.config.actions["wave"].triggers == (ChannelPointTrigger(title="Wave", cost=10),)
    assert loaded.config.cues["waved"].duration_ms == 4000


def test_config_model_types_the_settings(tmp_path: Path):
    model = make_feature(tmp_path).config_model()
    schema = model.model_json_schema()

    assert set(schema["properties"]) == {"settings", "actions", "cues", "live_cues", "overlays"}
    assert schema["$defs"]["DemoSettings"]["properties"]["greeting"]["default"] == "hi"
    with pytest.raises(ValidationError):
        model.model_validate({"settings": {"greeting": 5}})


def test_config_file_overrides_defaults(tmp_path: Path, config_dir: Path):
    (config_dir / "features" / "demo.toml").write_text(
        '[settings]\ngreeting = "moin"\n\n[cues.waved]\ntemplate = "x.html"\nduration_ms = 1\n',
        encoding="utf-8",
    )

    loaded = make_feature(tmp_path).load(ConfigStore(config_dir, environ={}))

    assert loaded.settings.greeting == "moin"
    assert loaded.config.cues["waved"].template == "x.html"


def test_invalid_settings_are_reported(tmp_path: Path, config_dir: Path):
    (config_dir / "features" / "demo.toml").write_text(
        "[settings]\ngreeting = 5\nunknown_key = 1\n", encoding="utf-8"
    )

    with pytest.raises(ConfigError, match=r"\[settings\] of .*demo\.toml"):
        make_feature(tmp_path).load(ConfigStore(config_dir, environ={}))


def test_unknown_trigger_kind_is_rejected(tmp_path: Path, config_dir: Path):
    (config_dir / "features" / "demo.toml").write_text(
        '[actions.wave]\ntriggers = [{ kind = "telepathy" }]\n', encoding="utf-8"
    )

    with pytest.raises(ConfigError, match=r"actions\.wave\.triggers"):
        make_feature(tmp_path).load(ConfigStore(config_dir, environ={}))


def test_an_action_the_feature_does_not_have_is_rejected(tmp_path: Path, config_dir: Path):
    (config_dir / "features" / "demo.toml").write_text(
        "[actions.wav]\nenabled = true\n", encoding="utf-8"
    )

    with pytest.raises(ConfigError, match=r"no action actions\.wav$"):
        make_feature(tmp_path).load(ConfigStore(config_dir, environ={}))


def test_a_feature_can_validate_its_loaded_config(tmp_path: Path, config_dir: Path):
    def check(feature: LoadedFeature[DemoSettings]) -> None:
        for number, trigger in enumerate(feature.triggers("wave")):
            if "size" not in trigger.args:
                raise ConfigError(f"actions.wave.triggers.{number}.args.size is missing")

    definition = replace(make_feature(tmp_path), validate=check)
    with pytest.raises(ConfigError, match=r"triggers\.0\.args\.size"):
        load_features(ConfigStore(config_dir, environ={}), ["demo"], {"demo": definition})

    (config_dir / "features" / "demo.toml").write_text(
        '[actions.wave]\ntriggers = [{ kind = "chat_command", command = "w", '
        'args = { size = "big" } }]\n',
        encoding="utf-8",
    )
    loaded = definition.load(ConfigStore(config_dir, environ={}))
    assert loaded.triggers("wave")[0].args == {"size": "big"}


def test_a_features_own_files_live_below_the_data_folder(tmp_path: Path, config_dir: Path):
    definition = replace(make_feature(tmp_path), served_folders=("pictures",))
    store = ConfigStore(config_dir, environ={})

    loaded = definition.load(store, data_dir=tmp_path / "data")
    assert loaded.files_dir == tmp_path / "data" / "demo"
    assert loaded.served_folders == {"pictures": tmp_path / "data" / "demo" / "pictures"}
    assert not (tmp_path / "data").exists(), "loading creates nothing"
    assert definition.load(store).served_folders == {}


def test_enabling_an_unknown_feature_lists_installed_ones(tmp_path: Path, config_dir: Path):
    available = {"demo": make_feature(tmp_path)}

    with pytest.raises(ConfigError, match="Installed features: demo"):
        load_features(ConfigStore(config_dir, environ={}), ["nope"], available)


async def test_context_registers_qualified_actions_and_plays_cues(tmp_path: Path, config_dir: Path):
    bus = InMemoryBus()
    cues: list[PlayCue] = []

    async def record(command: PlayCue) -> None:
        cues.append(command)

    bus.subscribe(PlayCue, record)
    loaded = make_feature(tmp_path).load(ConfigStore(config_dir, environ={}))
    ctx = FeatureContext(loaded, bus)

    loaded.definition.setup(ctx)
    await ctx.play_cue("waved", viewer="alice")

    assert list(ctx.handlers) == ["demo.wave"]
    assert cues[0].cue == "demo.waved"
    assert cues[0].data == {"viewer": "alice"}


async def test_unconfigured_action_or_cue_is_an_error(tmp_path: Path, config_dir: Path):
    loaded = make_feature(tmp_path).load(ConfigStore(config_dir, environ={}))
    ctx = FeatureContext(loaded, InMemoryBus())

    async def handler(event: object) -> None: ...

    with pytest.raises(ConfigError, match=r"\[actions.typo\]"):
        ctx.action("typo", handler)
    with pytest.raises(ConfigError, match="no cue"):
        await ctx.play_cue("typo")


def test_switching_actions_reports_only_changes(tmp_path: Path, config_dir: Path):
    loaded = make_feature(tmp_path).load(ConfigStore(config_dir, environ={}))
    switches: list[set[str]] = []
    ctx = FeatureContext(
        loaded, InMemoryBus(), on_switched=lambda: switches.append(set(ctx.switched_off))
    )

    ctx.switch_action("wave", on=True)  # on from the start
    ctx.switch_action("wave", on=False)
    ctx.switch_action("wave", on=False)
    ctx.switch_action("wave", on=True)

    assert switches == [{"demo.wave"}, set()]
    with pytest.raises(ConfigError, match="no action 'typo'"):
        ctx.switch_action("typo", on=False)


async def test_spawned_tasks_run_and_are_cancelled_on_close(
    tmp_path: Path, config_dir: Path, caplog: pytest.LogCaptureFixture
):
    loaded = make_feature(tmp_path).load(ConfigStore(config_dir, environ={}))
    ctx = FeatureContext(loaded, InMemoryBus())
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def worker() -> None:
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    async def broken() -> None:
        raise RuntimeError("boom")

    task = ctx.spawn(worker(), name="worker")
    failing = ctx.spawn(broken(), name="broken")
    await started.wait()
    await asyncio.gather(failing, return_exceptions=True)
    await asyncio.sleep(0)  # let the done callback run

    assert task.get_name() == "demo.worker"
    assert "Background task demo.broken failed" in caplog.text
    await ctx.close()
    assert cancelled.is_set()
    assert task.cancelled()


async def test_context_reads_and_saves_settings_through_the_bus(tmp_path: Path, config_dir: Path):
    loaded = make_feature(tmp_path).load(ConfigStore(config_dir, environ={}))
    bus = InMemoryBus()
    saved: list[SaveFeatureSettings] = []

    async def report(event: FeatureSettingsRequested) -> None:  # stands in for the manager
        await bus.publish(
            FeatureSettingsReported(
                request_id=event.message_id,
                feature=event.feature,
                settings={"greeting": "hello"},
                version="v1",
            )
        )

    async def save(command: SaveFeatureSettings) -> None:
        saved.append(command)
        await bus.publish(
            FeatureSettingsSaved(
                request_id=command.message_id, feature=command.feature, outcome="saved"
            )
        )

    ctx = FeatureContext(loaded, bus)
    with pytest.raises(NoReplyError):
        await ctx.read_settings()

    bus.subscribe(FeatureSettingsRequested, report)
    bus.subscribe(SaveFeatureSettings, save)
    reported = await ctx.read_settings()
    assert (reported.feature, reported.settings, reported.version) == (
        "demo",
        {"greeting": "hello"},
        "v1",
    )
    result = await ctx.save_settings({"greeting": "hey"}, version="v1")
    assert result.outcome == "saved"
    assert saved[0].settings == {"greeting": "hey"}
    assert saved[0].feature == "demo"


async def test_context_saves_triggers_through_the_bus(tmp_path: Path, config_dir: Path):
    loaded = make_feature(tmp_path).load(ConfigStore(config_dir, environ={}))
    bus = InMemoryBus()
    saved: list[SaveFeatureTriggers] = []

    async def save(command: SaveFeatureTriggers) -> None:  # stands in for the manager
        saved.append(command)
        await bus.publish(
            FeatureSettingsSaved(
                request_id=command.message_id, feature=command.feature, outcome="saved"
            )
        )

    bus.subscribe(SaveFeatureTriggers, save)
    trigger = ChatCommandTrigger(command="hi")
    result = await FeatureContext(loaded, bus).save_triggers("greet", [trigger], version="v1")
    assert result.outcome == "saved"
    assert (saved[0].feature, saved[0].action) == ("demo", "greet")
    assert (saved[0].triggers, saved[0].version) == ((trigger,), "v1")


async def test_context_page_url(tmp_path: Path, config_dir: Path):
    loaded = make_feature(tmp_path).load(ConfigStore(config_dir, environ={}))
    ctx = FeatureContext(loaded, InMemoryBus())
    assert ctx.page_url() is None

    with_url = FeatureContext(
        loaded, InMemoryBus(), page_url=lambda: "http://localhost:9999/f/demo/"
    )
    assert with_url.page_url() == "http://localhost:9999/f/demo/"


async def test_a_feature_prepares_before_the_game_starts(tmp_path: Path, config_dir: Path):
    ctx = FeatureContext(
        make_feature(tmp_path).load(ConfigStore(config_dir, environ={})), InMemoryBus()
    )
    done: list[str] = []

    async def prepare() -> None:
        done.append("prepared")

    ctx.on_start(prepare)
    assert done == []
    await ctx.start()
    assert done == ["prepared"]
