"""Collections: self-contained sets of cards and packs, merged into one catalog.

Inside a collection, cards and packs have short ids (``colt``). In the catalog, in players'
inventories and in the config they are prefixed with the collection's id (``western/colt``),
so collections of different authors never clash.
"""

from collections.abc import Iterable, Mapping
from pathlib import PurePosixPath
from typing import Annotated, Any, Self

from pydantic import AfterValidator, Field, model_validator

from tg_feature_cards.domain.base import StrictModel, collection_of
from tg_feature_cards.domain.cards import Card, Rarity, availability_of, images_of, map_images
from tg_feature_cards.domain.catalog import content_problems
from tg_feature_cards.domain.packs import Pack

COLLECTIONS_FOLDER = "collections"
"""Where collections live below the feature's files folder, and the start of their asset paths."""


class Collection(StrictModel):
    """The content of a ``collection.toml``."""

    name: str = Field(min_length=1, max_length=60)
    author: str = ""
    """Who made the cards and the art."""
    license: str = ""
    """What others may do with it, e.g. ``CC BY 4.0``."""
    description: str = ""
    version: str = ""
    """Any text, e.g. ``1.2``."""
    rarities: dict[str, Rarity] = Field(default_factory=dict[str, Rarity])
    """Rarity key → rarity, from most common to rarest."""
    weapon_types: tuple[str, ...] = ()
    """Allowed ``weapon_type`` values of weapon cards, e.g. ``rifle``."""
    fire_modes: tuple[str, ...] = ()
    """Allowed ``fire_mode`` values of weapon cards, e.g. ``single``."""
    cards: tuple[Annotated[Card, AfterValidator(lambda card: _is_local(card))], ...] = ()
    """Every card, characters included."""
    packs: tuple[Annotated[Pack, AfterValidator(lambda pack: _is_local(pack))], ...] = ()
    """Packs draw only from the cards of this collection."""

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        found = content_problems(
            self.rarities, self.weapon_types, self.fire_modes, self.cards, self.packs
        )
        if found:
            raise ValueError("; ".join(found))
        return self


def _is_local[T: (Card, Pack)](item: T) -> T:
    """Ids and images in a collection stay inside it."""
    if collection_of(item.id):
        raise ValueError(f"id {item.id!r} must not contain '/': the collection is added to it")
    if isinstance(item, Pack):
        images = [] if item.image is None else [item.image]
    else:
        images = images_of(item)
    for image in images:
        path = PurePosixPath(image)
        if path.is_absolute() or ".." in path.parts or "\\" in image or ":" in image:
            raise ValueError(f"image {image!r} must be a path inside the collection's folder")
    return item


def merge(collections: Mapping[str, Collection]) -> dict[str, Any]:
    """The catalog fields of all ``collections`` (id → collection) together, ids prefixed.

    A rarity key defined twice means the same rarity: the first collection's name and color
    count. What players can do with a card is decided by the rarity of its own collection, so
    that no other collection makes a boss's weapon obtainable.
    """
    cards: list[Card] = []
    packs: list[Pack] = []
    rarities: dict[str, Rarity] = {}
    for collection_id, collection in collections.items():

        def image(path: str | None, collection_id: str = collection_id) -> str | None:
            return None if path is None else f"{COLLECTIONS_FOLDER}/{collection_id}/{path}"

        cards += [
            map_images(card, image).model_copy(
                update={
                    "id": f"{collection_id}/{card.id}",
                    "availability": availability_of(card, collection.rarities),
                }
            )
            for card in collection.cards
        ]
        packs += [
            pack.model_copy(
                update={
                    "id": f"{collection_id}/{pack.id}",
                    "image": image(pack.image),
                    "cards": tuple(f"{collection_id}/{card_id}" for card_id in pack.cards),
                }
            )
            for pack in collection.packs
        ]
        rarities = merge_rarities(rarities, collection.rarities)
    return {
        "rarities": rarities,
        "weapon_types": _union(c.weapon_types for c in collections.values()),
        "fire_modes": _union(c.fire_modes for c in collections.values()),
        "cards": tuple(cards),
        "packs": tuple(packs),
    }


def merge_rarities(first: Mapping[str, Rarity], second: Mapping[str, Rarity]) -> dict[str, Rarity]:
    """``first`` with the rarities only ``second`` has, each put right after the one it follows
    in ``second`` (or before the first one, if it comes first there).

    ``common, rare`` and ``common, uncommon, rare`` give ``common, uncommon, rare``."""
    order = list(first)
    previous: str | None = None
    for key in second:
        if key not in first:
            order.insert(0 if previous is None else order.index(previous) + 1, key)
        previous = key
    return {key: first.get(key) or second[key] for key in order}


def _union(lists: Iterable[tuple[str, ...]]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(value for values in lists for value in values))
