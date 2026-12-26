"""The catalog: every rarity, card (characters included) and pack, checked as a whole."""

import random
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from functools import cached_property
from typing import Self

from pydantic import Field, model_validator

from tg_feature_cards.domain.base import StrictModel
from tg_feature_cards.domain.cards import (
    AbilityCard,
    Availability,
    Card,
    Character,
    Rarity,
    WeaponCard,
    availability_of,
    is_playable,
    rules_of,
)
from tg_feature_cards.domain.characters import (
    Loadout,
    auto_equip,
    clean_loadout,
    loadout_problems,
)
from tg_feature_cards.domain.packs import Pack, obtainable, problems, roll_pack
from tg_feature_cards.domain.rules import WeaponFilter


def content_problems(
    rarities: Mapping[str, Rarity],
    weapon_types: Sequence[str],
    fire_modes: Sequence[str],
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
            if card.fire_mode not in fire_modes:
                found.append(f"card {card.id!r}: unknown fire_mode {card.fire_mode!r}")
        if isinstance(card, Character):
            slot_ids = [group.id for group in card.slots]
            if any(n > 1 for n in Counter(slot_ids).values()):
                found.append(f"character {card.id!r}: slot ids must be unique")
        found.extend(_filter_problems(card, weapon_types, fire_modes))
    for pack in packs:
        found.extend(problems(pack, cards, rarities))
    return found


def _filter_problems(
    card: Card, weapon_types: Sequence[str], fire_modes: Sequence[str]
) -> list[str]:
    """Weapon filters in a card's rules and effects must name known types."""
    found: list[str] = []
    rules = rules_of(card)
    effects = [effect for rule in rules for effect in rule.effects]
    if isinstance(card, AbilityCard):
        effects += card.effects
    filters: list[WeaponFilter] = [
        *rules,
        *(effect for effect in effects if isinstance(effect, WeaponFilter)),
    ]
    for item in filters:
        for field, values, known in (
            ("weapon_types", item.weapon_types, weapon_types),
            ("fire_modes", item.fire_modes, fire_modes),
        ):
            if unknown := [value for value in values if value not in known]:
                found.append(f"card {card.id!r}: unknown {field} {', '.join(unknown)}")
    return found


class Catalog(StrictModel):
    rarities: dict[str, Rarity] = Field(min_length=1)
    """Rarity key → rarity, from most common to rarest."""
    weapon_types: tuple[str, ...] = ()
    """Allowed ``weapon_type`` values of weapon cards, e.g. ``rifle``."""
    fire_modes: tuple[str, ...] = ()
    """Allowed ``fire_mode`` values of weapon cards, e.g. ``single``."""
    cards: tuple[Card, ...] = Field(min_length=1)
    """Every card, characters included. Players must be able to play at least one."""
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
            self.rarities, self.weapon_types, self.fire_modes, self.cards, self.packs
        )
        default = next((c for c in self.cards if c.id == self.default_character), None)
        if default is None or default.kind != "character":
            found.append(f"default_character {self.default_character!r} is not a character card")
        elif not is_playable(default, self.rarities):
            found.append(
                f"default_character {default.id!r} is {self.availability(default)}, so nobody "
                "can play it"
            )
        for card_id, count in self.starter_cards.items():
            if card_id not in self.card_by_id:
                found.append(f"starter_cards contains unknown card {card_id!r}")
            elif self.availability(self.card_by_id[card_id]) == "unobtainable":
                found.append(f"starter_cards contains {card_id!r}, which is unobtainable")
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
        """The character cards, in catalog order. Without bosses."""
        return tuple(card for card in self.fighters if card.kind == "character")

    @cached_property
    def character_by_id(self) -> dict[str, Character]:
        return {character.id: character for character in self.characters}

    @cached_property
    def bosses(self) -> tuple[Character, ...]:
        """The boss cards, in catalog order."""
        return tuple(card for card in self.fighters if card.kind == "boss")

    @cached_property
    def fighters(self) -> tuple[Character, ...]:
        """Whoever can fight: characters first, then bosses, each in catalog order."""
        found = [card for card in self.cards if isinstance(card, Character)]
        return tuple(sorted(found, key=lambda card: card.kind == "boss"))

    @cached_property
    def fighter_by_id(self) -> dict[str, Character]:
        return {fighter.id: fighter for fighter in self.fighters}

    @cached_property
    def usable_by_id(self) -> dict[str, Card]:
        """The cards players can equip or play if they own them."""
        return {card.id: card for card in self.cards if self.availability(card) == "normal"}

    @cached_property
    def _obtainable(self) -> list[Card]:
        return obtainable(self.cards, self.rarities)

    @cached_property
    def pack_by_id(self) -> dict[str, Pack]:
        return {pack.id: pack for pack in self.packs}

    def character(self, character_id: str | None) -> Character:
        """The character with this id; the default one for ``None`` or an id no longer known."""
        known = self.character_by_id
        return known.get(character_id or "") or known[self.default_character]

    def availability(self, card: Card) -> Availability:
        """What players can do with the card."""
        return availability_of(card, self.rarities)

    def roll(self, pack: Pack, rng: random.Random) -> list[Card]:
        """The cards one opening of ``pack`` gives."""
        return roll_pack(pack, self._obtainable, rng)

    def can_play(self, character_id: str, owned: Mapping[str, int]) -> bool:
        """Whether a player owning ``owned`` (card id → copies) may play this character:
        they own a copy, or it is the default character. Nobody can play a trophy."""
        if character_id not in self.character_by_id or character_id not in self.usable_by_id:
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

    # Players' loadouts. Unlike a boss or a fighter in the simulator, a player can't use
    # trophies and unobtainable cards, even if they own copies from before that was decided.

    def player_loadout(self, character: Character, stored: Mapping[str, Sequence[str]]) -> Loadout:
        """What counts of a player's stored loadout, see :func:`clean_loadout`."""
        return clean_loadout(character, stored, self.usable_by_id)

    def equip_new(
        self,
        character: Character,
        loadout: Loadout,
        owned: Mapping[str, int],
        new_cards: Iterable[Card],
    ) -> list[tuple[str, str]]:
        """Put a player's new cards into free slots, see :func:`auto_equip`. ``loadout``: from
        :meth:`player_loadout`."""
        usable = [card for card in new_cards if card.id in self.usable_by_id]
        return auto_equip(character, loadout, owned, usable, self.usable_by_id)

    def player_loadout_problems(
        self, character: Character, loadout: Mapping[str, Sequence[str]], owned: Mapping[str, int]
    ) -> list[str]:
        """Why a player can't have this loadout; empty if they can."""
        used = dict.fromkeys(card_id for ids in loadout.values() for card_id in ids)
        restricted = [i for i in used if i in self.card_by_id and i not in self.usable_by_id]
        return [
            *(f"{self.card_by_id[i].name} can't be equipped by players." for i in restricted),
            *loadout_problems(character, loadout, owned, self.card_by_id),
        ]

    def rarity_rank(self, rarity: str) -> int:
        """0 for the most common rarity, higher for rarer ones."""
        return list(self.rarities).index(rarity)

    def by_rarity(self, cards: Iterable[Card]) -> list[Card]:
        """Rarest first, then by name."""
        return sorted(
            cards, key=lambda card: (-self.rarity_rank(card.rarity), card.name.casefold())
        )
