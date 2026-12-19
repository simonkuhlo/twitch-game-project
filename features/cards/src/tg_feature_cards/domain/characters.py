"""Characters and loadouts.

A character is an archetype from config: base stats and slot groups. Every player has one
active character and, per character, a loadout: which owned cards sit in which slot group.

A slot group has a capacity (``amount``); every equipped card takes up its ``size`` of it.
Each equipped card uses one owned copy, so equipping a card twice needs two copies.
"""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence

from pydantic import Field

from tg_feature_cards.domain.base import ID_PATTERN, StrictModel
from tg_feature_cards.domain.cards import Card, CardKind

type Loadout = dict[str, list[str]]
"""Slot group id → equipped card ids, in slot order (the order matters in combat)."""


class BaseStats(StrictModel):
    max_health: float = Field(gt=0)
    accuracy: float = Field(ge=0, le=100)
    """In percent. Part of every weapon's hit chance."""
    crit_chance: float = Field(ge=0, le=100)
    """In percent. Chance that a hit is critical."""
    action_rate: float = Field(gt=0)
    """Seconds the character waits before picking and doing its next action."""


class SlotGroup(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    """Stable key stored in loadouts."""
    name: str = Field(min_length=1)
    amount: int = Field(ge=1)
    """Capacity: the sizes of the equipped cards add up to at most this."""
    kinds: tuple[CardKind, ...] = ()
    """Card kinds allowed here. Empty: any kind."""

    def accepts(self, card: Card) -> bool:
        return not self.kinds or card.kind in self.kinds


class Character(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1)
    stats: BaseStats
    slots: tuple[SlotGroup, ...] = Field(min_length=1)
    """Slot groups in order. Auto-equip fills the first group that fits."""


def clean_loadout(
    character: Character, loadout: Mapping[str, Sequence[str]], cards: Mapping[str, Card]
) -> Loadout:
    """The part of a stored loadout that is still valid under the current config.

    Entries whose slot group or card no longer exists, or that no longer fit (the group got
    smaller or stopped accepting the kind), are dropped. Nothing is written back: if the
    streamer undoes the config change, the loadout is complete again.
    """
    cleaned: Loadout = {}
    for group in character.slots:
        used = 0
        kept: list[str] = []
        for card_id in loadout.get(group.id, ()):
            card = cards.get(card_id)
            if card is None or not group.accepts(card) or used + card.size > group.amount:
                continue
            kept.append(card_id)
            used += card.size
        cleaned[group.id] = kept
    return cleaned


def auto_equip(
    character: Character,
    loadout: Loadout,
    owned: Mapping[str, int],
    new_cards: Iterable[Card],
    cards: Mapping[str, Card],
) -> list[tuple[str, str]]:
    """Put new cards into free slots. Changes ``loadout`` and returns ``(group, card)`` pairs.

    ``loadout`` must be cleaned (see :func:`clean_loadout`); ``owned`` must already include
    the new cards. Each card goes into the first slot group that accepts its kind and has
    room for its size, as long as an owned copy is still unequipped.
    """
    equipped = Counter(card_id for ids in loadout.values() for card_id in ids)
    added: list[tuple[str, str]] = []
    for card in new_cards:
        if equipped[card.id] >= owned.get(card.id, 0):
            continue
        for group in character.slots:
            ids = loadout.setdefault(group.id, [])
            used = sum(cards[card_id].size for card_id in ids)
            if group.accepts(card) and used + card.size <= group.amount:
                ids.append(card.id)
                equipped[card.id] += 1
                added.append((group.id, card.id))
                break
    return added
