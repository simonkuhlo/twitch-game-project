"""The game's rules, with no IO: no database, no bus, no asyncio.

Everything here is plain functions and validated models, so it can be tested directly and
reused by anything that needs the rules (later: the combat engine and the player page).
"""

from tg_feature_cards.domain.base import ID_PATTERN, StrictModel, collection_of, known_placeholders
from tg_feature_cards.domain.cards import (
    CARD_KINDS,
    EQUIPABLE_KINDS,
    Availability,
    BaseStats,
    Card,
    CardKind,
    Character,
    EquipableCard,
    EquipableKind,
    Rarity,
    SlotGroup,
    TraitCard,
    WeaponCard,
    effect_name,
    is_equipable,
    is_playable,
)
from tg_feature_cards.domain.catalog import Catalog
from tg_feature_cards.domain.characters import (
    Loadout,
    auto_equip,
    clean_loadout,
    loadout_problems,
)
from tg_feature_cards.domain.collections import COLLECTIONS_FOLDER, Collection
from tg_feature_cards.domain.packs import Pack, roll_pack
from tg_feature_cards.domain.traits import Passive

__all__ = [
    "CARD_KINDS",
    "COLLECTIONS_FOLDER",
    "EQUIPABLE_KINDS",
    "ID_PATTERN",
    "Availability",
    "BaseStats",
    "Card",
    "CardKind",
    "Catalog",
    "Character",
    "Collection",
    "EquipableCard",
    "EquipableKind",
    "Loadout",
    "Pack",
    "Passive",
    "Rarity",
    "SlotGroup",
    "StrictModel",
    "TraitCard",
    "WeaponCard",
    "auto_equip",
    "clean_loadout",
    "collection_of",
    "effect_name",
    "is_equipable",
    "is_playable",
    "known_placeholders",
    "loadout_problems",
    "roll_pack",
]
