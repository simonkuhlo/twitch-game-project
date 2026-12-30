"""The overlay web app and the service that runs it.

Routes:
- ``/``                      the page OBS shows as a Browser Source
- ``/ws``                    WebSocket that pushes cues and live cues to the page
- ``/o/<feature>/<name>``    the page of a feature overlay, a Browser Source of its own
- ``/ws/<feature>/<name>``   WebSocket that tells it what to show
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
from collections.abc import Sequence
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
    OverlayReported,
    OverlaysRequested,
    OverlayUpdated,
    PlayCue,
    StageChanged,
)
from tg_overlay.broadcaster import Broadcaster
from tg_overlay.countdown import Countdown
from tg_overlay.cues import OVERLAY_KEY, CueResolver, script_of
from tg_overlay.live import LiveCues
from tg_overlay.pages import FeatureOverlay, FeatureOverlays
from tg_runtime import (
    NO_STORE,
    SCRIPT_SUFFIXES,
    AssetResolver,
    CueConfig,
    EmbeddedServer,
    EventBus,
    LiveCueConfig,
    LoadedFeature,
    OverlayConfig,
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
DEMO_OVERLAY = f"{OVERLAY_KEY}.demo"
STOP_TIMEOUT_S = 2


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
    demo_overlay: OverlayConfig = OverlayConfig(script="overlays/demo.js")
    """The overlay behind ``demo`` in the ``tgame dev`` console, to try feature overlays and
    stages. The script is replaced like a feature's: ``assets/overlay/overlays/demo.js``."""


def create_app(
    assets: AssetResolver,
    broadcaster: Broadcaster,
    overlays: FeatureOverlays | None = None,
    *,
    host: str = "127.0.0.1",
    theme_css: Path | None = None,
) -> FastAPI:
    app = FastAPI(title="Overlay", docs_url=None, redoc_url=None, openapi_url=None)

    def _overlay(feature: str, name: str) -> FeatureOverlay | None:
        return None if overlays is None else overlays.get(f"{feature}.{name}")

    harden(app, host=host)  # static scripts revalidate: OBS must not keep an old one

    @app.get("/", include_in_schema=False)
    async def page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(WEB_DIR / "index.html", headers=NO_STORE)

    @app.get("/o/{feature}/{name}", include_in_schema=False)
    async def feature_page(feature: str, name: str) -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        if _overlay(feature, name) is None:
            raise HTTPException(status_code=404, detail=f"No overlay {feature}/{name}")
        return FileResponse(WEB_DIR / "feature-overlay.html", headers=NO_STORE)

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
        await serve(socket, broadcaster)

    @app.websocket("/ws/{feature}/{name}")
    async def feature_websocket(socket: WebSocket, feature: str, name: str) -> None:  # pyright: ignore[reportUnusedFunction]
        if (overlay := _overlay(feature, name)) is None:
            await socket.close()
            return
        await serve(socket, overlay.pages)

    async def serve(socket: WebSocket, pages: Broadcaster) -> None:
        if not await accept_same_origin(socket):
            return
        await pages.serve(socket)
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
        self.overlays = FeatureOverlays(
            {
                **{key: config for f in features for key, config in f.overlays.items()},
                DEMO_OVERLAY: settings.demo_overlay,
            },
            self._on_pages_changed,
        )
        """The features' overlays, and the demo."""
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
            self.overlays,
            host=settings.host,
            theme_css=settings.theme_css,
        )

    def feature_overlays(self) -> list[FeatureOverlay]:
        """Those a streamer needs in OBS: all without the demo."""
        return [overlay for overlay in self.overlays if overlay.feature != OVERLAY_KEY]

    async def _on_pages_changed(self, count: int, overlay: str | None = None) -> None:
        await self._bus.publish(OverlayPagesChanged(count=count, overlay=overlay))

    def _check_scripts(self) -> None:
        for overlay in self.overlays:
            if self._assets.resolve(overlay.feature, overlay.config.script) is None:
                logger.error(
                    "The script %s of the overlay %s is missing", overlay.config.script, overlay.key
                )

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
                self._bus.subscribe(OverlayReported, self.overlays.on_reported),
                self._bus.subscribe(OverlayUpdated, self.overlays.on_updated),
                self._bus.subscribe(StageChanged, self.overlays.on_stage),
            ]
            port = self.bound_port or self.settings.port
            logger.info("Overlay at %s", local_url(self.settings.host, port))
            self._check_scripts()
            try:
                # What features show already: they started before this service.
                await self._bus.publish(LiveCuesRequested())
                await self._bus.publish(OverlaysRequested())
                await server.wait()
            finally:
                await self.countdown.end()
                for subscription in subscriptions:
                    subscription.cancel()
                self._live.clear()
                self.overlays.clear()
                self.bound_port = None
                self.listening.clear()
