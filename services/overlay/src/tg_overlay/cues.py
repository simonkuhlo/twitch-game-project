"""Turning feature-agnostic ``PlayCue`` commands into something the browser can play."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, JsonValue

from tg_contracts import PlayCue
from tg_runtime import LoadedFeature


class CueMessage(BaseModel):
    """What the overlay page receives over its WebSocket."""

    model_config = ConfigDict(frozen=True)

    type: str = "cue"
    cue: str
    template_url: str
    assets_url: str
    duration_ms: int
    data: dict[str, JsonValue]


class AssetResolver:
    """Finds asset files: an override folder first, then the feature's own ``assets/``.

    Dropping ``<override_dir>/<feature>/<path>`` next to the config replaces the file
    ``<path>`` shipped by that feature, without touching the feature package.
    """

    def __init__(self, features: Sequence[LoadedFeature[Any]], override_dir: Path | None) -> None:
        self._feature_dirs = {feature.key: feature.assets_dir for feature in features}
        self._override_dir = override_dir

    def resolve(self, feature: str, relative_path: str) -> Path | None:
        feature_dir = self._feature_dirs.get(feature)
        if feature_dir is None:
            return None
        candidates = [feature_dir]
        if self._override_dir is not None:
            candidates.insert(0, self._override_dir / feature)
        for base in candidates:
            path = _safe_join(base, relative_path)
            if path is not None and path.is_file():
                return path
        return None


def _safe_join(base: Path, relative_path: str) -> Path | None:
    """Join, refusing anything that escapes ``base`` (e.g. ``../../secrets``)."""
    base = base.resolve()
    path = (base / relative_path).resolve()
    return path if path.is_relative_to(base) else None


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
