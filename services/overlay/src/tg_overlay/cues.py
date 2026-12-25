"""Finds what the browser needs to show a cue or a live cue, from the features' configuration."""

from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, JsonValue

from tg_contracts import PlayCue
from tg_overlay.live import LiveCueScript
from tg_runtime import CueConfig, LiveCueConfig, LoadedFeature

OVERLAY_KEY = "overlay"
"""Stands in the place of a feature key for the overlay's own cues and assets."""


class CueMessage(BaseModel):
    """What the overlay page receives over its WebSocket."""

    model_config = ConfigDict(frozen=True)

    type: str = "cue"
    cue: str
    template_url: str
    assets_url: str
    duration_ms: int
    data: dict[str, JsonValue]


class CueResolver:
    def __init__(
        self,
        features: Sequence[LoadedFeature[Any]],
        own_cues: Mapping[str, CueConfig] | None = None,
        own_live_cues: Mapping[str, LiveCueConfig] | None = None,
    ) -> None:
        """``own_cues`` and ``own_live_cues`` are the overlay's own ones, which belong
        to no feature (``overlay.*``)."""
        self._cues = {feature.key: feature.config.cues for feature in features}
        self._cues[OVERLAY_KEY] = dict(own_cues or {})
        self._live_cues = {feature.key: feature.config.live_cues for feature in features}
        self._live_cues[OVERLAY_KEY] = dict(own_live_cues or {})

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

    def live_cue(self, key: str) -> tuple[str, LiveCueConfig] | None:
        """The feature (or :data:`OVERLAY_KEY`) and the configuration of a live cue."""
        feature_key, _, name = key.partition(".")
        config = self._live_cues.get(feature_key, {}).get(name)
        return None if config is None else (feature_key, config)


def script_of(feature_key: str, config: LiveCueConfig) -> LiveCueScript:
    assets_url = f"/assets/{feature_key}"
    return LiveCueScript(
        script_url=f"{assets_url}/{config.script}",
        assets_url=assets_url,
        buffer_ms=config.buffer_ms,
    )
