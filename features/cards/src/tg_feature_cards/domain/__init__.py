"""The game's rules, with no IO: no database, no bus, no asyncio.

Everything here is plain functions and validated models, so it can be tested directly and
reused by anything that needs the rules (later: the combat engine and the player page).
"""

from tg_feature_cards.domain.base import ID_PATTERN, StrictModel
from tg_feature_cards.domain.cards import CARD_KINDS, Card, CardKind, Rarity, TraitCard, WeaponCard
from tg_feature_cards.domain.catalog import Catalog
from tg_feature_cards.domain.characters import (
    BaseStats,
    Character,
    Loadout,
    SlotGroup,
    auto_equip,
    clean_loadout,
    loadout_problems,
)
from tg_feature_cards.domain.packs import Pack, roll_pack

__all__ = [
    "CARD_KINDS",
    "ID_PATTERN",
    "BaseStats",
    "Card",
    "CardKind",
    "Catalog",
    "Character",
    "Loadout",
    "Pack",
    "Rarity",
    "SlotGroup",
    "StrictModel",
    "TraitCard",
    "WeaponCard",
    "auto_equip",
    "clean_loadout",
    "loadout_problems",
    "roll_pack",
]
