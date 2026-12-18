"""Tests against a fake OBS: a tiny obs-websocket v5 server."""

import asyncio
import json
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import Any

import pytest
from pydantic import SecretStr
from websockets.asyncio.server import ServerConnection, serve

from tg_contracts import ConnectionStateChanged, CurrentSceneRequested, SceneChanged
from tg_obs_gateway import ObsGateway, ObsSettings
from tg_obs_gateway.protocol import AUTHENTICATION_FAILED, auth_response
from tg_runtime import InMemoryBus, Supervisor


class FakeObs:
    def __init__(self, scene: str = "Lobby", password: str | None = None) -> None:
        self.scene = scene
        self.password = password
        self.clients: list[ServerConnection] = []
        self.subscriptions: list[int] = []

    async def handle(self, connection: ServerConnection) -> None:
        hello: dict[str, Any] = {"obsWebSocketVersion": "5.5.0", "rpcVersion": 1}
        if self.password:
            hello["authentication"] = {"challenge": "c", "salt": "s"}
        await connection.send(json.dumps({"op": 0, "d": hello}))

        identify = json.loads(await connection.recv())["d"]
        if self.password and identify.get("authentication") != auth_response(
            self.password, "s", "c"
        ):
            await connection.close(AUTHENTICATION_FAILED, "Authentication failed.")
            return
        self.subscriptions.append(identify["eventSubscriptions"])
        await connection.send(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}))

        self.clients.append(connection)
        async for raw in connection:
            request = json.loads(raw)["d"]
            if request["requestType"] == "GetCurrentProgramScene":
                response = {
                    "requestType": "GetCurrentProgramScene",
                    "requestId": request["requestId"],
                    "requestStatus": {"result": True, "code": 100},
                    "responseData": {"sceneName": self.scene, "sceneUuid": "u"},
                }
                await connection.send(json.dumps({"op": 7, "d": response}))

    async def switch(self, scene: str) -> None:
        self.scene = scene
        event = {
            "eventType": "CurrentProgramSceneChanged",
            "eventIntent": 4,
            "eventData": {"sceneName": scene, "sceneUuid": "u"},
        }
        for client in self.clients:
            await client.send(json.dumps({"op": 5, "d": event}))


@asynccontextmanager
async def running(
    obs: FakeObs, password: str | None = None
) -> AsyncGenerator[tuple[InMemoryBus, ObsGateway, Supervisor, list[str]]]:
    async with serve(obs.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        bus = InMemoryBus()
        scenes: list[str] = []

        async def record(event: SceneChanged) -> None:
            scenes.append(event.scene)

        bus.subscribe(SceneChanged, record)
        settings = ObsSettings(
            port=port,
            password=SecretStr(password) if password else None,
            reconnect_seconds=0.1,
            reconnect_max_seconds=0.2,
        )
        gateway = ObsGateway(bus, settings)
        supervisor = Supervisor(bus)
        supervisor.add(gateway)
        await supervisor.start_all()
        try:
            yield bus, gateway, supervisor, scenes
        finally:
            await supervisor.stop_all()


async def until(condition: Callable[[], bool]) -> None:
    """Wait (up to 2 s) until ``condition()`` holds. Polling is fine for test assertions."""
    async with asyncio.timeout(2):
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.01)


async def test_reports_current_scene_and_switches():
    obs = FakeObs(scene="Lobby")
    async with running(obs) as (_, _, _, scenes):
        await until(lambda: scenes == ["Lobby"])
        await obs.switch("Game")
        await until(lambda: scenes == ["Lobby", "Game"])

    assert obs.subscriptions == [1 << 2]  # only scene events


async def test_answers_scene_requests():
    obs = FakeObs(scene="Lobby")
    async with running(obs) as (bus, _, _, scenes):
        await until(lambda: scenes == ["Lobby"])
        await bus.publish(CurrentSceneRequested())
        await until(lambda: scenes == ["Lobby", "Lobby"])


async def test_authenticates_with_password():
    obs = FakeObs(scene="Secret", password="hunter2")
    async with running(obs, password="hunter2") as (_, _, _, scenes):
        await until(lambda: scenes == ["Secret"])


@pytest.mark.parametrize("password", [None, "wrong"])
async def test_missing_or_wrong_password_fails_the_service(password: str | None):
    obs = FakeObs(password="hunter2")
    async with running(obs, password=password) as (_, _, supervisor, scenes):
        await until(lambda: supervisor.state("obs") == "failed")

    assert scenes == []


async def test_retries_until_obs_is_reachable():
    obs = FakeObs(scene="Late")
    async with serve(obs.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
    # The server is closed now: the port is (very likely) free and refuses connections.
    bus = InMemoryBus()
    states: list[ConnectionStateChanged] = []

    async def record(event: ConnectionStateChanged) -> None:
        states.append(event)

    bus.subscribe(ConnectionStateChanged, record)
    settings = ObsSettings(port=port, reconnect_seconds=0.1, reconnect_max_seconds=0.1)
    gateway = ObsGateway(bus, settings)
    supervisor = Supervisor(bus)
    supervisor.add(gateway)
    await supervisor.start_all()
    try:
        await asyncio.sleep(0.25)
        assert supervisor.state("obs") == "running"
        assert not gateway.connected.is_set()
        async with serve(obs.handle, "127.0.0.1", port):
            await asyncio.wait_for(gateway.connected.wait(), timeout=2)
    finally:
        await supervisor.stop_all()

    # (How many attempts fail first depends on the OS: Windows takes ~2 s to refuse one.)
    first_success = next(i for i, s in enumerate(states) if s.state == "connected")
    failures, success = states[:first_success], states[first_success]
    assert all(f.state == "disconnected" and f.retry_in_seconds is not None for f in failures)
    assert success.service == "obs"
    assert success.target == f"OBS at ws://127.0.0.1:{port}"


async def test_reconnects_when_obs_restarts():
    obs = FakeObs(scene="Lobby")
    async with serve(obs.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        bus = InMemoryBus()
        scenes: list[str] = []
        states: list[str] = []

        async def record_scene(event: SceneChanged) -> None:
            scenes.append(event.scene)

        async def record_state(event: ConnectionStateChanged) -> None:
            states.append(event.state)

        bus.subscribe(SceneChanged, record_scene)
        bus.subscribe(ConnectionStateChanged, record_state)
        settings = ObsSettings(port=port, reconnect_seconds=0.1, reconnect_max_seconds=0.1)
        gateway = ObsGateway(bus, settings)
        supervisor = Supervisor(bus)
        supervisor.add(gateway)
        await supervisor.start_all()
        await until(lambda: scenes == ["Lobby"])

    # OBS quit (the server closed its connections); it comes back with another scene.
    await until(lambda: not gateway.connected.is_set())
    obs.scene = "Game"
    try:
        async with serve(obs.handle, "127.0.0.1", port):
            await until(lambda: scenes == ["Lobby", "Game"])
    finally:
        await supervisor.stop_all()

    assert supervisor.state("obs") == "stopped"  # never failed
    assert states[:2] == ["connected", "disconnected"]
    assert "connected" in states[2:]


def test_password_is_hidden_in_repr():
    assert "hunter2" not in repr(ObsSettings(password=SecretStr("hunter2")))
