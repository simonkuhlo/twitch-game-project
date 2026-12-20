"""Resolving feature asset files, with optional project-folder overrides.

Used by every server that sends feature assets (the overlay, the player page), so an override
in ``assets/<feature>/...`` shows up everywhere the same file is used.
"""

from collections.abc import Mapping
from pathlib import Path


class AssetResolver:
    """Finds asset files: an override folder first, then the feature's own ``assets/``.

    Dropping ``<override_dir>/<feature>/<path>`` next to the config replaces the file
    ``<path>`` shipped by that feature, without touching the feature package.
    """

    def __init__(self, feature_dirs: Mapping[str, Path], override_dir: Path | None) -> None:
        """``feature_dirs`` maps each feature key to its own ``assets/`` folder."""
        self._feature_dirs = dict(feature_dirs)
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
