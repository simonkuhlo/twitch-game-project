import asyncio
import shutil
from pathlib import Path

import pytest

from tg_contracts import ActionTriggered, Command, PlayCue, Viewer
from tg_manager import build_system
from tg_runtime import ConfigError, discover_features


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
    system = build_system(write_config(tmp_path / "config", '"cards"'), environ={})

    assert [f.key for f in system.features] == ["cards"]
    assert system.actions == [
        "cards.open_pack",
        "cards.show_inventory",
        "cards.show_loadout",
        "cards.duel",
        "cards.accept_duel",
        "cards.decline_duel",
        "cards.duel_stats",
        "cards.duel_leaderboard",
        "cards.open_boss_fight",
        "cards.join_boss_fight",
    ]
    assert system.supervisor.names == ["game", "overlay"]
    assert system.scenarios.names == ["all"]


def test_obs_gateway_is_added_when_enabled(tmp_path: Path):
    config = write_config(tmp_path / "config", '"cards"')
    (config / "obs.toml").write_text("enabled = true\n", encoding="utf-8")

    assert build_system(config, environ={}).supervisor.names == ["game", "overlay", "obs"]


def test_twitch_gateway_is_added_when_enabled(tmp_path: Path):
    config = write_config(tmp_path / "config", '"cards"')
    (config / "twitch.local.toml").write_text('enabled = true\nclient_id = "abc"\n', "utf-8")

    assert build_system(config, environ={}).supervisor.names == ["game", "overlay", "twitch"]


def test_enabled_twitch_without_client_id_is_a_config_error(tmp_path: Path):
    config = write_config(tmp_path / "config", '"cards"')
    (config / "twitch.toml").write_text("enabled = true\n", "utf-8")

    with pytest.raises(ConfigError, match="client_id is required"):
        build_system(config, environ={})


def test_shipped_config_is_valid():
    repo_config = Path(__file__).resolve().parents[3] / "config"

    assert build_system(repo_config, environ={}).actions == [
        "cards.open_pack",
        "cards.show_inventory",
        "cards.show_loadout",
        "cards.duel",
        "cards.accept_duel",
        "cards.decline_duel",
        "cards.duel_stats",
        "cards.duel_leaderboard",
        "cards.open_boss_fight",
        "cards.join_boss_fight",
    ]


def test_unknown_feature_is_a_config_error(tmp_path: Path):
    with pytest.raises(ConfigError, match="'nope' is enabled but not installed"):
        build_system(write_config(tmp_path / "config", '"nope"'), environ={})


def test_a_trigger_the_game_could_not_start_with_is_a_config_error(tmp_path: Path):
    """What ``tgame check`` runs: a feature's own ``validate`` is part of it."""
    config = write_config(tmp_path / "config", '"cards"')
    (config / "features").mkdir()
    (config / "features" / "cards.toml").write_text(
        '[actions.open_pack]\ntriggers = [{ kind = "chat_command", command = "open", '
        'args = { pack = "nope" } }]\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match=r"triggers\.0\.args\.pack"):
        build_system(config, environ={})


async def test_whole_system_runs_an_action_end_to_end(tmp_path: Path):
    config = write_config(tmp_path / "config", '"cards"')
    # The cards feature ships no cards; play with the collection of its demo.
    demo = discover_features()["cards"].demo
    assert demo is not None
    assert demo.files is not None
    shutil.copytree(demo.files, tmp_path / "data" / "cards")
    environ = {
        "TGAME_APP__STORAGE__DATA_DIR": (tmp_path / "data").as_posix(),
        "TGAME_FEATURES__CARDS__SETTINGS__COLLECTIONS": '["demo"]',
    }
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
                action="cards.open_pack",
                viewer=Viewer(id="1", login="alice", display_name="Alice"),
                source="dev",
                args={"pack": "demo/starter"},
            )
        )
    finally:
        await system.supervisor.stop_all()

    assert [c.cue for c in cues] == ["cards.pack_opened"]
