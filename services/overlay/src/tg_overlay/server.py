"""The overlay web app and the service that runs it.

Routes:
- ``/``                      the page OBS shows as a Browser Source
- ``/ws``                    WebSocket that pushes cues and live cues to the page
- ``/assets/<feature>/<path>`` feature assets (templates, images, ...), overridable
- ``/theme.css``             the streamer's theme (``theme_css``), empty when not set
- ``/static/common/*``       the shared frontend kit, of which the page uses ``theme.css``,
                             ``cues.css``, ``template.js`` and ``cue-clock.js``; the
                             scripts of live cues may use all of it

Protected like the other web servers (``tg_runtime.webserver``): trusted Host names while
bound to a loopback address, and the WebSocket only accepts pages of this server.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.websockets import WebSocketState
from pydantic import BaseModel, ConfigDict, Field

from tg_contracts import (
    LiveCueEnded,
    LiveCuesRequested,
    LiveCueStarted,
    LiveCueUpdated,
    OverlayPagesChanged,
    PlayCue,
)
from tg_overlay.countdown import Countdown
from tg_overlay.cues import OVERLAY_KEY, CueResolver, script_of
from tg_overlay.live import LiveCues
from tg_runtime import (
    NO_STORE,
    SCRIPT_SUFFIXES,
    AssetResolver,
    CueConfig,
    EmbeddedServer,
    EventBus,
    LiveCueConfig,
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
COUNTDOWN_CUE = "countdown"
STOP_TIMEOUT_S = 2
MAX_WAITING = 1000
"""Messages a page may be behind before it is disconnected."""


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
    countdown_cue: LiveCueConfig = LiveCueConfig(script="cues/countdown.js")
    """The live cue behind ``countdown`` in the ``tgame dev`` console, to try live cues. The
    script is replaced like a feature's: ``assets/overlay/cues/countdown.js``."""


class _Page:
    """One connected overlay page and what still has to be sent to it."""

    def __init__(self, socket: WebSocket) -> None:
        self.socket = socket
        self.waiting: asyncio.Queue[BaseModel] = asyncio.Queue(MAX_WAITING)
        self.writer = asyncio.create_task(self._write())

    async def _write(self) -> None:
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # the page is gone
            while True:
                message = await self.waiting.get()
                await self.socket.send_json(message.model_dump(mode="json"))


class Broadcaster:
    """Keeps track of connected overlay pages and sends them messages.

    Every page has a queue of its own: messages arrive in order, and a page that hangs holds up
    neither the others nor whoever sends."""

    def __init__(
        self,
        greeting: Callable[[], BaseModel],
        on_change: Callable[[int], Awaitable[None]] | None = None,
    ) -> None:
        """``greeting`` makes the first message for a page that connects. ``on_change`` is told
        the number of pages whenever it changes."""
        self._pages: set[_Page] = set()
        self._greeting = greeting
        self._on_change = on_change

    @property
    def connection_count(self) -> int:
        return len(self._pages)

    async def serve(self, socket: WebSocket) -> None:
        """Send everything to an accepted socket, until it closes or can't keep up."""
        page = _Page(socket)
        # No await between these two: the page misses nothing and gets nothing twice.
        page.waiting.put_nowait(self._greeting())
        self._pages.add(page)
        reader = asyncio.create_task(_until_closed(socket))
        try:
            await self._changed()
            await asyncio.wait((reader, page.writer), return_when=asyncio.FIRST_COMPLETED)
        finally:
            # Nothing to wait for: this may be cancelled again, and the page has to go anyway.
            reader.cancel()
            page.writer.cancel()
            self._pages.discard(page)
            await self._changed()

    async def _changed(self) -> None:
        if self._on_change is not None:
            await self._on_change(self.connection_count)

    def send(self, message: BaseModel) -> None:
        for page in self._pages:
            try:
                page.waiting.put_nowait(message)
            except asyncio.QueueFull:
                if not page.writer.cancelling():
                    logger.warning("An overlay page can't keep up; disconnecting it")
                    page.writer.cancel()  # it connects again and gets the current state


async def _until_closed(socket: WebSocket) -> None:
    try:
        while True:
            await socket.receive_text()  # we never expect messages; this detects closing
    except WebSocketDisconnect:
        pass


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
        # Browsers run modules only with the right type, and Windows may know another for .js.
        media_type = "text/javascript" if file.suffix.lower() in SCRIPT_SUFFIXES else None
        # NO_STORE: swapped assets show at once
        return FileResponse(file, media_type=media_type, headers=NO_STORE)

    @app.get("/theme.css", include_in_schema=False)  # look-ok: the address to swap it at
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
        await broadcaster.serve(socket)
        if socket.client_state is WebSocketState.CONNECTED:  # it couldn't keep up
            with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # or it is gone
                await socket.close()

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
        self._cues = CueResolver(
            features, {TEST_CUE: settings.test_cue}, {COUNTDOWN_CUE: settings.countdown_cue}
        )
        self._live = LiveCues()
        self._broadcaster = Broadcaster(self._live.now, self._on_pages_changed)
        self.countdown = Countdown(bus, f"{OVERLAY_KEY}.{COUNTDOWN_CUE}")
        """A live cue to try things with. Needs no feature."""
        self.bound_port: int | None = None
        """The actual port while running (useful when configured as 0 = any free port)."""
        self.listening = asyncio.Event()
        self._assets = AssetResolver(
            {**{f.key: f.assets_dir for f in features}, OVERLAY_KEY: OWN_ASSETS_DIR},
            settings.assets_override_dir,
            {f.key: f.served_folders for f in features},
        )
        self.app = create_app(
            self._assets,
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
        self._broadcaster.send(message)

    async def _on_live_cue_started(self, event: LiveCueStarted) -> None:
        found = self._cues.live_cue(event.cue)
        if found is None:
            logger.warning("No configured live cue %s", event.cue)
            return
        feature, config = found
        if self._assets.resolve(feature, config.script) is None:
            logger.error("The script %s of the live cue %s is missing", config.script, event.cue)
            return
        self._broadcaster.send(self._live.start(event, script_of(feature, config)))

    async def _on_live_cue_updated(self, event: LiveCueUpdated) -> None:
        if (message := self._live.update(event)) is not None:
            self._broadcaster.send(message)

    async def _on_live_cue_ended(self, event: LiveCueEnded) -> None:
        if (message := self._live.end(event)) is not None:
            self._broadcaster.send(message)

    async def run(self) -> None:
        server = EmbeddedServer(
            self.app,
            host=self.settings.host,
            port=self.settings.port,
            # Without a limit, a page that was cut off (OBS crashed) can keep it waiting forever:
            # on Windows, asyncio may never report such a connection as closed.
            graceful_timeout=STOP_TIMEOUT_S,
        )
        async with server:
            self.bound_port = server.port
            self.listening.set()
            subscriptions = [
                self._bus.subscribe(PlayCue, self._on_play_cue),
                self._bus.subscribe(LiveCueStarted, self._on_live_cue_started),
                self._bus.subscribe(LiveCueUpdated, self._on_live_cue_updated),
                self._bus.subscribe(LiveCueEnded, self._on_live_cue_ended),
            ]
            port = self.bound_port or self.settings.port
            logger.info("Overlay at %s", local_url(self.settings.host, port))
            try:
                await self._bus.publish(LiveCuesRequested())  # started before this service
                await server.wait()
            finally:
                await self.countdown.end()
                for subscription in subscriptions:
                    subscription.cancel()
                self._live.clear()
                self.bound_port = None
                self.listening.clear()
