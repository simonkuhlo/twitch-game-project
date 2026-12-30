"""One-off jobs in OBS for the guided setup: try a connection, list the scenes, add the overlay.

Each call opens its own connection and closes it again, independent of the running
:class:`~tg_obs_gateway.service.ObsGateway`, so settings can be tried before they are saved.
Only :func:`add_overlay` changes anything in OBS, and only what its name says.
"""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from itertools import count
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

from tg_obs_gateway.protocol import ObsSession, open_session
from tg_obs_gateway.service import ObsSettings

TIMEOUT_SECONDS = 10
BROWSER_SOURCE = "browser_source"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class ObsUnreachableError(Exception):
    """OBS doesn't answer: not running, its WebSocket server is off, or a wrong address."""


class ObsScenes(BaseModel):
    model_config = ConfigDict(frozen=True)

    scenes: list[str]
    """In the order OBS shows them."""
    current: str | None
    """The live (program) scene."""


type OverlayOutcome = Literal["added", "reused", "exists"]
"""``added``: a new source. ``reused``: the overlay source of another scene now shows in this
one too. ``exists``: the scene already had it, nothing was changed."""


class _Input(BaseModel):
    inputName: str


class _SceneItem(BaseModel):
    sourceName: str


class _Scene(BaseModel):
    sceneName: str


@asynccontextmanager
async def _session(settings: ObsSettings) -> AsyncGenerator[ObsSession]:
    """A short connection. Raises :class:`ObsUnreachableError` or ``ObsAuthError``."""
    password = settings.password.get_secret_value() if settings.password else None
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            connection = await open_session(settings.url, password, event_subscriptions=0)
            try:
                yield ObsSession(connection)
            finally:
                await connection.close()
    except (OSError, ConnectionClosed, InvalidHandshake, InvalidURI, TimeoutError) as error:
        raise ObsUnreachableError(str(error) or type(error).__name__) from error


async def list_scenes(settings: ObsSettings) -> ObsScenes:
    """Connect with ``settings`` and list the scenes; also the test of a connection."""
    async with _session(settings) as obs:
        answer = await obs.request("GetSceneList")
        scenes = [_Scene.model_validate(scene).sceneName for scene in answer.get("scenes", [])]
        current = answer.get("currentProgramSceneName")
        # OBS lists them from bottom to top.
        return ObsScenes(scenes=scenes[::-1], current=current if current else None)


async def add_overlay(
    settings: ObsSettings, *, scene: str, url: str, title: str | None = None
) -> OverlayOutcome:
    """Show the overlay page ``url`` in ``scene`` as a Browser Source of OBS's canvas size.
    ``title`` tells the sources of several overlays apart."""
    name = settings.overlay_source if title is None else f"{settings.overlay_source} - {title}"
    async with _session(settings) as obs:
        listed = await obs.request("GetInputList")
        names = [_Input.model_validate(item).inputName for item in listed.get("inputs", [])]
        browsers = await obs.request("GetInputList", {"inputKind": BROWSER_SOURCE})
        overlays: list[str] = []
        for item in browsers.get("inputs", []):
            source = _Input.model_validate(item).inputName
            found = await obs.request("GetInputSettings", {"inputName": source})
            if same_page(str(found.get("inputSettings", {}).get("url", "")), url):
                overlays.append(source)

        items = await obs.request("GetSceneItemList", {"sceneName": scene})
        in_scene = {_SceneItem.model_validate(i).sourceName for i in items.get("sceneItems", [])}
        if in_scene & set(overlays):
            return "exists"
        if overlays:
            await obs.request("CreateSceneItem", {"sceneName": scene, "sourceName": overlays[0]})
            return "reused"

        video = await obs.request("GetVideoSettings")
        size: dict[str, Any] = {"width": video["baseWidth"], "height": video["baseHeight"]}
        await obs.request(
            "CreateInput",
            {
                "sceneName": scene,
                "inputName": _unused(name, names),
                "inputKind": BROWSER_SOURCE,
                "inputSettings": {"url": url, **size},
                "sceneItemEnabled": True,
            },
        )
        return "added"


def same_page(one: str, other: str) -> bool:
    """Both addresses open the same page: ``localhost`` is ``127.0.0.1``, ``?debug`` is ignored."""

    def key(url: str) -> tuple[str, int | None, str]:
        try:
            parts = urlsplit(url)
            host = parts.hostname or ""
            return ("local" if host in LOOPBACK else host, parts.port, parts.path or "/")
        except ValueError:  # e.g. a port that isn't a number
            return (url, None, "")

    return key(one) == key(other)


def _unused(name: str, taken: list[str]) -> str:
    """OBS needs a unique name for every source: ``name``, else ``name 2``, ``name 3``, ..."""
    if name not in taken:
        return name
    return next(f"{name} {n}" for n in count(2) if f"{name} {n}" not in taken)
