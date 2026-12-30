"""The guided setup's API, with a fake OBS and a fake Twitch."""

import asyncio
import json
import logging
import socket
import ssl
import tomllib
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any

import httpx2
import pytest

from tg_contracts import (
    BroadcasterIdentified,
    Message,
    OverlayPagesChanged,
    PlayCue,
    PlayerLoggedIn,
    Viewer,
)
from tg_manager import internet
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
    await manager.stop_system("test")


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
    with (config / "app.toml").open("a", encoding="utf-8") as file:
        file.write('[features]\nenabled = ["toys"]\n')
    await manager.restart_system("the toys")
    assert manager.system is not None
    overlay = manager.system.overlay
    await until(lambda: overlay.bound_port)
    for outcome in ("added", "exists"):
        answer = await client.post("/api/setup/obs/overlay", json={"scene": "Lobby"})
        assert answer.json() == {"outcome": outcome}
    [created] = fake_obs.created
    assert created["inputSettings"]["url"] == f"http://127.0.0.1:{overlay.bound_port}/"

    body = {"scene": "Lobby", "overlay": "toys.shelf"}
    answer = await client.post("/api/setup/obs/overlay", json=body)
    assert answer.json() == {"outcome": "added"}
    shelf = fake_obs.created[1]
    assert shelf["inputName"] == "Game overlay - Toy shelf"
    assert shelf["inputSettings"]["url"].endswith("/o/toys/shelf")
    unknown = await client.post("/api/setup/obs/overlay", json={**body, "overlay": "toys.nope"})
    assert unknown.status_code == 409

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
    missing = await client.put("/api/setup/twitch", json={})
    assert missing.status_code == 409
    assert "Enter the client ID" in missing.json()["detail"]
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


async def test_the_setup_logs_why_it_restarts(
    client: httpx2.AsyncClient, manager: Manager, caplog: pytest.LogCaptureFixture, fake_obs: Any
):
    def restarts() -> list[str]:
        found = [m for m in caplog.messages if m.startswith("Restarting the system: ")]
        caplog.clear()
        return found

    caplog.set_level(logging.INFO)
    body = {"host": "127.0.0.1", "port": fake_obs.port, "password": "hunter2"}
    assert (await client.put("/api/setup/obs", json=body)).status_code == 200
    assert restarts() == ["Restarting the system: the setup saved obs"]
    assert (await client.put("/api/setup/obs", json=body)).status_code == 200
    assert restarts() == [], "nothing changed and it runs"
    await manager.stop_service("obs")
    assert (await client.put("/api/setup/obs", json=body)).status_code == 200
    assert restarts() == ["Restarting the system: the setup needs the obs service"]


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
    assert manager.snapshot().overlays[0].pages == 2

    await manager.stop_service("overlay")
    assert manager.snapshot().overlays[0].pages == 0
    await manager.restart_system("test")
    assert manager.snapshot().account is None


# --- the player page on the internet --------------------------------------------------------


@pytest.fixture
def web_on(config: Path) -> None:
    """The player page runs on a free port, not on the internet yet."""
    (config / "web.toml").write_text("# page\nport = 0\n", encoding="utf-8")


type Answer = Callable[[httpx2.Request], httpx2.Response]


@pytest.fixture
def outside(monkeypatch: pytest.MonkeyPatch) -> Callable[[Answer], None]:
    """What the manager finds when it opens the public address."""

    def answer_with(answer: Answer) -> None:
        def client() -> httpx2.AsyncClient:
            return httpx2.AsyncClient(transport=httpx2.MockTransport(answer))

        monkeypatch.setattr(internet, "new_client", client)

    return answer_with


@pytest.mark.usefixtures("web_on")
async def test_going_online_and_offline(client: httpx2.AsyncClient, manager: Manager, config: Path):
    details = (await client.get("/api/setup")).json()
    assert details["internet"]["address"] is None
    early = await client.post("/api/setup/internet/check")
    assert (early.status_code, early.json()["detail"]) == (
        409,
        "Enter the address of the player page first",
    )

    answer = await client.put("/api/setup/internet", json={"address": " game.example.com/ "})

    details = answer.json()
    assert details["internet"]["address"] == "https://game.example.com"
    assert "https://game.example.com/login/callback" in details["twitch"]["redirect_urls"]
    saved = tomllib.loads(text(config / "web.toml"))
    assert saved["login"] == "redirect"
    assert text(config / "web.toml").startswith("# page\n")
    assert manager.system is not None
    assert manager.system.game.web is not None
    assert manager.system.game.web.settings.internet_host == "game.example.com", "applied"

    details = (await client.delete("/api/setup/internet")).json()
    assert details["internet"]["address"] is None
    saved = tomllib.loads(text(config / "web.toml"))
    assert "public_url" not in saved
    assert saved["login"] == "device_code"


@pytest.mark.usefixtures("web_on")
async def test_going_offline_finds_the_address_in_both_files(
    client: httpx2.AsyncClient, config: Path
):
    for name in ("web.toml", "web.local.toml"):
        (config / name).write_text(
            f'port = 0\npublic_url = "https://{name[:-5]}.example"\n', encoding="utf-8"
        )
    details = (await client.delete("/api/setup/internet")).json()
    assert details["internet"]["address"] is None


@pytest.mark.usefixtures("web_on")
@pytest.mark.parametrize(
    ("address", "status", "reason"),
    [
        ("http://game.example.com", 409, "must start with https://"),
        ("localhost:8092", 409, "whole address"),
        ("192.168.1.5", 409, "whole address"),
        ("https://[broken", 409, "must start with https://"),
        ("my game.example.com", 409, "whole address"),
        ("game.example.com/cards", 422, "without a path"),
    ],
)
async def test_an_address_that_cannot_work_is_refused(
    client: httpx2.AsyncClient, config: Path, address: str, status: int, reason: str
):
    answer = await client.put("/api/setup/internet", json={"address": address})
    assert answer.status_code == status
    assert reason in json.dumps(answer.json())
    assert text(config / "web.toml") == "# page\nport = 0\n"


async def test_dev_login_keeps_the_page_off_the_internet(client: httpx2.AsyncClient, config: Path):
    (config / "web.toml").write_text("port = 0\ndev_login = true\n", encoding="utf-8")
    assert (await client.get("/api/setup")).json()["internet"]["dev_login"] is True
    answer = await client.put("/api/setup/internet", json={"address": "game.example.com"})
    assert answer.status_code == 422
    assert "dev_login" in answer.text


@pytest.mark.usefixtures("web_on")
@pytest.mark.parametrize("admin_from_internet", [False, True])
async def test_the_check_goes_through_the_tunnel_to_the_running_game(
    client: httpx2.AsyncClient,
    manager: Manager,
    config: Path,
    monkeypatch: pytest.MonkeyPatch,
    admin_from_internet: bool,
):
    with (config / "web.toml").open("a", encoding="utf-8") as file:
        file.write(f"admin_from_internet = {str(admin_from_internet).lower()}\n")

    class Tunnel(httpx2.AsyncHTTPTransport):
        """Hands requests for the public address to the player page, like cloudflared."""

        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            assert request.url.host == "game.example.com"
            assert manager.system is not None
            assert manager.system.game.web is not None
            port = manager.system.game.web.bound_port
            request.url = request.url.copy_with(scheme="http", host="127.0.0.1", port=port)
            return await super().handle_async_request(request)

    monkeypatch.setattr(internet, "new_client", lambda: httpx2.AsyncClient(transport=Tunnel()))
    await client.put("/api/setup/internet", json={"address": "game.example.com"})

    assert (await client.post("/api/setup/internet/check")).json() == {
        "address": "https://game.example.com",
        "outcome": "reached",
        "status": 200,
        "admin_open": admin_from_internet,
    }


@pytest.mark.usefixtures("web_on")
@pytest.mark.parametrize(
    ("status", "body", "outcome"),
    [
        (530, "error code: 1033", "no_tunnel"),
        (502, "Bad gateway", "game_not_found"),
        (400, "Invalid host header", "wrong_port"),
        (400, "Bad request", "other_site"),
        (200, '{"run": "another", "admin_open": false}', "other_game"),
        (200, "<h1>My blog</h1>", "other_site"),
        (302, "", "other_site"),
        (404, "", "other_site"),
    ],
)
async def test_the_check_tells_what_answers_instead(
    client: httpx2.AsyncClient,
    outside: Callable[[Answer], None],
    status: int,
    body: str,
    outcome: str,
):
    await client.put("/api/setup/internet", json={"address": "game.example.com"})
    outside(lambda _: httpx2.Response(status, text=body))
    answer = (await client.post("/api/setup/internet/check")).json()
    assert (answer["outcome"], answer["status"], answer["admin_open"]) == (outcome, status, None)


@pytest.mark.parametrize(
    ("cause", "outcome"),
    [
        (socket.gaierror(11001, "getaddrinfo failed"), "unknown_address"),
        (ssl.SSLCertVerificationError("no certificate"), "no_https"),
        (ConnectionRefusedError(), "unreachable"),
    ],
)
async def test_the_check_tells_why_nothing_answers(cause: Exception, outcome: str):
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("failed", request=request) from cause

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(fail)) as http:
        found = await internet.check_address(http, "https://game.example.com", "run")
    assert (found.outcome, found.status) == (outcome, None)


async def test_a_real_client_recognises_unknown_names_and_missing_https():
    """The causes come from httpx2 and its transport, not from this project."""
    async with internet.new_client() as http:
        found = await internet.check_address(http, "https://game.invalid", "run")
        assert found.outcome == "unknown_address"

        async def plain(_: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            await writer.drain()
            writer.close()

        async with await asyncio.start_server(plain, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            found = await internet.check_address(http, f"https://127.0.0.1:{port}", "run")
        assert found.outcome == "no_https"


async def test_the_check_needs_the_player_page(client: httpx2.AsyncClient):
    answer = await client.post("/api/setup/internet/check")  # enabled = false in the fixture
    assert (answer.status_code, answer.json()["detail"]) == (409, "The player page is switched off")


async def test_the_snapshot_shows_logins_from_the_internet(manager: Manager):
    await manager.start_system()
    assert manager.system is not None
    viewer = Viewer(id="1", login="ann", display_name="Ann")
    await manager.system.bus.publish(PlayerLoggedIn(viewer=viewer, from_internet=False))
    assert manager.snapshot().internet_login is None
    await manager.system.bus.publish(PlayerLoggedIn(viewer=viewer, from_internet=True))
    assert manager.snapshot().internet_login == "Ann"
    await manager.restart_system("test")
    assert manager.snapshot().internet_login is None
