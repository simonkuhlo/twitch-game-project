"""The OBS gateway: turns OBS scene switches into ``SceneChanged`` events.

It only reads from OBS (the one-off jobs in :mod:`.assistant` can add the overlay). If OBS isn't
running or closes, it keeps retrying with backoff, so OBS and the game can be started (and
restarted) in any order.
"""

import asyncio
import logging
from typing import cast

from pydantic import BaseModel, ConfigDict, Field, SecretStr
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

from tg_contracts import CurrentSceneRequested, SceneChanged
from tg_obs_gateway.protocol import (
    EventSubscription,
    ObsAuthError,
    OpCode,
    open_session,
    receive,
    send,
)
from tg_runtime import Backoff, ConnectionMonitor, EventBus

logger = logging.getLogger(__name__)

CURRENT_SCENE_REQUEST = "current-scene"


class ObsSettings(BaseModel):
    """``config/obs.toml``."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = Field(default=4455, ge=1, le=65535)
    password: SecretStr | None = None
    """Keep it in config/obs.local.toml (git-ignored). SecretStr hides it in logs."""
    reconnect_seconds: float = Field(default=2.0, ge=0.1)
    """Wait before the first reconnect attempt; doubles after each failed one."""
    reconnect_max_seconds: float = Field(default=30.0, ge=0.1)
    """Longest wait between reconnect attempts."""

    overlay_source: str = Field(default="Game overlay", min_length=1)
    """Name of the Browser Source the setup page adds to OBS."""

    @property
    def url(self) -> str:
        return f"ws://{self.host}:{self.port}"


class ObsGateway:
    name = "obs"

    def __init__(self, bus: EventBus, settings: ObsSettings) -> None:
        self._bus = bus
        self._settings = settings
        self._connection: ClientConnection | None = None
        self.connected = asyncio.Event()
        """Set while a session with OBS is established (used by tests)."""
        self._monitor = ConnectionMonitor(
            bus,
            self.name,
            f"OBS at {settings.url}",
            Backoff(settings.reconnect_seconds, settings.reconnect_max_seconds),
        )

    async def run(self) -> None:
        subscription = self._bus.subscribe(CurrentSceneRequested, self._on_scene_requested)
        try:
            while True:
                try:
                    await self._session()
                    detail = "OBS closed the connection"
                except ObsAuthError:
                    raise  # a wrong password won't fix itself: let the service fail
                except (OSError, ConnectionClosed, InvalidHandshake, InvalidURI, TimeoutError) as e:
                    detail = str(e) or type(e).__name__
                await self._monitor.failed(detail)  # waits before the next attempt
        finally:
            subscription.cancel()

    async def _session(self) -> None:
        password = self._settings.password
        connection = await open_session(
            self._settings.url,
            password.get_secret_value() if password else None,
            EventSubscription.SCENES,
        )
        logger.info("Connected to OBS at %s", self._settings.url)
        self._connection = connection
        self.connected.set()
        await self._monitor.connected()
        try:
            await self._request_current_scene()
            while True:
                message = await receive(connection)
                await self._handle(message.op, message.d)
        finally:
            self._connection = None
            self.connected.clear()
            await connection.close()

    async def _handle(self, op: int, data: dict[str, object]) -> None:
        if op == OpCode.EVENT and data.get("eventType") == "CurrentProgramSceneChanged":
            await self._report(_text(data.get("eventData"), "sceneName"))
        elif op == OpCode.REQUEST_RESPONSE and data.get("requestId") == CURRENT_SCENE_REQUEST:
            # "sceneName" since obs-websocket 5.3; "currentProgramSceneName" before
            response = data.get("responseData")
            await self._report(_text(response, "sceneName", "currentProgramSceneName"))

    async def _report(self, scene: str | None) -> None:
        if scene is not None:
            logger.info("OBS scene: %s", scene)
            await self._bus.publish(SceneChanged(scene=scene))

    async def _request_current_scene(self) -> None:
        if self._connection is not None:
            await send(
                self._connection,
                OpCode.REQUEST,
                {"requestType": "GetCurrentProgramScene", "requestId": CURRENT_SCENE_REQUEST},
            )

    async def _on_scene_requested(self, _: CurrentSceneRequested) -> None:
        await self._request_current_scene()


def _text(table: object, *keys: str) -> str | None:
    """The first of ``keys`` in ``table`` that holds a string; ``None`` if none does."""
    if not isinstance(table, dict):
        return None
    values = cast(dict[str, object], table)  # JSON object keys are always strings
    for key in keys:
        value = values.get(key)
        if isinstance(value, str):
            return value
    return None
