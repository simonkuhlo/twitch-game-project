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
from tg_obs_gateway import (
    ObsAuthError,
    ObsGateway,
    ObsPasswordNeededError,
    ObsRequestError,
    ObsSettings,
    ObsUnreachableError,
    add_overlay,
    list_scenes,
)
from tg_obs_gateway.assistant import same_page
from tg_obs_gateway.protocol import AUTHENTICATION_FAILED, auth_response
from tg_runtime import InMemoryBus, Supervisor


class FakeObs:
    def __init__(self, scene: str = "Lobby", password: str | None = None) -> None:
        self.scene = scene
        self.password = password
        self.scenes: dict[str, list[str]] = {scene: []}
        """Scene → its sources, from bottom to top like OBS lists them."""
        self.inputs: dict[str, dict[str, Any]] = {}
        """Name → kind and settings of every source."""
        self.requests: list[str] = []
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
            self.requests.append(request["requestType"])
            if request["requestType"] != "GetCurrentProgramScene":
                data = self.answer(request["requestType"], request["requestData"])
                status = {"result": data is not None, "code": 100 if data is not None else 600}
                answer = {**request, "requestStatus": status, "responseData": data}
                await connection.send(json.dumps({"op": 5, "d": {"eventType": "Noise"}}))
                await connection.send(json.dumps({"op": 7, "d": answer}))
                continue
            if request["requestType"] == "GetCurrentProgramScene":
                response = {
                    "requestType": "GetCurrentProgramScene",
                    "requestId": request["requestId"],
                    "requestStatus": {"result": True, "code": 100},
                    "responseData": {"sceneName": self.scene, "sceneUuid": "u"},
                }
                await connection.send(json.dumps({"op": 7, "d": response}))

    def answer(self, kind: str, data: dict[str, Any]) -> dict[str, Any] | None:
        """The response data of a request; ``None``: refused."""
        match kind:
            case "GetSceneList":
                scenes = [{"sceneName": name} for name in self.scenes]
                return {"currentProgramSceneName": self.scene, "scenes": scenes}
            case "GetVideoSettings":
                return {"baseWidth": 2560, "baseHeight": 1440}
            case "GetInputList":
                wanted = data.get("inputKind")
                names = [n for n, i in self.inputs.items() if wanted in (None, i["kind"])]
                return {"inputs": [{"inputName": name} for name in names]}
            case "GetInputSettings":
                return {"inputSettings": self.inputs[data["inputName"]]["settings"]}
            case "GetSceneItemList" if data["sceneName"] in self.scenes:
                sources = self.scenes[data["sceneName"]]
                return {"sceneItems": [{"sourceName": name} for name in sources]}
            case "CreateSceneItem":
                self.scenes[data["sceneName"]].append(data["sourceName"])
                return {}
            case "CreateInput":
                created = {"kind": data["inputKind"], "settings": data["inputSettings"]}
                self.inputs[data["inputName"]] = created
                self.scenes[data["sceneName"]].append(data["inputName"])
                return {}
            case _:
                return None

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
    """Wait (up to 30 s) until ``condition()`` holds. Polling is fine for test assertions."""
    async with asyncio.timeout(30):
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


async def test_retries_until_obs_is_reachable(own_port: int):
    obs = FakeObs(scene="Late")
    bus = InMemoryBus()
    states: list[ConnectionStateChanged] = []

    async def record(event: ConnectionStateChanged) -> None:
        states.append(event)

    bus.subscribe(ConnectionStateChanged, record)
    settings = ObsSettings(port=own_port, reconnect_seconds=0.1, reconnect_max_seconds=0.1)
    gateway = ObsGateway(bus, settings)
    supervisor = Supervisor(bus)
    supervisor.add(gateway)
    await supervisor.start_all()
    try:
        await asyncio.sleep(0.25)
        assert supervisor.state("obs") == "running"
        assert not gateway.connected.is_set()
        async with serve(obs.handle, "127.0.0.1", own_port):
            await asyncio.wait_for(gateway.connected.wait(), timeout=30)
    finally:
        await supervisor.stop_all()

    # (How many attempts fail first depends on the OS: Windows takes ~2 s to refuse one.)
    first_success = next(i for i, s in enumerate(states) if s.state == "connected")
    failures, success = states[:first_success], states[first_success]
    assert all(f.state == "disconnected" and f.retry_in_seconds is not None for f in failures)
    assert success.service == "obs"
    assert success.target == f"OBS at ws://127.0.0.1:{own_port}"


async def test_reconnects_when_obs_restarts(own_port: int):
    obs = FakeObs(scene="Lobby")
    async with serve(obs.handle, "127.0.0.1", own_port):
        bus = InMemoryBus()
        scenes: list[str] = []
        states: list[str] = []

        async def record_scene(event: SceneChanged) -> None:
            scenes.append(event.scene)

        async def record_state(event: ConnectionStateChanged) -> None:
            states.append(event.state)

        bus.subscribe(SceneChanged, record_scene)
        bus.subscribe(ConnectionStateChanged, record_state)
        settings = ObsSettings(port=own_port, reconnect_seconds=0.1, reconnect_max_seconds=0.1)
        gateway = ObsGateway(bus, settings)
        supervisor = Supervisor(bus)
        supervisor.add(gateway)
        await supervisor.start_all()
        await until(lambda: scenes == ["Lobby"])

    # OBS quit (the server closed its connections); it comes back with another scene.
    await until(lambda: not gateway.connected.is_set())
    obs.scene = "Game"
    try:
        async with serve(obs.handle, "127.0.0.1", own_port):
            await until(lambda: scenes == ["Lobby", "Game"])
    finally:
        await supervisor.stop_all()

    assert supervisor.state("obs") == "stopped"  # never failed
    assert states[:2] == ["connected", "disconnected"]
    assert "connected" in states[2:]


def test_password_is_hidden_in_repr():
    assert "hunter2" not in repr(ObsSettings(password=SecretStr("hunter2")))


# --- one-off jobs for the guided setup --------------------------------------------------

OVERLAY = "http://127.0.0.1:8090/"


@asynccontextmanager
async def serving(obs: FakeObs, password: str | None = None) -> AsyncGenerator[ObsSettings]:
    async with serve(obs.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        yield ObsSettings(port=port, password=SecretStr(password) if password else None)


async def test_lists_the_scenes_from_top_to_bottom():
    obs = FakeObs(scene="Game")
    obs.scenes = {"Ending": [], "Game": [], "Lobby": []}
    async with serving(obs) as settings:
        found = await list_scenes(settings)
    assert found.scenes == ["Lobby", "Game", "Ending"]
    assert found.current == "Game"


async def test_a_connection_that_does_not_work_says_why():
    async with serving(FakeObs(password="hunter2"), password="wrong") as settings:
        with pytest.raises(ObsAuthError, match="rejected"):
            await list_scenes(settings)
    async with serving(FakeObs(password="hunter2")) as settings:
        with pytest.raises(ObsPasswordNeededError):
            await list_scenes(settings)
    with pytest.raises(ObsUnreachableError):  # nobody listens there any more
        await list_scenes(settings)


async def test_adds_the_overlay_once_and_reuses_it_in_other_scenes():
    obs = FakeObs(scene="Lobby")
    obs.scenes["Game"] = []
    obs.inputs["Game overlay"] = {"kind": "image_source", "settings": {}}  # the name is taken
    obs.inputs["Alerts"] = {"kind": "browser_source", "settings": {"url": "https://a.test/x"}}
    async with serving(obs) as settings:
        assert await add_overlay(settings, scene="Lobby", url=OVERLAY) == "added"
        assert await add_overlay(settings, scene="Lobby", url=OVERLAY) == "exists"
        assert await add_overlay(settings, scene="Game", url=OVERLAY) == "reused"
        with pytest.raises(ObsRequestError):
            await add_overlay(settings, scene="Gone", url=OVERLAY)
    assert obs.scenes == {"Lobby": ["Game overlay 2"], "Game": ["Game overlay 2"]}
    assert obs.inputs["Game overlay 2"] == {
        "kind": "browser_source",
        "settings": {"url": OVERLAY, "width": 2560, "height": 1440},
    }
    assert obs.requests.count("CreateInput") == 1


def test_the_same_overlay_page_is_recognised():
    assert same_page("http://localhost:8090/?debug", OVERLAY)
    assert same_page("http://127.0.0.1:8090", OVERLAY)
    assert not same_page("http://127.0.0.1:8091/", OVERLAY)
    assert not same_page("http://192.168.1.5:8090/", OVERLAY)
    assert not same_page("", OVERLAY)
    assert not same_page("http://x:port/", OVERLAY)


async def test_several_overlays_are_sources_of_their_own():
    obs = FakeObs(scene="Lobby")
    fights = f"{OVERLAY}o/cards/fights"
    async with serving(obs) as settings:
        assert await add_overlay(settings, scene="Lobby", url=OVERLAY) == "added"
        for outcome in ("added", "exists"):
            added = await add_overlay(settings, scene="Lobby", url=fights, title="Fights")
            assert added == outcome
    assert obs.scenes["Lobby"] == ["Game overlay", "Game overlay - Fights"]
    assert obs.inputs["Game overlay - Fights"]["settings"]["url"] == fights
