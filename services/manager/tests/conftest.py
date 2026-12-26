"""Fakes of OBS and Twitch, and fixtures for the browser tests.

The browser tests (``@pytest.mark.browser``) need Chromium for Playwright, installed once with
``uv run playwright install chromium``; without it they are skipped with that hint. On CI (the
``CI`` environment variable is set, as GitHub Actions does) a missing Chromium is an error
instead, so the tests can't be skipped there by accident.

Playwright's sync API runs its own event loop in this thread while it is started, and
pytest-asyncio can't run async tests while that loop exists. So Playwright is started per
test *module* (and stopped when the module is done), not per session as the
``pytest-playwright`` plugin does it.
"""

import asyncio
import json
import os
import threading
from collections.abc import Callable, Coroutine, Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from playwright.sync_api import Browser, Page, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from websockets.asyncio.server import ServerConnection, serve

from tg_runtime import EmbeddedServer

MISSING_BROWSER = (
    "Chromium for Playwright isn't installed: run `uv run playwright install chromium`"
)


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        try:
            launched = playwright.chromium.launch()
        except PlaywrightError as error:
            if "Executable doesn't exist" in str(error):
                if os.environ.get("CI"):
                    pytest.fail(MISSING_BROWSER)
                pytest.skip(MISSING_BROWSER)
            raise
        yield launched
        launched.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    """A fresh browser context (no cookies from other tests) with one page."""
    context = browser.new_context()
    yield context.new_page()
    context.close()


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
