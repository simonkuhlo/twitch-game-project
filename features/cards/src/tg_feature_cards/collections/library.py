"""The collections on disk, and the catalog the enabled ones make together.

A collection is the folder ``<data_dir>/cards/collections/<id>/`` with a ``collection.toml``
(see :class:`~tg_feature_cards.domain.collections.Collection`) and its images. Which ones are
enabled is the setting ``collections``.
"""

import hashlib
import os
import re
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from tg_contracts import TriggerSpec
from tg_feature_cards.collections.rewards import OPEN_PACK
from tg_feature_cards.collections.sharing import COLLECTION_FILE, allowed_image, collection_toml
from tg_feature_cards.domain.base import ID_PATTERN, collection_of
from tg_feature_cards.domain.characters import loadout_problems
from tg_feature_cards.domain.collections import COLLECTIONS_FOLDER, Collection, merge
from tg_feature_cards.settings import CardsGame, CardsRules, CardsSettings
from tg_runtime import ConfigError, LoadedFeature
from tg_runtime.settings import RawConfig, format_validation_error, read_toml, validate

FILE_NAME = COLLECTION_FILE
REMOVED_FOLDER = "removed"
"""Next to the collections folder: removed and replaced collections, kept for the streamer."""
STAGING_FOLDER = "staging"
"""Next to the collections folder: imports before they are complete."""


class CollectionLibrary:
    """Reads and writes collection folders. ``files_dir`` is the feature's files folder;
    ``None``: there is none, so no collections."""

    def __init__(self, files_dir: Path | None) -> None:
        self.files_dir = files_dir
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
        temporary = file.with_suffix(".tmp")
        temporary.write_text(collection_toml(collection), encoding="utf-8", newline="\n")
        os.replace(temporary, file)

    # Images

    def images(self, collection_id: str) -> dict[str, int]:
        """Every image in the folder that could be shared: path → size in bytes."""
        folder = self.folder(collection_id)
        return {
            path.relative_to(folder).as_posix(): path.stat().st_size
            for path in sorted(folder.rglob("*"))
            if allowed_image(path.name) and path.is_file()
        }

    def read_image(self, collection_id: str, path: str) -> bytes | None:
        """``None`` if there is no such file inside the folder."""
        folder = self.folder(collection_id).resolve()
        file = (folder / path).resolve()  # follows links, so none can lead outside
        return file.read_bytes() if file.is_relative_to(folder) and file.is_file() else None

    def add_image(self, collection_id: str, name: str, content: bytes) -> str:
        """Store an image under a free name like ``name`` and return its path. The same image
        is stored only once."""
        folder = self.folder(collection_id) / "images"
        folder.mkdir(exist_ok=True)
        wanted = Path(name)
        number = 1
        while True:
            file = folder / (name if number == 1 else f"{wanted.stem}_{number}{wanted.suffix}")
            if not file.exists():
                file.write_bytes(content)
            elif file.read_bytes() != content:
                number += 1
                continue
            return f"images/{file.name}"

    # Whole collections

    def stage(self, collection: Collection, images: Mapping[str, bytes]) -> Path:
        """Write a complete collection folder aside, to :meth:`install` or :meth:`discard`."""
        staging = self._aside(STAGING_FOLDER)
        folder = Path(tempfile.mkdtemp(dir=staging))
        try:
            text = collection_toml(collection)
            (folder / FILE_NAME).write_text(text, encoding="utf-8", newline="\n")
            for path, content in images.items():
                (folder / path).parent.mkdir(parents=True, exist_ok=True)
                (folder / path).write_bytes(content)
        except OSError:
            self.discard(folder)
            raise
        return folder

    def discard(self, staged: Path) -> None:
        shutil.rmtree(staged, ignore_errors=True)

    def install(self, collection_id: str, staged: Path) -> Path | None:
        """Make a staged folder the collection, completely or not at all. A collection that is
        there is moved aside first; returns where to."""
        folder = self.folder(collection_id)
        folder.parent.mkdir(parents=True, exist_ok=True)
        old = self.remove(collection_id) if folder.exists() else None
        try:
            staged.rename(folder)
        except OSError:
            if old is not None:
                old.rename(folder)
            raise
        return old

    def remove(self, collection_id: str) -> Path:
        """Move the folder to the removed ones and return where it is now."""
        name = f"{collection_id}-{datetime.now():%Y%m%d-%H%M%S}"
        target = self._aside(REMOVED_FOLDER) / name
        number = 2
        while target.exists():
            target = target.with_name(f"{name}-{number}")
            number += 1
        return self.folder(collection_id).rename(target)

    def _aside(self, name: str) -> Path:
        if self.files_dir is None:
            raise ConfigError("There is no data folder for collections")
        folder = self.files_dir / name
        folder.mkdir(parents=True, exist_ok=True)
        return folder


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


def assemble_feature(feature: LoadedFeature[CardsSettings]) -> Assembled:
    """The game the loaded feature and its enabled collections make, see :func:`assemble`."""
    enabled = load_enabled(CollectionLibrary(feature.files_dir), feature.settings.collections)
    return assemble(feature.settings, feature.triggers(OPEN_PACK), enabled)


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
    boss_fight = settings.boss_fight
    if boss_fight.boss is not None:
        there = usable("settings.boss_fight.boss", boss_fight.boss, set(characters))
        for group, ids in boss_fight.loadout.items():
            for card_id in ids:
                there &= usable(f"settings.boss_fight.loadout.{group}", card_id, card_ids)
        if not there:
            boss_fight = boss_fight.model_copy(update={"boss": None})
    if not characters:
        warnings.append("No enabled collection has a character, so the card game is not set up")
        return Assembled(None, enabled, warnings)

    rules: dict[str, Any] = {name: getattr(settings, name) for name in CardsRules.model_fields}
    rules["boss_fight"] = boss_fight
    try:
        game = CardsGame(
            **rules,
            **merged,
            default_character=default or characters[0],
            starter_cards=starter_cards,
        )
    except ValidationError as error:
        raise ConfigError(format_validation_error(error, "the enabled collections")) from error
    if boss_fight.boss is not None:
        boss = game.character_by_id[boss_fight.boss]
        if found := loadout_problems(boss, boss_fight.loadout, None, game.card_by_id):
            raise ConfigError(f"settings.boss_fight.loadout: {' '.join(found)}")
    return Assembled(game, enabled, warnings)
