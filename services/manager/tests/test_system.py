import asyncio
from pathlib import Path

import pytest

from tg_contracts import ActionTriggered, Command, PlayCue, Viewer
from tg_manager import build_system
from tg_runtime import ConfigError


def write_config(path: Path, enabled: str) -> Path:
    path.mkdir()
    (path / "app.toml").write_text(f"[features]\nenabled = [{enabled}]\n", encoding="utf-8")
    (path / "overlay.toml").write_text("port = 0\n", encoding="utf-8")  # any free port
    return path


def test_builds_from_config_with_discovered_features(tmp_path: Path):
    system = build_system(write_config(tmp_path / "config", '"looter"'), environ={})

    assert [f.key for f in system.features] == ["looter"]
    assert system.actions == ["looter.open_chest"]
    assert system.supervisor.names == ["game", "overlay"]


def test_unknown_feature_is_a_config_error(tmp_path: Path):
    with pytest.raises(ConfigError, match="'nope' is enabled but not installed"):
        build_system(write_config(tmp_path / "config", '"nope"'), environ={})


async def test_whole_system_runs_an_action_end_to_end(tmp_path: Path):
    system = build_system(write_config(tmp_path / "config", '"looter"'), environ={})
    cues: list[PlayCue] = []

    async def record(command: Command) -> None:
        if isinstance(command, PlayCue):
            cues.append(command)

    # PlayCue itself is handled by the overlay; commands allow only one handler.
    # Subscribing to the base type observes it without competing.
    system.bus.subscribe(Command, record)
    await system.supervisor.start_all()
    await asyncio.sleep(0.1)  # let services subscribe and the overlay bind
    try:
        assert system.supervisor.state("overlay") == "running"
        await system.bus.publish(
            ActionTriggered(
                action="looter.open_chest",
                viewer=Viewer(id="1", login="alice", display_name="Alice"),
                source="dev",
            )
        )
    finally:
        await system.supervisor.stop_all()

    assert [c.cue for c in cues] == ["looter.item_found"]
