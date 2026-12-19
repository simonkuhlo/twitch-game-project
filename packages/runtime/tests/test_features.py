import asyncio
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from tg_contracts import ChannelPointTrigger, PlayCue
from tg_runtime import (
    ConfigError,
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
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

    assert set(schema["properties"]) == {"settings", "actions", "cues"}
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
