"""The collections on disk, and the catalog the enabled ones make together.

A collection is the folder ``<data_dir>/cards/collections/<id>/`` with a ``collection.toml``
(see :class:`~tg_feature_cards.domain.collections.Collection`) and its images. Which ones are
enabled is the setting ``collections``.
"""

import hashlib
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import tomlkit
from pydantic import ValidationError

from tg_contracts import TriggerSpec
from tg_feature_cards.domain.base import ID_PATTERN, collection_of
from tg_feature_cards.domain.collections import COLLECTIONS_FOLDER, Collection, merge
from tg_runtime import ConfigError
from tg_runtime.settings import RawConfig, format_validation_error, read_toml, validate

if TYPE_CHECKING:  # feature.py imports this module
    from tg_feature_cards.feature import CardsGame, CardsSettings

FILE_NAME = "collection.toml"


class CollectionLibrary:
    """Reads and writes collection folders. ``files_dir`` is the feature's files folder;
    ``None``: there is none, so no collections."""

    def __init__(self, files_dir: Path | None) -> None:
        self.root = None if files_dir is None else files_dir / COLLECTIONS_FOLDER

    def folder(self, collection_id: str) -> Path:
        if self.root is None:
            raise ConfigError("There is no data folder for collections")
        if re.fullmatch(ID_PATTERN, collection_id) is None:
            raise ConfigError(f"{collection_id!r} is not a collection id (a-z, 0-9 and _)")
        return self.root / collection_id

    def file(self, collection_id: str) -> Path:
        return self.folder(collection_id) / FILE_NAME

    def ids(self) -> list[str]:
        """Every collection there is, enabled or not."""
        if self.root is None or not self.root.is_dir():
            return []
        return sorted(
            folder.name
            for folder in self.root.iterdir()
            if re.fullmatch(ID_PATTERN, folder.name) and (folder / FILE_NAME).is_file()
        )

    def raw(self, collection_id: str) -> RawConfig:
        """The file as written, not validated."""
        return read_toml(self.file(collection_id))

    def load(self, collection_id: str) -> Collection:
        """Raises :class:`ConfigError` naming the file and the keys if it is invalid."""
        return validate(Collection, self.raw(collection_id), source=str(self.file(collection_id)))

    def version(self, collection_id: str) -> str:
        """Changes whenever the file does."""
        return hashlib.sha256(self.file(collection_id).read_bytes()).hexdigest()[:16]

    def save(self, collection_id: str, collection: Collection) -> None:
        """Write the whole file (comments in it are lost). Readers see the old or the new
        file, never half of one."""
        file = self.file(collection_id)
        file.parent.mkdir(parents=True, exist_ok=True)
        # Only what was set: defaults stay out of the file, tags like `kind` stay in.
        content = collection.model_dump(mode="json", exclude_unset=True, exclude_none=True)
        temporary = file.with_suffix(".tmp")
        temporary.write_text(tomlkit.dumps(content), encoding="utf-8", newline="\n")
        os.replace(temporary, file)


@dataclass(frozen=True)
class Assembled:
    game: CardsGame | None
    """``None``: the enabled collections have no character, so nobody can play."""
    collections: dict[str, Collection] = field(default_factory=dict[str, Collection])
    """The enabled collections that exist, by id."""
    warnings: list[str] = field(default_factory=list[str])


def load_enabled(library: CollectionLibrary, enabled: Sequence[str]) -> dict[str, Collection]:
    """The enabled collections that exist; an invalid one raises :class:`ConfigError`."""
    available = library.ids()
    return {i: library.load(i) for i in enabled if i in available}


def assemble(
    settings: CardsSettings,
    pack_triggers: Sequence[TriggerSpec],
    collections: Mapping[str, Collection],
) -> Assembled:
    """The game the settings and the loaded ``collections`` make.

    A setting or trigger may refer to a collection that isn't there (removed, disabled, not
    imported yet): that is a warning and the reference is ignored, so the game still starts.
    An unknown id in a collection that is there is a mistake: :class:`ConfigError`.
    """
    from tg_feature_cards.feature import CardsGame, CardsRules

    enabled = {i: collections[i] for i in settings.collections if i in collections}
    merged = merge(enabled)
    warnings = [
        f"Collection {i!r} is enabled but there is no such collection"
        for i in settings.collections
        if i not in collections
    ]

    def usable(what: str, item_id: str, known: set[str]) -> bool:
        if item_id in known:
            return True
        collection_id = collection_of(item_id)
        if not collection_id:
            raise ConfigError(f"{what} is {item_id!r}, but must be '<collection>/<id>'")
        if collection_id in enabled:
            there = sorted(i for i in known if collection_of(i) == collection_id)
            raise ConfigError(
                f"{what} is {item_id!r}, which collection {collection_id!r} doesn't have. "
                f"It has: {', '.join(there) or 'none'}"
            )
        warnings.append(f"{what} is {item_id!r}, but collection {collection_id!r} is not enabled")
        return False

    pack_ids = {pack.id for pack in merged["packs"]}
    for number, trigger in enumerate(pack_triggers):
        key = f"actions.open_pack.triggers.{number}.args.pack"
        if "pack" not in trigger.args:
            raise ConfigError(f"{key} is missing: it says which pack the trigger opens")
        usable(key, trigger.args["pack"], pack_ids)
    card_ids = {card.id for card in merged["cards"]}
    characters = [card.id for card in merged["cards"] if card.kind == "character"]
    starter_cards = {
        card_id: count
        for card_id, count in settings.starter_cards.items()
        if usable(f"settings.starter_cards[{card_id!r}]", card_id, card_ids)
    }
    default = settings.default_character
    if default is not None and not usable("settings.default_character", default, set(characters)):
        default = None
    if not characters:
        warnings.append("No enabled collection has a character, so the card game is not set up")
        return Assembled(None, enabled, warnings)

    rules: dict[str, Any] = {name: getattr(settings, name) for name in CardsRules.model_fields}
    try:
        game = CardsGame(
            **rules,
            **merged,
            default_character=default or characters[0],
            starter_cards=starter_cards,
        )
    except ValidationError as error:
        raise ConfigError(format_validation_error(error, "the enabled collections")) from error
    return Assembled(game, enabled, warnings)
