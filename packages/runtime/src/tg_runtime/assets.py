"""Resolving feature asset files, with optional project-folder overrides.

Used by every server that sends feature assets (the overlay, the player page), so an override
in ``assets/<feature>/...`` shows up everywhere the same file is used.

Besides the files it ships, a feature can have folders of its own files (below the data folder)
served: see :attr:`~tg_runtime.features.FeatureDefinition.served_folders`. Those may come from
other people (an imported collection), so scripts in them are never served.
"""

from collections.abc import Mapping
from pathlib import Path

SCRIPT_SUFFIXES = (".js", ".mjs")


class AssetResolver:
    """Finds asset files: an override folder first, then the feature's own ``assets/``, then
    the folders of its own files.

    Dropping ``<override_dir>/<feature>/<path>`` next to the config replaces the file
    ``<path>`` shipped by that feature, without touching the feature package.
    """

    def __init__(
        self,
        feature_dirs: Mapping[str, Path],
        override_dir: Path | None,
        served_folders: Mapping[str, Mapping[str, Path]] | None = None,
    ) -> None:
        """``feature_dirs`` maps each feature key to its own ``assets/`` folder.
        ``served_folders`` maps feature keys to folder name → folder: ``<name>/x.png`` is the
        file ``x.png`` in it."""
        self._feature_dirs = dict(feature_dirs)
        self._served_folders = dict(served_folders or {})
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
        if relative_path.lower().endswith(SCRIPT_SUFFIXES):
            return None  # code comes only from the feature itself or the streamer's overrides
        name, _, rest = relative_path.partition("/")
        folder = self._served_folders.get(feature, {}).get(name)
        path = None if folder is None else _safe_join(folder, rest)
        return path if path is not None and path.is_file() else None


def _safe_join(base: Path, relative_path: str) -> Path | None:
    """Join, refusing anything that escapes ``base`` (e.g. ``../../secrets``)."""
    base = base.resolve()
    path = (base / relative_path).resolve()
    return path if path.is_relative_to(base) else None
