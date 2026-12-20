"""Turning feature-agnostic ``PlayCue`` commands into something the browser can play."""

from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, JsonValue

from tg_contracts import PlayCue
from tg_runtime import LoadedFeature
from tg_runtime.assets import AssetResolver

__all__ = ["AssetResolver", "CueMessage", "CueResolver"]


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
    def __init__(self, features: Sequence[LoadedFeature[Any]]) -> None:
        self._features = {feature.key: feature for feature in features}

    def resolve(self, command: PlayCue) -> CueMessage | None:
        """``None`` if no enabled feature configures this cue."""
        feature_key, _, cue_name = command.cue.partition(".")
        feature = self._features.get(feature_key)
        cue = feature.config.cues.get(cue_name) if feature else None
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
