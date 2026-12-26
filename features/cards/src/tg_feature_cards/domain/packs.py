"""Packs and the pack roll.

A pack decides three things, all configurable:

- **How many cards**: ``amounts`` maps a card count to a weight, e.g. ``{1 = 69, 2 = 29, 3 = 2}``.
- **Which cards can drop**: ``cards`` and ``kinds`` form a whitelist (a card is eligible if
  its id or its kind is listed); both empty means every card.
  Either way only cards of the pack's own collection, and never unobtainable ones.
- **How rare**: ``rarities`` maps a rarity to a weight.

Every card of a pack is rolled in two steps, so streamers can think in rarities:

1. Pick a rarity by the pack's weights.
2. Pick an eligible card of that rarity by the cards' ``weight`` (default 1: all equal).

The catalog validation makes sure step 2 always has a card to pick.
"""

import random
from collections.abc import Mapping, Sequence

from pydantic import Field, field_validator

from tg_feature_cards.domain.base import QUALIFIED_ID_PATTERN, StrictModel, collection_of
from tg_feature_cards.domain.cards import Card, CardKind, Rarity, availability_of


class Pack(StrictModel):
    id: str = Field(pattern=QUALIFIED_ID_PATTERN)
    """Referenced by the ``pack`` arg of the ``open_pack`` triggers."""
    name: str = Field(min_length=1)
    amounts: dict[int, float]
    """Card count → weight. Example: ``{ 1 = 69, 2 = 29, 3 = 2 }``."""
    cards: tuple[str, ...] = ()
    """Whitelist: card ids that can drop."""
    kinds: tuple[CardKind, ...] = ()
    """Whitelist: card kinds that can drop. With ``cards`` empty too: every card of the
    collection can drop."""
    rarities: dict[str, float]
    """Rarity → weight. Rarities left out (or with weight 0) never drop from this pack."""
    image: str | None = None
    """Path of the image inside the collection's folder."""

    @field_validator("amounts")
    @classmethod
    def _amounts_are_valid(cls, amounts: dict[int, float]) -> dict[int, float]:
        if any(count < 1 for count in amounts):
            raise ValueError("card counts must be at least 1")
        if any(weight < 0 for weight in amounts.values()):
            raise ValueError("weights must not be negative")
        if not any(weight > 0 for weight in amounts.values()):
            raise ValueError("at least one card count needs a weight above 0")
        return amounts

    @field_validator("rarities")
    @classmethod
    def _rarities_are_valid(cls, rarities: dict[str, float]) -> dict[str, float]:
        if any(weight < 0 for weight in rarities.values()):
            raise ValueError("weights must not be negative")
        if not any(weight > 0 for weight in rarities.values()):
            raise ValueError("at least one rarity needs a weight above 0")
        return rarities

    def allows(self, card: Card) -> bool:
        """Whether ``card`` is in the pack's collection and the whitelist lets it drop."""
        if collection_of(card.id) != collection_of(self.id):
            return False
        if not self.cards and not self.kinds:
            return True
        return card.id in self.cards or card.kind in self.kinds

    def eligible(self, cards: Sequence[Card], rarity: str) -> list[Card]:
        return [card for card in cards if card.rarity == rarity and self.allows(card)]


def obtainable(cards: Sequence[Card], rarities: Mapping[str, Rarity]) -> list[Card]:
    """The cards players can get."""
    return [card for card in cards if availability_of(card, rarities) != "unobtainable"]


def roll_pack(pack: Pack, cards: Sequence[Card], rng: random.Random) -> list[Card]:
    """The cards one opening of ``pack`` gives. ``cards``: the obtainable ones of a validated
    catalog; use :meth:`~tg_feature_cards.domain.Catalog.roll`, which knows them."""
    [count] = rng.choices(list(pack.amounts), weights=list(pack.amounts.values()))
    return [_roll_card(pack, cards, rng) for _ in range(count)]


def _roll_card(pack: Pack, cards: Sequence[Card], rng: random.Random) -> Card:
    [rarity] = rng.choices(list(pack.rarities), weights=list(pack.rarities.values()))
    candidates = pack.eligible(cards, rarity)
    [card] = rng.choices(candidates, weights=[card.weight for card in candidates])
    return card


def problems(pack: Pack, cards: Sequence[Card], rarities: Mapping[str, Rarity]) -> list[str]:
    """What's wrong with ``pack`` given the catalog; empty if it can always be rolled."""
    found: list[str] = []
    known = {card.id for card in cards}
    if unknown := [card_id for card_id in pack.cards if card_id not in known]:
        found.append(f"pack {pack.id!r} lists unknown cards: {', '.join(unknown)}")
    available = obtainable(cards, rarities)
    for rarity, weight in pack.rarities.items():
        if rarity not in rarities:
            found.append(f"pack {pack.id!r} has unknown rarity {rarity!r}")
        elif weight > 0 and not pack.eligible(available, rarity):
            why = (
                "all its cards of that rarity are unobtainable"
                if pack.eligible(cards, rarity)
                else "none of its cards has that rarity"
            )
            found.append(f"pack {pack.id!r} gives rarity {rarity!r} (weight {weight:g}), but {why}")
    return found
