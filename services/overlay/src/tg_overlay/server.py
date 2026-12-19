"""The overlay web app and the service that runs it.

Routes:
- ``/``                      the page OBS shows as a Browser Source
- ``/ws``                    WebSocket that pushes cues to the page
- ``/assets/<feature>/<path>`` feature assets (templates, images, ...), overridable
"""

import asyncio
import contextlib
import logging
import socket
from collections.abc import Awaitable, Callable, Generator, Sequence
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from tg_contracts import PlayCue
from tg_overlay.cues import AssetResolver, CueMessage, CueResolver
from tg_runtime import EventBus, LoadedFeature

logger = logging.getLogger(__name__)

WEB_DIR = Path(__file__).parent / "web"
NO_CACHE = {"Cache-Control": "no-store"}  # so swapped assets show up without a restart


class OverlaySettings(BaseModel):
    """``config/overlay.toml``."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    host: str = "127.0.0.1"
    port: int = 8090
    """The OBS Browser Source opens http://<host>:<port>/."""
    assets_override_dir: Path | None = Path("assets")
    """Files here replace feature assets with the same path."""


class Broadcaster:
    """Keeps track of connected overlay pages and sends them messages."""

    def __init__(self) -> None:
        self._sockets: set[WebSocket] = set()

    @property
    def connection_count(self) -> int:
        return len(self._sockets)

    def add(self, socket: WebSocket) -> None:
        self._sockets.add(socket)

    def remove(self, socket: WebSocket) -> None:
        self._sockets.discard(socket)

    async def send(self, message: CueMessage) -> None:
        payload = message.model_dump(mode="json")
        for connection in list(self._sockets):
            try:
                await connection.send_json(payload)
            except Exception:  # a page that went away mid-send
                logger.debug("Dropping overlay connection", exc_info=True)
                self.remove(connection)


def create_app(assets: AssetResolver, broadcaster: Broadcaster) -> FastAPI:
    app = FastAPI(title="Overlay", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def revalidate_scripts(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            # Revalidate on every load: after an update, OBS must not keep an old script.
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/", include_in_schema=False)
    async def page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(WEB_DIR / "index.html", headers=NO_CACHE)

    @app.get("/assets/{feature}/{path:path}", include_in_schema=False)
    async def asset(feature: str, path: str) -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        file = assets.resolve(feature, path)
        if file is None:
            raise HTTPException(status_code=404)
        return FileResponse(file, headers=NO_CACHE)

    @app.websocket("/ws")
    async def websocket(socket: WebSocket) -> None:  # pyright: ignore[reportUnusedFunction]
        await socket.accept()
        broadcaster.add(socket)
        try:
            while True:
                await socket.receive_text()  # we never expect messages; this detects closing
        except WebSocketDisconnect:
            pass
        finally:
            broadcaster.remove(socket)

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app


class _EmbeddedServer(uvicorn.Server):
    """Uvicorn normally installs its own Ctrl+C handling; the manager owns that instead."""

    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None]:
        yield


class OverlayService:
    name = "overlay"

    def __init__(
        self,
        bus: EventBus,
        features: Sequence[LoadedFeature[Any]],
        settings: OverlaySettings,
    ) -> None:
        self._bus = bus
        self._settings = settings
        self._cues = CueResolver(features)
        self._broadcaster = Broadcaster()
        self.bound_port: int | None = None
        """The actual port while running (useful when configured as 0 = any free port)."""
        self.listening = asyncio.Event()
        self.app = create_app(
            AssetResolver(features, settings.assets_override_dir), self._broadcaster
        )

    async def _on_play_cue(self, command: PlayCue) -> None:
        message = self._cues.resolve(command)
        if message is None:
            logger.warning("No configured cue %s", command.cue)
            return
        if self._broadcaster.connection_count == 0:
            logger.warning("Cue %s played, but no overlay page is connected", command.cue)
        await self._broadcaster.send(message)

    async def run(self) -> None:
        config = uvicorn.Config(
            self.app,
            host=self._settings.host,
            port=self._settings.port,
            log_config=None,  # use our logging setup
            access_log=False,
        )
        server = _EmbeddedServer(config)
        # Binding ourselves turns "port in use" into a normal OSError (a failed service)
        # instead of uvicorn calling sys.exit(), which would take down the whole process.
        listener = socket.create_server((self._settings.host, self._settings.port))
        self.bound_port = listener.getsockname()[1]
        self.listening.set()
        subscription = self._bus.subscribe(PlayCue, self._on_play_cue)
        serving = asyncio.create_task(server.serve(sockets=[listener]))
        logger.info("Overlay at http://%s:%d/", self._settings.host, self.bound_port)
        try:
            # shield: on cancellation, let uvicorn shut down gracefully instead of mid-request
            await asyncio.shield(serving)
        finally:
            subscription.cancel()
            server.should_exit = True
            await serving
            listener.close()
            self.bound_port = None
            self.listening.clear()
