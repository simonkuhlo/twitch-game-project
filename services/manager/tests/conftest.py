"""Fakes of OBS and Twitch, and the feature the manager's tests play with."""

import asyncio
import json
import threading
from collections.abc import Callable, Coroutine, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from websockets.asyncio.server import ServerConnection, serve

from tg_contracts import ActionTriggered, Viewer
from tg_runtime import (
    ConfigError,
    CurrentViewer,
    EmbeddedServer,
    FeatureContext,
    FeatureDefinition,
    FeatureDemo,
    FeatureStorage,
    LoadedFeature,
    PlayerRow,
)
from tg_runtime.features import ENTRY_POINT_GROUP

# --- the toys: a feature for the tests of the manager --------------------------------------

TOYS = Path(__file__).parent / "toys"
"""Its files. The code is below, because a ``conftest.py`` can't import its neighbours."""
MIGRATIONS = ["CREATE TABLE players (id TEXT PRIMARY KEY, login TEXT, display_name TEXT)"]


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ToyTexts(_Strict):
    greeting: str

    @field_validator("greeting")
    @classmethod
    def _only_known_names(cls, text: str) -> str:
        try:
            text.format(name="")
        except (KeyError, IndexError) as error:
            raise ValueError(f"unknown placeholder {error}") from None
        return text


class ToyShelf(_Strict):
    places: int = Field(ge=1)


class ToySettings(_Strict):
    page_title: str = Field(min_length=1)
    texts: ToyTexts
    shelf: ToyShelf


def _validate(feature: LoadedFeature[ToySettings]) -> None:
    """A trigger of ``open_box`` says which box, as ``<shelf>/<box>``."""
    for number, trigger in enumerate(feature.triggers("open_box")):
        key = f"actions.open_box.triggers.{number}.args.box"
        if "box" not in trigger.args:
            raise ConfigError(f"{key} is missing")
        if "/" not in trigger.args["box"]:
            raise ConfigError(f"{key}: {trigger.args['box']!r} is not <shelf>/<box>")


async def _add_player(storage: FeatureStorage, viewer: Viewer) -> None:
    row = (viewer.id, viewer.login, viewer.display_name)
    await storage.run(lambda db: db.execute("INSERT OR REPLACE INTO players VALUES (?, ?, ?)", row))


def _setup(ctx: FeatureContext[ToySettings]) -> None:
    storage = ctx.open_storage(MIGRATIONS)
    router = APIRouter()

    @router.get("/me")
    async def me(viewer: CurrentViewer) -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"name": viewer.display_name}

    async def find_players(query: str) -> list[PlayerRow]:
        rows = await storage.run(
            lambda db: db.execute("SELECT id, login, display_name FROM players").fetchall()
        )
        return [
            PlayerRow(Viewer(id=id_, login=login, display_name=name))
            for id_, login, name in rows
            if query.lower() in login
        ]

    async def open_box(event: ActionTriggered) -> None:
        await _add_player(storage, event.viewer)
        await ctx.play_cue(
            "box_opened", viewer=event.viewer.display_name, box=event.args.get("box", "")
        )

    async def wave(event: ActionTriggered) -> None:
        await _add_player(storage, event.viewer)

    ctx.web(title=ctx.settings.page_title, router=router, pages="pages")
    ctx.admin(title="Toys", find_players=find_players)
    ctx.guided_setup(title="Toys", module="setup.js", ready=True)
    ctx.action("open_box", open_box)
    ctx.action("wave", wave)


async def _fill(ctx: FeatureContext[ToySettings]) -> None:
    storage = ctx.open_storage(MIGRATIONS)
    for name in ("Alice", "Newcomer"):
        viewer = Viewer(id=f"dev-{name}", login=name.lower(), display_name=name)
        await _add_player(storage, viewer)


@dataclass(frozen=True)
class ToysEntryPoint:
    """Announces the toys like an installed package would."""

    name: str = "toys"
    value: str = "toys:feature"
    dist: None = None

    def load(self) -> FeatureDefinition[ToySettings]:
        return FeatureDefinition(
            key="toys",
            root=TOYS,
            settings_model=ToySettings,
            setup=_setup,
            validate=_validate,
            demo=FeatureDemo(config=TOYS / "demo.toml", files=TOYS / "files", fill=_fill),
        )


@pytest.fixture(autouse=True)
def only_the_toys_are_installed(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The manager's tests must pass whatever features there are, so they don't see them. Tests
    that check the installed features are marked with ``installed_features``."""
    if request.node.get_closest_marker("installed_features") is not None:
        return

    def entry_points(*, group: str) -> list[ToysEntryPoint]:
        assert group == ENTRY_POINT_GROUP
        return [ToysEntryPoint()]

    for module in ("tg_runtime.features", "tg_manager.system"):
        monkeypatch.setattr(f"{module}.entry_points", entry_points)


# --- fakes of the outside world ------------------------------------------------------------


type Serve = Callable[[asyncio.Event, Callable[[], None]], Coroutine[Any, Any, None]]
"""Serves until the event is set; calls the function once it is ready."""


def _in_thread(serve_until: Serve) -> Callable[[], None]:
    """Runs a server in its own thread and loop, for sync and async tests alike. Returns the
    function that stops it."""
    ready = threading.Event()
    handles: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = []

    async def main() -> None:
        stop = asyncio.Event()
        handles.append((asyncio.get_running_loop(), stop))
        await serve_until(stop, ready.set)

    thread = threading.Thread(target=lambda: asyncio.run(main()), daemon=True)
    thread.start()
    assert ready.wait(20), "the fake didn't start"

    def close() -> None:
        [(loop, stop)] = handles
        loop.call_soon_threadsafe(stop.set)
        thread.join(20)

    return close


@dataclass
class FakeObs:
    """OBS without a password check: any password is fine except ``wrong``."""

    scenes: dict[str, list[str]] = field(default_factory=lambda: {"Game": [], "Lobby": []})
    port: int = 0
    created: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])

    async def handle(self, connection: ServerConnection) -> None:
        challenge = {"challenge": "c", "salt": "s"}
        await connection.send(json.dumps({"op": 0, "d": {"authentication": challenge}}))
        identify = json.loads(await connection.recv())["d"]
        if identify["authentication"] == WRONG_PASSWORD:
            await connection.close(4009, "Authentication failed.")
            return
        await connection.send(json.dumps({"op": 2, "d": {}}))
        async for raw in connection:
            request = json.loads(raw)["d"]
            data = self.answer(request["requestType"], request.get("requestData", {}))
            answer = {"requestStatus": {"result": True, "code": 100}, "responseData": data}
            await connection.send(json.dumps({"op": 7, "d": {**request, **answer}}))

    def answer(self, kind: str, data: dict[str, Any]) -> dict[str, Any]:
        match kind:
            case "GetCurrentProgramScene":
                return {"sceneName": "Lobby"}
            case "GetSceneList":
                scenes = [{"sceneName": name} for name in self.scenes]
                return {"currentProgramSceneName": "Lobby", "scenes": scenes}
            case "GetVideoSettings":
                return {"baseWidth": 1920, "baseHeight": 1080}
            case "GetInputList":
                return {"inputs": [{"inputName": c["inputName"]} for c in self.created]}
            case "GetInputSettings":
                [found] = [c for c in self.created if c["inputName"] == data["inputName"]]
                return {"inputSettings": found["inputSettings"]}
            case "GetSceneItemList":
                sources = self.scenes[data["sceneName"]]
                return {"sceneItems": [{"sourceName": name} for name in sources]}
            case "CreateInput":
                self.created.append(data)
                self.scenes[data["sceneName"]].append(data["inputName"])
                return {}
            case _:
                raise AssertionError(kind)


WRONG_PASSWORD = "DmUKRs2wimZqTs53yIxPU2Ieq78kMz/RLE4I8wJ0D8Y="
"""What a client answers to the fake's challenge with the password ``wrong``."""


@pytest.fixture
def fake_obs() -> Iterator[FakeObs]:
    fake = FakeObs()

    async def run(stop: asyncio.Event, ready: Callable[[], None]) -> None:
        # The manager may still be connected, but can't say goodbye: this blocks its event loop.
        async with serve(fake.handle, "127.0.0.1", 0, close_timeout=0.2) as server:
            fake.port = server.sockets[0].getsockname()[1]
            ready()
            await stop.wait()

    close = _in_thread(run)
    yield fake
    close()


@dataclass
class FakeTwitch:
    """Twitch's login and the few API calls made before EventSub (which isn't faked)."""

    url: str = ""
    confirmed: bool = False
    """The streamer confirmed the code."""
    confidential: bool = False
    broadcaster_type: str = "affiliate"
    client_id: str = ""

    def config(self) -> str:
        return (
            f'auth_url = "{self.url}/oauth2"\napi_url = "{self.url}/helix"\n'
            'eventsub_url = "ws://127.0.0.1:9/ws"\n'
        )

    def app(self) -> FastAPI:
        app = FastAPI()

        def refused(message: str) -> JSONResponse:
            return JSONResponse({"status": 400, "message": message}, status_code=400)

        @app.post("/oauth2/device")
        async def device(request: Request) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
            body = (await request.body()).decode()
            self.client_id = body.split("client_id=")[1].split("&")[0]
            return {
                "device_code": "d",
                "user_code": "ABCD1234",
                "verification_uri": "https://www.twitch.tv/activate?device-code=ABCD1234",
                "interval": 0.05,
            }

        @app.post("/oauth2/token")
        async def token(request: Request) -> Any:  # pyright: ignore[reportUnusedFunction]
            refresh = "grant_type=refresh_token" in (await request.body()).decode()
            if refresh and self.confidential:
                return refused("missing client secret")
            if not refresh and not self.confirmed:
                return refused("authorization_pending")
            return {"access_token": "a", "refresh_token": "r", "scope": []}

        @app.get("/oauth2/validate")
        async def validate() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
            return {"client_id": self.client_id, "login": "streamer", "user_id": "42"}

        @app.get("/helix/users")
        async def users() -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
            user = {"display_name": "Streamer", "broadcaster_type": self.broadcaster_type}
            return {"data": [user]}

        @app.get("/helix/channel_points/custom_rewards")
        async def rewards() -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
            return {"data": []}

        return app


@pytest.fixture
def fake_twitch() -> Iterator[FakeTwitch]:
    fake = FakeTwitch()

    async def run(stop: asyncio.Event, ready: Callable[[], None]) -> None:
        async with EmbeddedServer(fake.app(), host="127.0.0.1", port=0) as server:
            fake.url = f"http://127.0.0.1:{server.port}"
            ready()
            await stop.wait()

    close = _in_thread(run)
    yield fake
    close()
