"""Resolving feature asset files, with optional project-folder overrides."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tg_runtime.features import LoadedFeature


class AssetResolver:
    """Finds asset files: an override folder first, then the feature's own ``assets/``.

    Dropping ``<override_dir>/<feature>/<path>`` next to the config replaces the file
    ``<path>`` shipped by that feature, without touching the feature package.
    """

    def __init__(
        self,
        features: Sequence[LoadedFeature[Any]] | Mapping[str, Path],
        override_dir: Path | None,
    ) -> None:
        if isinstance(features, Mapping):
            self._feature_dirs = dict(features)
        else:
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
