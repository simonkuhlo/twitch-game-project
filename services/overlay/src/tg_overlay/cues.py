"""Finds what the browser needs to show a cue, from the features' configuration."""

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, JsonValue

from tg_contracts import PlayCue
from tg_runtime import CueConfig, LoadedFeature

OVERLAY_KEY = "overlay"
"""Stands in the place of a feature key for the overlay's own cues and assets."""


class CueMessage(BaseModel):
    """What the overlay page receives over its WebSocket."""

    model_config = ConfigDict(frozen=True)

    type: Literal["cue"] = "cue"
    cue: str
    template_url: str
    assets_url: str
    duration_ms: int
    data: dict[str, JsonValue]


class CueStop(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["stop"] = "stop"
    cue: str


class CueResolver:
    def __init__(
        self,
        features: Sequence[LoadedFeature[Any]],
        own_cues: Mapping[str, CueConfig] | None = None,
    ) -> None:
        """``own_cues`` are the overlay's own ones, which belong to no feature
        (``overlay.*``)."""
        self._cues = {feature.key: feature.config.cues for feature in features}
        self._cues[OVERLAY_KEY] = dict(own_cues or {})

    def resolve(self, command: PlayCue) -> CueMessage | None:
        """``None`` if neither an enabled feature nor the overlay itself has this cue."""
        feature_key, _, cue_name = command.cue.partition(".")
        cue = self._cues.get(feature_key, {}).get(cue_name)
        if cue is None:
            return None
        assets_url = f"/assets/{feature_key}"
        return CueMessage(
            cue=command.cue,
            template_url=f"{assets_url}/{cue.template}",
            assets_url=assets_url,
            duration_ms=cue.duration_ms if command.duration_ms is None else command.duration_ms,
            data=command.data,
        )
