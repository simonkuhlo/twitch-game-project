"""The overlay web app and the service that runs it.

Routes:
- ``/``                      the page OBS shows as a Browser Source
- ``/ws``                    WebSocket that pushes cues to the page
- ``/assets/<feature>/<path>`` feature assets (templates, images, ...), overridable
- ``/theme.css``             the streamer's theme (``theme_css``), empty when not set
- ``/static/common/*``       the shared frontend kit, of which the page uses ``theme.css``,
                             ``cues.css`` and ``template.js``

Protected like the other web servers (``tg_runtime.webserver``): trusted Host names while
bound to a loopback address, and the WebSocket only accepts pages of this server.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from tg_contracts import OverlayPagesChanged, PlayCue
from tg_overlay.cues import OVERLAY_KEY, CueMessage, CueResolver
from tg_runtime import (
    NO_STORE,
    AssetResolver,
    CueConfig,
    EmbeddedServer,
    EventBus,
    LoadedFeature,
    accept_same_origin,
    harden,
    local_url,
    mount_kit,
)

logger = logging.getLogger(__name__)

WEB_DIR = Path(__file__).parent / "web"
OWN_ASSETS_DIR = Path(__file__).parent / "assets"
TEST_CUE = "test"


class OverlaySettings(BaseModel):
    """``config/overlay.toml``."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    host: str = "127.0.0.1"
    port: int = Field(default=8090, ge=0, le=65535)
    """The OBS Browser Source opens http://<host>:<port>/."""
    assets_override_dir: Path | None = Path("assets")
    """Files here replace feature assets with the same path."""
    theme_css: Path | None = None
    """A stylesheet loaded after the shared theme, e.g. to change its --tg-* colours."""
    test_cue: CueConfig = CueConfig(template="cues/test.html", duration_ms=6000)
    """What the setup page's test shows. The template is replaced like a feature's:
    ``assets/overlay/cues/test.html``."""


class Broadcaster:
    """Keeps track of connected overlay pages and sends them messages."""

    def __init__(self, on_change: Callable[[int], Awaitable[None]] | None = None) -> None:
        """``on_change`` is told the number of pages whenever it changes."""
        self._sockets: set[WebSocket] = set()
        self._on_change = on_change

    @property
    def connection_count(self) -> int:
        return len(self._sockets)

    async def add(self, socket: WebSocket) -> None:
        self._sockets.add(socket)
        await self._changed()

    async def remove(self, socket: WebSocket) -> None:
        if socket in self._sockets:
            self._sockets.remove(socket)
            await self._changed()

    async def _changed(self) -> None:
        if self._on_change is not None:
            await self._on_change(self.connection_count)

    async def send(self, message: CueMessage) -> None:
        payload = message.model_dump(mode="json")
        for connection in list(self._sockets):
            try:
                await connection.send_json(payload)
            except Exception:  # a page that went away mid-send
                logger.debug("Dropping overlay connection", exc_info=True)
                await self.remove(connection)


def create_app(
    assets: AssetResolver,
    broadcaster: Broadcaster,
    *,
    host: str = "127.0.0.1",
    theme_css: Path | None = None,
) -> FastAPI:
    app = FastAPI(title="Overlay", docs_url=None, redoc_url=None, openapi_url=None)
    harden(app, host=host)  # static scripts revalidate: OBS must not keep an old one

    @app.get("/", include_in_schema=False)
    async def page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(WEB_DIR / "index.html", headers=NO_STORE)

    @app.get("/assets/{feature}/{path:path}", include_in_schema=False)
    async def asset(feature: str, path: str) -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        file = assets.resolve(feature, path)
        if file is None:
            raise HTTPException(status_code=404)
        return FileResponse(file, headers=NO_STORE)  # swapped assets show at once

    @app.get("/theme.css", include_in_schema=False)
    def theme() -> Response:  # pyright: ignore[reportUnusedFunction]
        # Sync on purpose: FastAPI runs it in a thread, so the file check never blocks the loop.
        # Always answers, so the page needs no condition; read live like the templates.
        if theme_css is not None and theme_css.is_file():
            return FileResponse(theme_css, media_type="text/css", headers=NO_STORE)
        if theme_css is not None:
            logger.warning("Overlay theme_css %s not found", theme_css)
        return Response("", media_type="text/css", headers=NO_STORE)

    @app.websocket("/ws")
    async def websocket(socket: WebSocket) -> None:  # pyright: ignore[reportUnusedFunction]
        if not await accept_same_origin(socket):
            return
        await broadcaster.add(socket)
        try:
            while True:
                await socket.receive_text()  # we never expect messages; this detects closing
        except WebSocketDisconnect:
            pass
        finally:
            await broadcaster.remove(socket)

    mount_kit(app)
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app


class OverlayService:
    name = "overlay"

    def __init__(
        self,
        bus: EventBus,
        features: Sequence[LoadedFeature[Any]],
        settings: OverlaySettings,
    ) -> None:
        self._bus = bus
        self.settings = settings
        self._cues = CueResolver(features, {TEST_CUE: settings.test_cue})
        self._broadcaster = Broadcaster(self._on_pages_changed)
        self.bound_port: int | None = None
        """The actual port while running (useful when configured as 0 = any free port)."""
        self.listening = asyncio.Event()
        self.app = create_app(
            AssetResolver(
                {**{f.key: f.assets_dir for f in features}, OVERLAY_KEY: OWN_ASSETS_DIR},
                settings.assets_override_dir,
                {f.key: f.served_folders for f in features},
            ),
            self._broadcaster,
            host=settings.host,
            theme_css=settings.theme_css,
        )

    async def _on_pages_changed(self, count: int) -> None:
        await self._bus.publish(OverlayPagesChanged(count=count))

    async def play_test_cue(self) -> None:
        """Show ``test_cue``, to see whether the overlay works. Needs no feature."""
        await self._bus.publish(PlayCue(cue=f"{OVERLAY_KEY}.{TEST_CUE}"))

    async def _on_play_cue(self, command: PlayCue) -> None:
        message = self._cues.resolve(command)
        if message is None:
            logger.warning("No configured cue %s", command.cue)
            return
        if self._broadcaster.connection_count == 0:
            logger.warning("Cue %s played, but no overlay page is connected", command.cue)
        await self._broadcaster.send(message)

    async def run(self) -> None:
        server = EmbeddedServer(self.app, host=self.settings.host, port=self.settings.port)
        async with server:
            self.bound_port = server.port
            self.listening.set()
            subscription = self._bus.subscribe(PlayCue, self._on_play_cue)
            port = self.bound_port or self.settings.port
            logger.info("Overlay at %s", local_url(self.settings.host, port))
            try:
                await server.wait()
            finally:
                subscription.cancel()
                self.bound_port = None
                self.listening.clear()
