"""The OBS gateway service, and one-off jobs in OBS for the guided setup."""

from tg_obs_gateway.assistant import (
    ObsScenes,
    ObsUnreachableError,
    OverlayOutcome,
    add_overlay,
    list_scenes,
)
from tg_obs_gateway.protocol import ObsAuthError, ObsPasswordNeededError, ObsRequestError
from tg_obs_gateway.service import ObsGateway, ObsSettings

__all__ = [
    "ObsAuthError",
    "ObsGateway",
    "ObsPasswordNeededError",
    "ObsRequestError",
    "ObsScenes",
    "ObsSettings",
    "ObsUnreachableError",
    "OverlayOutcome",
    "add_overlay",
    "list_scenes",
]
