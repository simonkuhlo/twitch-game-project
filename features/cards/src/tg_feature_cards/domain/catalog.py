"""The catalog: every rarity, card (characters included) and pack, checked as a whole."""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from functools import cached_property
from typing import Self

from pydantic import Field, model_validator

from tg_feature_cards.domain.base import StrictModel
from tg_feature_cards.domain.cards import Card, Character, Rarity, WeaponCard, rules_of
from tg_feature_cards.domain.packs import Pack, problems
from tg_feature_cards.domain.traits import WeaponFilter


def content_problems(
    rarities: Mapping[str, Rarity],
    weapon_types: Sequence[str],
    action_types: Sequence[str],
    cards: Sequence[Card],
    packs: Sequence[Pack],
) -> list[str]:
    """What's wrong with cards and packs that belong together; empty if they fit."""
    found: list[str] = []
    for what, ids in (
        ("card", [card.id for card in cards]),
        ("pack", [pack.id for pack in packs]),
    ):
        if duplicates := sorted(i for i, n in Counter(ids).items() if n > 1):
            found.append(f"{what} ids must be unique: {', '.join(duplicates)}")
    for card in cards:
        if card.rarity not in rarities:
            found.append(f"card {card.id!r} has unknown rarity {card.rarity!r}")
        if isinstance(card, WeaponCard):
            if card.weapon_type not in weapon_types:
                found.append(f"card {card.id!r}: unknown weapon_type {card.weapon_type!r}")
            if card.action_type not in action_types:
                found.append(f"card {card.id!r}: unknown action_type {card.action_type!r}")
        if isinstance(card, Character):
            slot_ids = [group.id for group in card.slots]
            if any(n > 1 for n in Counter(slot_ids).values()):
                found.append(f"character {card.id!r}: slot ids must be unique")
        found.extend(_filter_problems(card, weapon_types, action_types))
    for pack in packs:
        found.extend(problems(pack, cards, rarities))
    return found


def _filter_problems(
    card: Card, weapon_types: Sequence[str], action_types: Sequence[str]
) -> list[str]:
    """Weapon filters in a card's rules and effects must name known types."""
    found: list[str] = []
    rules = rules_of(card)
    effects = [effect for rule in rules for effect in rule.effects]
    filters: list[WeaponFilter] = [
        *rules,
        *(effect for effect in effects if isinstance(effect, WeaponFilter)),
    ]
    for item in filters:
        for field, values, known in (
            ("weapon_types", item.weapon_types, weapon_types),
            ("action_types", item.action_types, action_types),
        ):
            if unknown := [value for value in values if value not in known]:
                found.append(f"card {card.id!r}: unknown {field} {', '.join(unknown)}")
    return found


class Catalog(StrictModel):
    rarities: dict[str, Rarity] = Field(min_length=1)
    """Rarity key → rarity, from most common to rarest."""
    weapon_types: tuple[str, ...] = ()
    """Allowed ``weapon_type`` values of weapon cards, e.g. ``rifle``."""
    action_types: tuple[str, ...] = ()
    """Allowed ``action_type`` values of weapon cards, e.g. ``single``."""
    cards: tuple[Card, ...] = Field(min_length=1)
    """Every card, characters included. At least one must be a character."""
    default_character: str
    """Id of the character card every player can play, owned or not. New players start
    with it."""
    starter_cards: dict[str, int] = Field(default_factory=dict)
    """Card ids new players receive once (card id -> number of copies). Character cards
    included."""
    packs: tuple[Pack, ...] = ()

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        found = content_problems(
            self.rarities, self.weapon_types, self.action_types, self.cards, self.packs
        )
        if self.default_character not in {character.id for character in self.characters}:
            found.append(f"default_character {self.default_character!r} is not a character card")
        for card_id, count in self.starter_cards.items():
            if card_id not in self.card_by_id:
                found.append(f"starter_cards contains unknown card {card_id!r}")
            if count < 1:
                found.append(f"starter_cards[{card_id!r}] must be at least 1")
        if found:
            raise ValueError("; ".join(found))
        return self

    # Lookups. cached_property works on frozen models: it writes to the instance dict.

    @cached_property
    def card_by_id(self) -> dict[str, Card]:
        return {card.id: card for card in self.cards}

    @cached_property
    def characters(self) -> tuple[Character, ...]:
        """The character cards, in catalog order."""
        return tuple(card for card in self.cards if isinstance(card, Character))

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

    def can_play(self, character_id: str, owned: Mapping[str, int]) -> bool:
        """Whether a player owning ``owned`` (card id → copies) may play this character:
        they own a copy, or it is the default character."""
        if character_id not in self.character_by_id:
            return False
        return character_id == self.default_character or owned.get(character_id, 0) > 0

    def playable(self, owned: Mapping[str, int]) -> list[Character]:
        """The characters a player owning ``owned`` may play, in catalog order."""
        return [c for c in self.characters if self.can_play(c.id, owned)]

    def active_character(self, chosen: str | None, owned: Mapping[str, int]) -> Character:
        """The character a player plays: the chosen one while they may play it, else the
        default. The choice is kept, so getting the card back brings it back."""
        if chosen is not None and self.can_play(chosen, owned):
            return self.character_by_id[chosen]
        return self.character_by_id[self.default_character]

    def rarity_rank(self, rarity: str) -> int:
        """0 for the most common rarity, higher for rarer ones."""
        return list(self.rarities).index(rarity)

    def by_rarity(self, cards: Iterable[Card]) -> list[Card]:
        """Rarest first, then by name."""
        return sorted(
            cards, key=lambda card: (-self.rarity_rank(card.rarity), card.name.casefold())
        )
