"""The guided setup's API, with a fake OBS and a fake Twitch."""

import asyncio
import json
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any

import httpx2
import pytest

from tg_contracts import BroadcasterIdentified, Message, OverlayPagesChanged, PlayCue, Viewer
from tg_manager.api import AccountInfo
from tg_manager.cli import wants_browser
from tg_manager.manager import Manager, ManagerSettings
from tg_manager.web import WebServer

TIMEOUT_S = 20


@pytest.fixture
def config(tmp_path: Path) -> Path:
    config = tmp_path / "config"
    config.mkdir()
    data = (tmp_path / "data").as_posix()
    (config / "app.toml").write_text(f'[storage]\ndata_dir = "{data}"\n', encoding="utf-8")
    (config / "overlay.toml").write_text("port = 0\n", encoding="utf-8")
    (config / "web.toml").write_text(
        'enabled = false\npublic_url = "https://game.example.com"\n', encoding="utf-8"
    )
    (config / "obs.toml").write_text("# mine\nenabled = false\n", encoding="utf-8")
    (config / "scenarios.toml").write_text(
        '# scenes\n[scenarios.lobby]\nscenes = ["Old"]\n[scenarios.other]\nscenes = ["Else"]\n',
        encoding="utf-8",
    )
    (config / "twitch.toml").write_text(
        f'token_file = "{data}/token.json"\nstate_file = "{data}/twitch.sqlite3"\n',
        encoding="utf-8",
    )
    return config


@pytest.fixture
async def manager(config: Path) -> AsyncGenerator[Manager]:
    manager = Manager(config, ManagerSettings(port=0), environ={})
    yield manager
    await manager.stop_system()


@pytest.fixture
async def client(manager: Manager) -> AsyncGenerator[httpx2.AsyncClient]:
    web = WebServer(manager)
    async with web.running():
        await manager.start_system()
        base = f"http://127.0.0.1:{web.bound_port}"
        headers = {"X-Tgame": "1"}
        async with httpx2.AsyncClient(base_url=base, headers=headers, timeout=TIMEOUT_S) as client:
            yield client


async def until(condition: Callable[[], object]) -> None:
    async with asyncio.timeout(TIMEOUT_S):
        while not condition():  # noqa: ASYNC110 - polling is simplest in tests
            await asyncio.sleep(0.02)


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


async def test_the_setup_is_open_until_it_is_finished(
    client: httpx2.AsyncClient, manager: Manager, config: Path
):
    assert (await client.get("/api/state")).json()["setup_finished"] is False
    assert wants_browser(manager)

    answer = await client.post("/api/setup/finish")

    assert answer.json()["setup_finished"] is True
    assert not wants_browser(manager)
    again = Manager(config, ManagerSettings(port=0, open_browser="always"), environ={})
    assert again.setup_finished, "remembered in the data folder"
    assert wants_browser(again)
    assert not wants_browser(Manager(config, ManagerSettings(open_browser="never"), environ={}))


async def test_details_show_the_settings_without_the_password(
    client: httpx2.AsyncClient, config: Path
):
    (config / "obs.local.toml").write_text('password = "hunter2"\n', encoding="utf-8")
    answer = await client.get("/api/setup")
    details = answer.json()
    assert "hunter2" not in answer.text
    assert details["obs"]["has_password"] is True
    assert details["scenarios"] == {"lobby": ["Old"], "other": ["Else"]}
    assert details["twitch"]["redirect_urls"] == [
        "http://localhost:8092/login/callback",
        "https://game.example.com/login/callback",
    ]


async def test_obs_is_saved_only_when_it_works(
    client: httpx2.AsyncClient, manager: Manager, config: Path, fake_obs: Any
):
    body = {"host": "127.0.0.1", "port": fake_obs.port, "password": "wrong"}
    refused = await client.put("/api/setup/obs", json=body)
    assert refused.status_code == 422
    assert "rejected the password" in refused.json()["detail"]
    missing = await client.put("/api/setup/obs", json={**body, "password": None})
    assert "asks for a password" in missing.json()["detail"]
    assert text(config / "obs.toml") == "# mine\nenabled = false\n"
    assert not (config / "obs.local.toml").exists()

    answer = await client.put("/api/setup/obs", json={**body, "password": "hunter2"})

    assert answer.json() == {"scenes": ["Lobby", "Game"], "current": "Lobby"}
    assert text(config / "obs.local.toml") == 'password = "hunter2"\n'
    saved = text(config / "obs.toml")
    assert saved.startswith("# mine\nenabled = true\n")
    assert "hunter2" not in saved
    assert f"port = {fake_obs.port}" in saved
    await until(lambda: any(s.name == "obs" and s.connections for s in manager.snapshot().services))
    history = json.dumps([entry.model_dump(mode="json") for entry in manager.history])
    assert "hunter2" not in history, "never in the log"

    assert (await client.get("/api/setup/obs/scenes")).json()["current"] == "Lobby"


async def test_an_unreachable_obs_is_explained(client: httpx2.AsyncClient):
    body = {"host": "127.0.0.1", "port": 9}
    answer = await client.put("/api/setup/obs", json=body)
    assert answer.status_code == 502
    assert "Is OBS open" in answer.json()["detail"]


async def test_scenes_and_the_fallback(client: httpx2.AsyncClient, manager: Manager, config: Path):
    body = {"scenario": "lobby", "scenes": ["Lobby", "Game"]}
    details = (await client.put("/api/setup/scenes", json=body)).json()
    assert details["scenarios"]["lobby"] == ["Lobby", "Game"]
    assert text(config / "scenarios.toml").startswith("# scenes\n")
    assert manager.snapshot().system.config_changed is False, "applied by a restart"

    twice = await client.put("/api/setup/scenes", json={"scenario": "lobby", "scenes": ["Else"]})
    assert twice.status_code == 422
    assert "belongs to two scenarios" in twice.json()["detail"]
    unknown = await client.put("/api/setup/scenes", json={"scenario": "x", "scenes": []})
    assert unknown.status_code == 409

    details = (await client.put("/api/setup/fallback", json={"scenario": "lobby"})).json()
    assert details["fallback"] == "lobby"
    await until(lambda: (s := manager.snapshot().scenario) is not None and s.name == "lobby")
    details = (await client.put("/api/setup/fallback", json={"scenario": None})).json()
    assert details["fallback"] is None


async def test_the_overlay_is_added_to_obs(
    client: httpx2.AsyncClient, manager: Manager, config: Path, fake_obs: Any
):
    (config / "obs.local.toml").write_text(
        f'password = "x"\nport = {fake_obs.port}\n', encoding="utf-8"
    )
    assert manager.system is not None
    overlay = manager.system.overlay
    await until(lambda: overlay.bound_port)
    for outcome in ("added", "exists"):
        answer = await client.post("/api/setup/obs/overlay", json={"scene": "Lobby"})
        assert answer.json() == {"outcome": outcome}
    [created] = fake_obs.created
    assert created["inputSettings"]["url"] == f"http://127.0.0.1:{overlay.bound_port}/"

    (config / "obs.local.toml").write_text('host = "192.168.1.5"\n', encoding="utf-8")
    remote = await client.post("/api/setup/obs/overlay", json={"scene": "Lobby"})
    assert "another computer" in remote.json()["detail"]


async def test_the_test_cue(client: httpx2.AsyncClient, manager: Manager):
    assert manager.system is not None
    played: list[str] = []

    async def record(message: Message) -> None:
        if isinstance(message, PlayCue):
            played.append(message.cue)

    manager.system.bus.subscribe(Message, record)
    assert (await client.post("/api/setup/test-cue")).status_code == 200
    assert played == ["overlay.test"]

    await manager.stop_service("overlay")
    assert (await client.post("/api/setup/test-cue")).status_code == 409


async def test_twitch_login_from_start_to_finish(
    client: httpx2.AsyncClient, manager: Manager, config: Path, fake_twitch: Any
):
    with (config / "twitch.toml").open("a", encoding="utf-8") as file:
        file.write(fake_twitch.config())
    if manager.store.raw("twitch").get("client_id") is None:
        missing = await client.put("/api/setup/twitch", json={})
        assert missing.status_code in (200, 409)  # 200 once a shared client ID ships
    assert (await client.put("/api/setup/twitch", json={"client_id": "a b"})).status_code == 422

    answer = await client.put("/api/setup/twitch", json={"client_id": "myapp"})
    assert answer.json()["twitch"]["client_id"] == "myapp"
    await until(lambda: manager.snapshot().prompts)
    assert "ABCD1234" in manager.snapshot().prompts[0].text
    assert manager.snapshot().account is None

    fake_twitch.confirmed = True
    await until(lambda: manager.snapshot().account)
    assert manager.snapshot().account == AccountInfo(name="Streamer", channel_points=True)
    assert fake_twitch.client_id == "myapp"
    assert manager.snapshot().prompts == []

    fake_twitch.confirmed = False
    changed = await client.post("/api/setup/twitch/change-account")
    assert changed.json()["account"] is None
    await until(lambda: manager.snapshot().prompts)


async def test_changing_the_account_without_twitch(client: httpx2.AsyncClient):
    answer = await client.post("/api/setup/twitch/change-account")
    assert answer.status_code == 409


async def test_the_snapshot_forgets_what_a_stopped_service_reported(
    client: httpx2.AsyncClient, manager: Manager
):
    assert manager.system is not None
    bus = manager.system.bus
    viewer = Viewer(id="1", login="ann", display_name="Ann")
    await bus.publish(BroadcasterIdentified(broadcaster=viewer))
    await bus.publish(OverlayPagesChanged(count=2))
    assert manager.snapshot().account == AccountInfo(name="Ann", channel_points=None)
    assert manager.snapshot().overlay_pages == 2

    await manager.stop_service("overlay")
    assert manager.snapshot().overlay_pages == 0
    await manager.restart_system()
    assert manager.snapshot().account is None
