"""The catalog: every rarity, card, character and pack, checked for consistency as a whole."""

from collections import Counter
from collections.abc import Iterable
from functools import cached_property
from typing import Self

from pydantic import Field, model_validator

from tg_feature_cards.domain.base import StrictModel
from tg_feature_cards.domain.cards import Card, Rarity, WeaponCard
from tg_feature_cards.domain.characters import Character
from tg_feature_cards.domain.packs import Pack, problems


class Catalog(StrictModel):
    rarities: dict[str, Rarity] = Field(min_length=1)
    """Rarity key → rarity, from most common to rarest."""
    weapon_types: tuple[str, ...] = ()
    """Allowed ``weapon_type`` values of weapon cards, e.g. ``rifle``."""
    action_types: tuple[str, ...] = ()
    """Allowed ``action_type`` values of weapon cards, e.g. ``single``."""
    cards: tuple[Card, ...] = Field(min_length=1)
    characters: tuple[Character, ...] = Field(min_length=1)
    default_character: str
    """Id of the character new players start with."""
    packs: tuple[Pack, ...] = ()

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        found: list[str] = []
        for what, ids in (
            ("card", [card.id for card in self.cards]),
            ("character", [character.id for character in self.characters]),
            ("pack", [pack.id for pack in self.packs]),
        ):
            if duplicates := sorted(i for i, n in Counter(ids).items() if n > 1):
                found.append(f"{what} ids must be unique: {', '.join(duplicates)}")
        for card in self.cards:
            if card.rarity not in self.rarities:
                found.append(f"card {card.id!r} has unknown rarity {card.rarity!r}")
            if isinstance(card, WeaponCard):
                if card.weapon_type not in self.weapon_types:
                    found.append(f"card {card.id!r}: unknown weapon_type {card.weapon_type!r}")
                if card.action_type not in self.action_types:
                    found.append(f"card {card.id!r}: unknown action_type {card.action_type!r}")
        for character in self.characters:
            slot_ids = [group.id for group in character.slots]
            if duplicates := sorted(i for i, n in Counter(slot_ids).items() if n > 1):
                found.append(f"character {character.id!r}: slot ids must be unique")
        if self.default_character not in {character.id for character in self.characters}:
            found.append(f"default_character {self.default_character!r} is not a character")
        for pack in self.packs:
            found.extend(problems(pack, self.cards, self.rarities))
        if found:
            raise ValueError("; ".join(found))
        return self

    # Lookups. cached_property works on frozen models: it writes to the instance dict.

    @cached_property
    def card_by_id(self) -> dict[str, Card]:
        return {card.id: card for card in self.cards}

    @cached_property
    def character_by_id(self) -> dict[str, Character]:
        return {character.id: character for character in self.characters}

    @cached_property
    def pack_by_id(self) -> dict[str, Pack]:
        return {pack.id: pack for pack in self.packs}

    def character(self, character_id: str | None) -> Character:
        """The character with this id; the default one for ``None`` or an id no longer known."""
        known = self.character_by_id
        return known.get(character_id or "") or known[self.default_character]

    def rarity_rank(self, rarity: str) -> int:
        """0 for the most common rarity, higher for rarer ones."""
        return list(self.rarities).index(rarity)

    def by_rarity(self, cards: Iterable[Card]) -> list[Card]:
        """Rarest first, then by name."""
        return sorted(
            cards, key=lambda card: (-self.rarity_rank(card.rarity), card.name.casefold())
        )
