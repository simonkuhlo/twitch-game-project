"""Writes settings to the feature's config file, for the lab, which runs without the manager."""

from collections.abc import Mapping, MutableMapping
from pathlib import Path
from typing import Any, cast

import tomlkit

from tg_feature_cards.settings import CardsSettings
from tg_runtime import ConfigStore, FeatureDefinition


class SettingsFile:
    def __init__(
        self,
        store: ConfigStore,
        definition: FeatureDefinition[CardsSettings],
        *,
        data_dir: Path | None = None,
    ) -> None:
        self._store = store
        self._definition = definition
        self._data_dir = data_dir

    @property
    def path(self) -> Path:
        return self._store.path_of(f"features/{self._definition.key}")

    def read(self) -> CardsSettings:
        """As the game gets them, with every layer."""
        return self._definition.load(self._store, data_dir=self._data_dir).settings

    def write(self, changes: Mapping[str, Any]) -> None:
        """Change what differs from now in ``[settings]``. Everything else in the file stays,
        comments too."""
        now = self.read().model_dump(mode="json")
        text = self.path.read_text(encoding="utf-8") if self.path.is_file() else ""
        document = tomlkit.parse(text)
        _apply(document, {"settings": changes}, {"settings": now})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(tomlkit.dumps(document), encoding="utf-8", newline="\n")


def _apply(
    table: MutableMapping[str, Any], changes: Mapping[str, Any], now: Mapping[str, Any]
) -> None:
    for key, value in changes.items():
        if value == now.get(key):
            continue
        if not isinstance(value, Mapping):
            table[key] = value
            continue
        if key not in table:
            table[key] = tomlkit.table()
        inner = cast(MutableMapping[str, Any], table[key])
        before = now.get(key)
        _apply(
            inner,
            cast(Mapping[str, Any], value),
            cast(Mapping[str, Any], before) if isinstance(before, Mapping) else {},
        )
