import asyncio
from pathlib import Path

import pytest

from tg_contracts import ActionTriggered, Command, PlayCue, Viewer
from tg_manager import build_system
from tg_manager.system import AppSettings
from tg_runtime import ConfigError, ConfigStore

REPO = Path(__file__).resolve().parents[3]


def write_config(path: Path, enabled: str) -> Path:
    path.mkdir()
    (path / "app.toml").write_text(f"[features]\nenabled = [{enabled}]\n", encoding="utf-8")
    (path / "overlay.toml").write_text("port = 0\n", encoding="utf-8")  # any free port
    (path / "web.toml").write_text("port = 0\n", encoding="utf-8")
    (path / "obs.toml").write_text("enabled = false\n", encoding="utf-8")
    (path / "scenarios.toml").write_text(
        'fallback = "all"\n[scenarios.all]\nactions = ["*"]\n', encoding="utf-8"
    )
    return path


def test_builds_from_config_with_discovered_features(tmp_path: Path):
    system = build_system(write_config(tmp_path / "config", '"toys"'), environ={})

    assert [f.key for f in system.features] == ["toys"]
    assert system.actions == ["toys.open_box", "toys.wave"]
    assert system.supervisor.names == ["game", "overlay"]
    assert system.scenarios.names == ["all"]


def test_obs_gateway_is_added_when_enabled(tmp_path: Path):
    config = write_config(tmp_path / "config", '"toys"')
    (config / "obs.toml").write_text("enabled = true\n", encoding="utf-8")

    assert build_system(config, environ={}).supervisor.names == ["game", "overlay", "obs"]


def test_twitch_gateway_is_added_when_enabled(tmp_path: Path):
    config = write_config(tmp_path / "config", '"toys"')
    (config / "twitch.local.toml").write_text('enabled = true\nclient_id = "abc"\n', "utf-8")

    assert build_system(config, environ={}).supervisor.names == ["game", "overlay", "twitch"]


def test_enabled_twitch_without_client_id_is_a_config_error(tmp_path: Path):
    config = write_config(tmp_path / "config", '"toys"')
    (config / "twitch.toml").write_text("enabled = true\n", "utf-8")

    with pytest.raises(ConfigError, match="client_id is required"):
        build_system(config, environ={})


@pytest.mark.installed_features
def test_shipped_config_is_valid():
    config = REPO / "config"
    enabled = ConfigStore(config, environ={}).load("app", AppSettings).features.enabled

    system = build_system(config, environ={})

    assert [feature.key for feature in system.features] == list(enabled)


def test_unknown_feature_is_a_config_error(tmp_path: Path):
    with pytest.raises(ConfigError, match="'nope' is enabled but not installed"):
        build_system(write_config(tmp_path / "config", '"nope"'), environ={})


def test_a_trigger_the_game_could_not_start_with_is_a_config_error(tmp_path: Path):
    """What ``tgame check`` runs: a feature's own ``validate`` is part of it."""
    config = write_config(tmp_path / "config", '"toys"')
    (config / "features").mkdir()
    (config / "features" / "toys.toml").write_text(
        '[actions.open_box]\ntriggers = [{ kind = "chat_command", command = "open", '
        'args = { box = "nope" } }]\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match=r"triggers\.0\.args\.box"):
        build_system(config, environ={})


async def test_whole_system_runs_an_action_end_to_end(tmp_path: Path):
    config = write_config(tmp_path / "config", '"toys"')
    environ = {"TGAME_APP__STORAGE__DATA_DIR": (tmp_path / "data").as_posix()}
    system = build_system(config, environ=environ)
    cues: list[PlayCue] = []

    async def record(command: Command) -> None:
        if isinstance(command, PlayCue):
            cues.append(command)

    # PlayCue itself is handled by the overlay; commands allow only one handler.
    # Subscribing to the base type observes it without competing.
    system.bus.subscribe(Command, record)
    await system.supervisor.start_all()
    try:
        # Until the game has a scenario it ignores actions. It gets one last while starting, after
        # opening its database and the player page, which can take long on a CI runner. The
        # timeout only guards against a hang.
        async with asyncio.timeout(30):
            await system.overlay.listening.wait()
            while system.game.scenario is None:  # noqa: ASYNC110
                await asyncio.sleep(0.01)
        assert system.supervisor.state("overlay") == "running"
        await system.bus.publish(
            ActionTriggered(
                action="toys.open_box",
                viewer=Viewer(id="1", login="alice", display_name="Alice"),
                source="dev",
                args={"box": "top/wooden"},
            )
        )
    finally:
        await system.supervisor.stop_all()

    assert [c.cue for c in cues] == ["toys.box_opened"]
